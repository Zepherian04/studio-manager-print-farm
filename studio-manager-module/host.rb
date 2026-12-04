# The only file in the module that touches Studio Manager's internals.
#
# Everything the module needs from Studio Manager is reached through here:
# its config, its service space, its sign-in, its permission check, its flash
# messages, its breadcrumbs, its page layout and its tools. None of these is a
# promised interface. If Studio Manager changes one, this is the file to fix.

require 'json'
require 'securerandom'

# A script run from cron (scripts/reconcile.rb) starts with nothing of Studio
# Manager loaded. It loads Studio Manager's config and database the way Studio
# Manager's own scripts in its scripts/ folder do.
unless defined?(::CONFIG)
  ENV['RACK_ENV'] ||= 'development'
  require 'utils/language'
  require 'utils/config_loader'
  require 'utils/database'
end

require 'models/user'
require 'models/permission'
require 'models/resource'
require 'models/reservation'

module PrintFarm
  module Host
    # The permission row the module adds. Kept well away from Studio Manager's
    # own numbers so a permission added upstream later does not collide.
    # A shop can move it with "permission_id" in the print_farm config block.
    DEFAULT_PERMISSION_ID = 1001

    def self.config
      ::CONFIG['print_farm']
    end

    # Studio Manager sets SS_ID when it starts. A cron script reads the config.
    def self.service_space_id
      defined?(::SS_ID) ? ::SS_ID : ::CONFIG['app']['service_space_id'].to_i
    end

    # This site's public address, as Studio Manager's config gives it (app,
    # URL: the address its own emails link to), with no slash at the end. It
    # is written into the plugin a member downloads, inside double quotes, so
    # anything but a plain http or https address is refused: nil.
    SITE_ADDRESS = %r{\Ahttps?://[A-Za-z0-9.-]+(:\d+)?(/[^\s"'\\]*)?\z}.freeze

    def self.site_address
      address = ::CONFIG['app']['URL'].to_s.sub(%r{/+\z}, '')
      SITE_ADDRESS.match?(address) ? address : nil
    end

    def self.permission_id
      (config['permission_id'] || DEFAULT_PERMISSION_ID).to_i
    end

    # A member of this shop, or nil.
    def self.member(id)
      return nil if id.nil?
      ::User.find_by(:id => id, :service_space_id => service_space_id)
    end

    # Is this member one of the shop's admins? Studio Manager's own check for
    # its admin pages (routes/admin.rb:21, models/user.rb:60): any permission
    # at all. In OrcaSlicer an admin is given every linked printer and may
    # pause, resume and stop whatever it runs.
    def self.admin?(user_id)
      user = member(user_id)
      !user.nil? && user.is_admin?
    end

    # The tools members can reserve in this shop, as [id, label] pairs in the
    # order the site lists them. Studio Manager calls a printer a "tool" and
    # shows it as its name and its model, for example "Bambu H2D" and "Ada".
    def self.tools
      ::Resource.where(:service_space_id => service_space_id).to_a
                .map { |tool| [tool.id, tool_label(tool)] }
                .sort_by { |pair| pair[1].downcase }
    end

    def self.tool(id)
      return nil if id.nil?
      ::Resource.find_by(:id => id, :service_space_id => service_space_id)
    end

    def self.tool_label(tool)
      [tool.name, tool.model].map { |part| part.to_s.strip }.reject(&:empty?).join(' ')
    end

    # A tool members may use now: not locked out and not marked inoperable.
    def self.tool_usable?(tool)
      !tool.is_locked_out? && !tool.INOP
    end

    # Of these tools, the ones this member may reserve, by the checks Studio
    # Manager's own Reserve page makes (routes/tools.rb:160-168; views/tools.erb:42
    # offers Reserve only on a reservable tool): it takes reservations, it is
    # not locked out by hand, and if it needs a training the member has had it.
    # With locked_out, a tool locked out by hand is kept, so that a print sent
    # to it can be refused as locked out.
    def self.reservable_tool_ids(user_id, tool_ids, locked_out: false)
      user = member(user_id)
      return [] if user.nil?
      trained = user.authorized_resource_ids
      ::Resource.where(:id => tool_ids, :service_space_id => service_space_id, :is_reservable => true).to_a
                .reject { |tool| (tool.needs_authorization && !trained.include?(tool.id)) || (!locked_out && tool.is_manually_locked_out?) }
                .map(&:id)
    end

    # The reservations on a tool that cover this moment. A training event's
    # booking of the tool is one too, with no member.
    def self.reservations_now(tool_id)
      now = Time.now
      ::Reservation.where(:resource_id => tool_id).where('start_time <= ? AND end_time > ?', now, now)
    end

    # The member's reservation on a tool that covers this moment, or nil.
    def self.current_reservation(user_id, tool_id)
      reservations_now(tool_id).where(:user_id => user_id).order(:end_time => :desc).first
    end

    # Studio Manager's list of tools to reserve, the "Reserve Equipment" link
    # in its navigation (views/navigation.erb). It asks for sign-in itself.
    RESERVE_PAGE = '/tools/'.freeze

    # Where the module adds a line to Studio Manager's own pages. Each is text
    # that Studio Manager's view writes today. If a Studio Manager update
    # changes it, the module's line is left out and nothing else breaks.
    #   member home page (views/home.erb): before the "My Reservations" heading
    #   admin home page (views/admin/home.erb): at the end of the action table
    HOME_MARKER = '<h2 class="dcf-txt-h4" id="my-reservations">'.freeze
    ADMIN_TABLE_MARKER = 'aria-label="User Action List">'.freeze

    def self.add_to_home(page, html)
      index = page.index(HOME_MARKER)
      index ? page.dup.insert(index, html) : page
    end

    def self.add_to_admin(page, html)
      start = page.index(ADMIN_TABLE_MARKER)
      index = start && page.index('</tbody>', start)
      index ? page.dup.insert(index, html) : page
    end
  end

  # Helpers available inside the module's routes and views.
  module RouteHelpers
    # Studio Manager's own sign-in gate. It redirects a browser, so it is for
    # pages only and never for the plugin API.
    def pf_require_login(return_to = nil)
      require_login(return_to)
    end

    def pf_signed_in_user
      @user
    end

    def pf_manager?
      user = pf_signed_in_user
      return false if user.nil?
      wanted = PrintFarm::Host.permission_id
      user.permissions.any? { |permission| permission.id == wanted }
    end

    # Studio Manager prints a flash message as HTML. The module's messages are
    # plain text, and some carry a name set on the hub or typed by staff, so
    # they are escaped here.
    def pf_flash(type, header, message)
      flash(type, Rack::Utils.escape_html(header.to_s), Rack::Utils.escape_html(message.to_s))
    end

    def pf_breadcrumb(text, href = nil)
      crumb = { :text => text }
      crumb[:href] = href unless href.nil?
      @breadcrumbs << crumb
    end

    # Renders one of the module's views inside Studio Manager's page layout.
    def pf_page(view, locals = {})
      erb view,
          :views => PrintFarm::VIEWS_DIR,
          :layout => :fixed_61,
          :layout_options => { :views => settings.views },
          :locals => locals
    end

    # A JSON answer for the plugin API. The plugin API never answers 401:
    # Studio Manager's sign-in layer turns any 401 into a redirect.
    #
    # Studio Manager has its own not_found and error pages, and Sinatra puts
    # them in place of any 404 or 500 answer unless the request already
    # carries an error. Marking it so keeps the JSON.
    def pf_json(status_code, body)
      request.env['sinatra.error'] ||= :print_farm_json_answer
      halt status_code,
           { 'Content-Type' => 'application/json', 'Cache-Control' => 'no-store' },
           JSON.generate(body)
    end

    # Studio Manager's own forms carry no protection against a request forged
    # by another site. The module's forms do: a secret kept in the session and
    # repeated in a hidden field.
    def pf_form_token
      session[:print_farm_form_token] ||= SecureRandom.hex(32)
    end

    def pf_check_form_token!
      expected = session[:print_farm_form_token].to_s
      given = params[:print_farm_form_token].to_s
      return if !expected.empty? && Rack::Utils.secure_compare(expected, given)
      halt 403, 'This form has expired. Go back, reload the page and try again.'
    end
  end
end
