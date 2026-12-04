# Signing in from OrcaSlicer, the way desktop apps sign in through a browser
# (OAuth 2.0 for native apps, RFC 8252, with PKCE, RFC 7636).
#
# The plugin opens Studio Manager's sign-in page in the system browser. The
# member signs in with the site's own sign-in (UNL's, at the Design Hub), and
# the browser is sent straight back to a listener the plugin runs on the
# member's own computer, with a one-time code. The plugin trades that code,
# together with a secret only it knows, for a token. Nothing is typed.
#
# The token says that some member signed this OrcaSlicer in. It does not say
# who, and nothing else is ever sent back. Tokens and codes are 256 random bits
# and are stored only as hashes.

require 'base64'
require 'digest'
require 'securerandom'
require 'uri'

module PrintFarm
  module SignIn
    CODE_SECONDS = 2 * 60                    # a code must be traded within two minutes
    TOKEN_SECONDS = 30 * 24 * 60 * 60        # a token lasts 30 days from sign-in
    WAITING_ALLOWED = 500                    # codes not yet traded, per shop

    SECRET_FORMAT = /\A[0-9a-f]{64}\z/.freeze
    STATE_FORMAT = /\A[A-Za-z0-9._~-]{8,128}\z/.freeze
    CHALLENGE_FORMAT = /\A[A-Za-z0-9_-]{43,128}\z/.freeze
    VERIFIER_FORMAT = /\A[A-Za-z0-9._~-]{43,128}\z/.freeze

    def self.digest(secret)
      Digest::SHA256.hexdigest(secret.to_s)
    end

    # The address the browser is sent back to must be the plugin's own
    # listener on the member's computer: http, a loopback address, a port.
    def self.loopback?(address)
      uri = URI.parse(address.to_s)
      uri.is_a?(URI::HTTP) && uri.scheme == 'http' && %w[127.0.0.1 localhost].include?(uri.host) &&
        !uri.port.nil? && uri.port.positive? && uri.userinfo.nil? && uri.query.nil? && uri.fragment.nil? &&
        address.to_s.start_with?("http://#{uri.host}:#{uri.port}/")
    rescue URI::InvalidURIError
      false
    end

    # What the plugin asked for, checked. Returns a hash, or nil with a reason.
    def self.request_from(params)
      redirect_uri = params['redirect_uri'].to_s
      state = params['state'].to_s
      challenge = params['code_challenge'].to_s
      method = params['code_challenge_method'].to_s
      return [nil, 'The address to return to is not one this computer can use.'] unless loopback?(redirect_uri)
      return [nil, 'The sign-in request is incomplete.'] unless STATE_FORMAT.match?(state)
      return [nil, 'The sign-in request is incomplete.'] unless method == 'S256' && CHALLENGE_FORMAT.match?(challenge)
      [{ 'redirect_uri' => redirect_uri, 'state' => state, 'code_challenge' => challenge }, nil]
    end

    # A member has signed in. Returns the one-time code, or nil when too many
    # codes are already waiting.
    def self.issue_code(space, user_id, request)
      now = Time.now
      DeviceGrant.where('expires_at <= ?', now).delete_all
      return nil if DeviceGrant.where(:service_space_id => space).count >= WAITING_ALLOWED

      code = SecureRandom.hex(32)
      DeviceGrant.create!(
        :service_space_id => space,
        :code_hash => digest(code),
        :code_challenge => request['code_challenge'],
        :redirect_uri => request['redirect_uri'],
        :user_id => user_id,
        :expires_at => now + CODE_SECONDS
      )
      code
    end

    # Where the browser goes next: the plugin's listener, with the code.
    def self.return_address(request, code)
      "#{request['redirect_uri']}?#{URI.encode_www_form('code' => code, 'state' => request['state'])}"
    end

    # The plugin trading a code for a token. Answers [secret, seconds] or nil.
    # A code works once, only with the verifier whose hash the plugin sent
    # first, and only for the address it was sent to.
    def self.trade(space, code, verifier, redirect_uri)
      return nil unless SECRET_FORMAT.match?(code.to_s) && VERIFIER_FORMAT.match?(verifier.to_s)

      result = nil
      DeviceGrant.transaction do
        grant = DeviceGrant.lock.find_by(:service_space_id => space, :code_hash => digest(code))
        next if grant.nil?
        grant.destroy
        next if grant.expires_at <= Time.now
        next unless Rack::Utils.secure_compare(grant.redirect_uri, redirect_uri.to_s)
        next unless Rack::Utils.secure_compare(grant.code_challenge, challenge_for(verifier))
        next if PrintFarm::Host.member(grant.user_id).nil?

        secret = SecureRandom.hex(32)
        token = Token.create!(
          :service_space_id => space,
          :user_id => grant.user_id,
          :token_hash => digest(secret),
          :expires_at => Time.now + TOKEN_SECONDS
        )
        result = [secret, token.seconds_left]
      end
      result
    end

    # PKCE S256: base64url of the SHA-256 of the verifier, without padding.
    def self.challenge_for(verifier)
      Base64.urlsafe_encode64(Digest::SHA256.digest(verifier.to_s)).delete('=')
    end

    # The token a request carries, if it is one this shop handed out, has not
    # been revoked or run out, and its member is still a member of this shop.
    def self.authenticate(space, authorization_header)
      match = /\ABearer ([0-9a-f]{64})\z/.match(authorization_header.to_s)
      return nil if match.nil?
      token = Token.find_by(:service_space_id => space, :token_hash => digest(match[1]))
      return nil if token.nil? || !token.live?
      return nil if PrintFarm::Host.member(token.user_id).nil?

      # Noted at most every five minutes, so a status check is not a write.
      now = Time.now
      token.update_column(:last_used_at, now) if token.last_used_at.nil? || token.last_used_at < now - 300
      token
    end

    def self.revoke(token)
      token.update!(:revoked_at => Time.now) if token.revoked_at.nil?
    end
  end
end
