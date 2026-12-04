# The only code that talks to a Bambu Fleet Hub.
#
# FleetHubClient is one hub. Settings come from one entry of the "hubs" list
# in the print_farm config block:
#
#   name          a label for this hub, used in messages
#   url           where it listens, for example https://10.0.0.5:8443
#   username      the hub's API account
#   password      that account's password
#   client_cert   path to the client certificate the hub requires (optional for a test hub)
#   client_key    path to that certificate's private key
#   ca_file       path to the CA that the hub's own certificate is checked against
#
# FleetHubSystem is every configured hub behind the PrinterSystem calls
# (lib/printer_system.rb). The calls and fields used are those of the hub's
# API document, v1.0.0, whose section numbers are given below.

require 'base64'
require 'digest'
require 'json'
require 'openssl'
require 'rest-client'
require 'uri'
require_relative 'printer_system'

module PrintFarm
  class FleetHubClient
    # Anything that went wrong talking to a hub.
    class HubError < StandardError; end

    # The hub did not answer: connection refused, timed out, or TLS failed.
    class Unreachable < HubError; end

    # The hub answered and said no.
    class Refused < HubError
      attr_reader :http_status, :hub_code

      def initialize(message, http_status, hub_code)
        super(message)
        @http_status = http_status
        @hub_code = hub_code
      end
    end

    # Short, so a hub that hangs does not hold a web worker for long. Sending a
    # file is allowed longer, because the file has to cross the network. A
    # silent hub holds a call for its timeout and no longer
    # (PrinterSystem::Request makes each call once). One thing is still not
    # bounded: the read timeout is the longest wait for the next bytes, not
    # for the whole answer, so a hub that trickles its answer can take longer.
    OPEN_TIMEOUT = 2
    READ_TIMEOUT = 5
    UPLOAD_TIMEOUT = 120

    # Session tokens, one per hub, shared by every request this process handles.
    @tokens = {}
    @tokens_lock = Mutex.new

    class << self
      def remembered_token(hub_name)
        @tokens_lock.synchronize { @tokens[hub_name] }
      end

      def remember_token(hub_name, token)
        @tokens_lock.synchronize { @tokens[hub_name] = token }
      end

      def forget_token(hub_name)
        @tokens_lock.synchronize { @tokens.delete(hub_name) }
      end
    end

    attr_reader :name

    def initialize(settings)
      @name = settings['name'].to_s
      @url = settings['url'].to_s.chomp('/')
      @username = settings['username'].to_s
      @password = settings['password'].to_s
      @client_cert = settings['client_cert']
      @client_key = settings['client_key']
      @ca_file = settings['ca_file']
    end

    # Every printer bound to this hub, each as the hub reports it (section 4.1).
    def devices
      answer = signed_in(:get, '/v1/hub/devices')
      list = answer['devices']
      list.is_a?(Array) ? list : []
    end

    # Uploads a sliced file and starts it on one printer (section 4.6.1).
    def print(serial, path, print_cmd)
      File.open(path, 'rb') do |file|
        signed_in(:put, '/v1/hub/devices/print', nil,
                  :multipart => { :multipart => true, :file => file,
                                  :print_cmd => JSON.generate(print_cmd), :dev_sns => serial })
      end
    end

    # stop, pause, resume or bed_clean (section 4.4).
    def opt(serial, opt)
      signed_in(:post, "/v1/hub/devices/#{URI.encode_www_form_component(serial)}/opt", 'opt' => opt)
    end

    # The camera picture the printer last uploaded to the hub (section 4.3).
    def snapshot_jpeg(serial)
      path = '/v1/hub/file/info?file_path=' + URI.encode_www_form_component("liveview/#{serial}/liveview.jpeg")
      signed_in(:get, path, nil, :raw => true)
    end

    private

    # Makes a call that needs a session. Signs in first if there is no session,
    # and signs in again, once, if the hub says the session is no longer good.
    def signed_in(method, path, body = nil, options = {})
      attempts = 0
      begin
        attempts += 1
        token = self.class.remembered_token(@name) || sign_in
        call(method, path, body, token, options)
      rescue Refused => error
        raise unless error.http_status == 401 && attempts < 2
        self.class.forget_token(@name)
        options[:multipart][:file].rewind if options[:multipart]
        retry
      end
    end

    # The hub's two-step login: ask for a ticket, then answer its challenge with
    # a hash of the password. The password itself is never sent.
    def sign_in
      ticket = call(:post, '/v1/hub/login/local/tickets', 'user_name' => @username)
      challenge = JSON.parse(Base64.decode64(ticket['ticket'].to_s))
      answer = call(:post, '/v1/hub/login',
                    'user_name' => @username,
                    'ticket_id' => ticket['ticket_id'],
                    'password' => hashed_password(challenge['salt'].to_s, challenge['challenge'].to_s))
      token = answer['token'].to_s
      raise Refused.new("#{@name}: the hub gave no session token", 200, nil) if token.empty?
      self.class.remember_token(@name, token)
      token
    rescue JSON::ParserError, ArgumentError
      raise Refused.new("#{@name}: the hub's login ticket could not be read", 200, nil)
    end

    # As the hub's API document gives it. Bambu's sample script leaves out the
    # innermost hash, so this is one of the open questions for Bambu.
    def hashed_password(salt, challenge)
      sha(sha(sha(@password) + salt) + challenge)
    end

    def sha(text)
      Digest::SHA256.hexdigest(text)
    end

    # body is a Hash sent as JSON. options[:multipart] sends a multipart body
    # instead, and options[:raw] returns the answer's bytes, not parsed JSON.
    def call(method, path, body = nil, token = nil, options = {})
      headers = { :accept => :json }
      headers[:Authorization] = "Bearer #{token}" if token
      request = {
        :method => method,
        :url => @url + path,
        :headers => headers,
        :open_timeout => OPEN_TIMEOUT,
        :read_timeout => options[:multipart] ? UPLOAD_TIMEOUT : READ_TIMEOUT
      }
      if options[:multipart]
        request[:payload] = options[:multipart]
      elsif !body.nil?
        request[:payload] = JSON.generate(body)
        headers[:content_type] = :json
      end
      request.merge!(tls_settings)

      response = PrinterSystem::Request.execute(request)
      return response.body if options[:raw]
      answer = parse(response.body)
      # Section 1.2: every answer carries "code", and anything but 0 is a refusal.
      unless answer['code'].nil? || answer['code'].to_i.zero?
        raise Refused.new("#{@name}: #{answer['message'] || 'the hub refused the request'}", response.code, answer['code'])
      end
      answer
    rescue RestClient::ExceptionWithResponse => error
      # A timeout is reported through this class too, with no response attached.
      raise Unreachable, "#{@name}: no answer from the hub" if error.response.nil?
      details = parse(error.response.body) rescue {}
      raise Refused.new("#{@name}: #{details['message'] || 'the hub refused the request'}",
                        error.response.code, details['code'])
    rescue RestClient::Exception, SocketError, SystemCallError, OpenSSL::SSL::SSLError, IOError
      raise Unreachable, "#{@name}: the hub could not be reached"
    end

    def parse(text)
      parsed = JSON.parse(text.to_s)
      parsed.is_a?(Hash) ? parsed : {}
    rescue JSON::ParserError
      raise Refused.new("#{@name}: the hub's answer could not be read", 200, nil)
    end

    # A real hub drops any connection that does not present the client
    # certificate. A test hub on plain HTTP needs none of this.
    def tls_settings
      return {} unless @url.start_with?('https://')
      settings = { :verify_ssl => OpenSSL::SSL::VERIFY_PEER }
      settings[:ssl_ca_file] = @ca_file if @ca_file
      if @client_cert && @client_key
        settings[:ssl_client_cert] = OpenSSL::X509::Certificate.new(File.read(@client_cert))
        settings[:ssl_client_key] = OpenSSL::PKey.read(File.read(@client_key))
      end
      settings
    end
  end

  # Every configured hub, behind the PrinterSystem calls.
  class FleetHubSystem
    def initialize(hubs)
      @clients = Array(hubs).map { |settings| FleetHubClient.new(settings) }
    end

    def snapshot
      printers = {}
      problems = []
      answered = []
      @clients.each do |client|
        begin
          devices = client.devices
        rescue FleetHubClient::HubError
          problems << "The hub \"#{client.name}\" could not be reached."
          next
        end
        answered << client.name
        devices.each do |device|
          serial = device['dev_sn'].to_s
          printers[serial] = status(client.name, device) unless serial.empty?
        end
      end
      { 'printers' => printers, 'problems' => problems, 'answered' => answered }
    end

    # The task name is the job number, and is returned as the name the printer
    # will show. A finished or failed printer must be
    # told its bed is clear before it takes another print. The member sending
    # the print holds the reservation on it, who may say so.
    def start_print(serial, path, task_name:, plate:, ams_mapping:, options:, **_rest)
      client = client_for(serial)
      device = client.devices.find { |entry| entry['dev_sn'] == serial } || {}
      state = PrinterSystem.state(device.dig('report_status', 'gcode_state'))
      client.opt(serial, 'bed_clean') if %w[FINISH FAILED].include?(state)
      # The API document has both forms of the print options: true and false
      # for P1, A1 and X1 printers, and 0, 1 or 2 for H and P2 printers.
      client.print(serial, path,
                   'task_name' => task_name,
                   'plate' => "Metadata/plate_#{plate}.gcode",
                   'print_option' => {
                     'auto_bed_leveling' => options[:bed_leveling], 'flow_dynamic_calibration' => options[:flow_cali],
                     'timelapse' => options[:timelapse], 'bed_leveling_mode' => options[:bed_leveling] ? 1 : 0,
                     'flow_dynamic_cali_mode' => options[:flow_cali] ? 1 : 0, 'nozzle_offset_cali_mode' => 2
                   },
                   'filament_slot' => ams_mapping.map { |tray| slot(options[:use_ams] || tray.negative? ? tray : 255) })
      task_name
    rescue FleetHubClient::Refused => error
      raise PrinterSystem::Refused, error.message
    rescue FleetHubClient::HubError => error
      raise PrinterSystem::Error, error.message
    end

    def control(serial, action)
      client_for(serial).opt(serial, action)
    rescue FleetHubClient::Refused => error
      raise PrinterSystem::Refused, error.message
    rescue FleetHubClient::HubError => error
      raise PrinterSystem::Error, error.message
    end

    # A hub has no queue: a print it took has started, so there is nothing to
    # withdraw.
    def withdraw(_ref)
      false
    end

    def camera(serial)
      client_for(serial).snapshot_jpeg(serial)
    rescue FleetHubClient::HubError
      nil
    end

    private

    def client_for(serial)
      hub = Printer.where(:hub_serial => serial).pluck(:hub_name).first
      @clients.find { |client| client.name == hub } || raise(PrinterSystem::Error, 'that printer is on no configured hub')
    end

    # OrcaSlicer's AMS mapping gives one tray number for each filament in the
    # file: AMS unit x 4 + slot for an AMS, 128 to 135 for an AMS-HT, 254 and
    # 255 for the external spools, -1 for none. The hub wants an AMS id and a
    # slot (section 5.3).
    def slot(tray)
      return { 'ams_id' => 255, 'slot_id' => 255 } if tray.negative?
      return { 'ams_id' => tray, 'slot_id' => 0 } if tray >= 128
      { 'ams_id' => tray / 4, 'slot_id' => tray % 4 }
    end

    # One printer in the PrinterSystem status form, from the hub's report
    # (section 4.1). Each field is picked by name. Nothing else is kept.
    def status(hub_name, device)
      report = device['report_status'].is_a?(Hash) ? device['report_status'] : {}
      fans = { 'part' => fan(report['cooling_fan_speed']), 'aux' => fan(report['big_fan1_speed']),
               'chamber' => fan(report['big_fan2_speed']) }.compact
      {
        'source' => hub_name,
        'name' => device['name'].to_s.strip,
        'model' => device['dev_model'].to_s,
        'online' => device['online'] == true,
        'task_name' => report['subtask_name'].to_s,
        'filaments_seen' => PrinterSystem.filaments_seen(Array(report.dig('ams', 'ams')).flat_map { |unit| Array(unit['tray']) } +
                                                         Array(report['vir_slot']) + [report['vt_tray']]),
        'state' => PrinterSystem.state(report['gcode_state']),
        'progress' => report['mc_percent'].to_i,
        'layer' => report['layer_num'].to_i,
        'total_layers' => report['total_layer_num'].to_i,
        # Section 4.1.1 gives seconds. A printer's own report gives minutes.
        'remaining_minutes' => (report['mc_remaining_time'].to_i / 60.0).ceil,
        'nozzles' => nozzles(report),
        'bed' => { 'temp' => PrinterSystem.number(report['bed_temper']),
                   'target' => PrinterSystem.number(report['bed_target_temper']) }.compact,
        'ams' => ams(report['ams']),
        'external' => external(report),
        'active' => (nozzles(report).length == 1 ? active(report['ams']) : nil),
        'errors' => Array(report['hms']).map { |entry| hms(entry) }.compact,
        'firmware' => device.dig('upgrade_info', 'current_ver'),
        'chamber_temp' => PrinterSystem.number(report['chamber_temper']),
        'speed_level' => report['spd_lvl'] && report['spd_lvl'].to_i,
        'fans' => (fans.empty? ? nil : fans),
        'storage' => storage(report)
      }.compact
    end

    # Whether the printer has working storage, or nil if the report does not
    # say. The document's sample has no "sdcard" but carries it in home_flag
    # bits 8-9, where 1 is a working card, as Bambu's own software reads it
    # (Bambu Studio DeviceCore/DevStorage.h:17, GUI/DeviceManager.cpp:1088).
    def storage(report)
      return report['sdcard'] == true if report.key?('sdcard')
      flag = report['home_flag']
      flag.is_a?(Integer) ? ((flag >> 8) & 3) == 1 : nil
    end

    # Bambu reports fan speeds from 0 to 15.
    def fan(value)
      number = PrinterSystem.number(value)
      number && (number * 100 / 15).round
    end

    # A printer with two extruders reports each in "device" (section 4.1.2),
    # with the current temperature in the low 16 bits and the target in the
    # high 16. Extruder 0 is the right one.
    def nozzles(report)
      extruders = report.dig('device', 'extruder', 'info')
      unless extruders.is_a?(Array) && extruders.length > 1
        return [{ 'temp' => PrinterSystem.number(report['nozzle_temper']),
                  'target' => PrinterSystem.number(report['nozzle_target_temper']),
                  'diameter' => report['nozzle_diameter'] && report['nozzle_diameter'].to_s,
                  'type' => PrinterSystem.nozzle_kind(report['nozzle_type']).first }.compact]
      end
      sizes = Array(report.dig('device', 'nozzle', 'info'))
      extruders.sort_by { |entry| entry['id'].to_i }.map do |entry|
        packed = entry['temp'].to_i
        size = sizes.find { |nozzle| nozzle['id'].to_i == entry['id'].to_i }
        type, flow = PrinterSystem.nozzle_kind(size && size['type'])
        { 'temp' => (packed & 0xFFFF).to_f, 'target' => (packed >> 16).to_f,
          'diameter' => size && size['diameter'] && size['diameter'].to_s, 'type' => type, 'flow' => flow }.compact
      end
    end

    # Section 4.1.4. The newer report format says which extruder an AMS feeds
    # in its "info" field. Without it, the AMS feeds extruder 0.
    def ams(report)
      units = report.is_a?(Hash) ? Array(report['ams']) : []
      units.map do |unit|
        extruder = unit['info'] ? (unit['info'].to_s.to_i(16) >> 8) & 0xF : 0
        # The hub's "humidity" is Bambu's 1 to 5 level, not the percentage the
        # status answer gives, so it is not sent.
        { 'id' => unit['id'].to_i, 'extruder' => extruder, 'trays' => Array(unit['tray']).map { |entry| tray(entry) } }
      end
    end

    # Which tray feeds the printer, from "tray_now" in the AMS report: a tray
    # number as in OrcaSlicer's AMS mapping, 254 for the external spool, 255
    # for none. Only for a printer with one extruder: the API document does not
    # say how a two-extruder printer reports it.
    def active(report)
      tray = report.is_a?(Hash) && report['tray_now']
      return nil if tray.nil? || tray == false
      entry = PrinterSystem.feeding(0, tray.to_i)
      entry ? [entry] : nil
    end

    # An empty slot is reported with no filament type.
    def tray(entry)
      return nil unless entry.is_a?(Hash) && !entry['tray_type'].to_s.empty?
      { 'type' => entry['tray_type'].to_s, 'color' => entry['tray_color'].to_s,
        'filament_id' => entry['tray_info_idx'].to_s, 'remain' => entry['remain'] && entry['remain'].to_i }.compact
    end

    # vir_slot on X, H and P2 printers, vt_tray on others.
    def external(report)
      extruders = nozzles(report).length
      spools = Array(report['vir_slot'])
      spools = [report['vt_tray']] if spools.empty? && report['vt_tray'].is_a?(Hash) && !report['vt_tray'].empty?
      spools.map do |spool|
        entry = tray(spool)
        entry && entry.reject { |key, _| key == 'remain' }.merge('extruder' => PrinterSystem.spool_extruder(spool['id'], extruders))
      end
    end

    # Section 4.1.3: attr and code, each as eight hex digits.
    def hms(entry)
      return nil unless entry.is_a?(Hash)
      PrinterSystem.hms(format('%08X%08X', entry['attr'].to_i, entry['code'].to_i))
    end
  end
end
