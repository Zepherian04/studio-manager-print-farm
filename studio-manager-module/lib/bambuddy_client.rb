# The only code that talks to a Bambuddy server, behind the PrinterSystem calls
# (lib/printer_system.rb). Bambuddy reaches the printers itself, in LAN mode.
#
# Settings come from the "bambuddy" entry of the print_farm config block:
#
#   url            where Bambuddy listens, for example http://127.0.0.1:8000
#   api_key_file   path to a file holding a Bambuddy API key, readable only by
#                  the app's system user. The key is never in server.json
#
# Calls used, all under /api/v1 with the key in X-API-Key: GET /printers/,
# GET /printers/{id}/status, POST /library/files, DELETE /library/files/{id},
# POST /queue/, GET and DELETE /queue/{id}, POST /printers/camera/stream-token,
# POST /printers/{id}/print/{pause,resume,stop} and
# GET /printers/{id}/camera/snapshot.
#
# Bambuddy documents none of this. Every statement in this file about what
# Bambuddy does was read from its source at commit 1aa7bce, and is to be checked again
# when a server moves to a newer Bambuddy.

require 'delegate'
require 'json'
require 'rest-client'
require 'uri'
require_relative 'printer_system'

module PrintFarm
  class BambuddyClient
    OPEN_TIMEOUT = 2
    READ_TIMEOUT = 5
    UPLOAD_TIMEOUT = 120
    SNAPSHOT_SECONDS = 5
    # Asking after one queue entry while a member's status request waits.
    QUEUE_LOOK_SECONDS = 2
    # A camera picture normally takes Bambuddy under two seconds.
    CAMERA_SECONDS = 4
    SOURCE = 'bambuddy'.freeze

    def initialize(settings)
      @url = settings['url'].to_s.chomp('/') + '/api/v1'
      @key_file = settings['api_key_file'].to_s
    end

    # The list and one status call per printer share SNAPSHOT_SECONDS: a
    # printer not asked by then is reported offline, and a Bambuddy that stays
    # silent holds a snapshot no longer than that (PrinterSystem::Request
    # makes each call once). One thing is still not bounded: the read timeout
    # is the longest wait for the next bytes, not for the whole answer, so a
    # Bambuddy that trickles its answer can take longer. lib/shared_cache.rb
    # keeps other requests from waiting on it.
    def snapshot
      printers = {}
      deadline = Time.now + SNAPSHOT_SECONDS
      list = call(:get, '/printers/', :deadline => deadline)
      list.each do |printer|
        serial = printer['serial_number'].to_s
        next if serial.empty?
        status = begin
          call(:get, "/printers/#{printer['id'].to_i}/status", :deadline => deadline)
        rescue PrinterSystem::Error
          { 'connected' => false }
        end
        printers[serial] = status(printer, status)
      end
      { 'printers' => printers, 'problems' => [], 'answered' => [SOURCE] }
    rescue PrinterSystem::Error
      { 'printers' => {}, 'problems' => ['Bambuddy could not be reached.'], 'answered' => [] }
    end

    # The file goes into Bambuddy's library under the job number, and a queue
    # entry sends it to the printer. Bambuddy removes the library copy once the
    # printer has it, and names the printer's task after the file. Studio
    # Manager has already decided the print may go, so Bambuddy is told not to
    # hold it back over the spool weights it has on record. Bambuddy starts a
    # queue entry at its next look at the queue, up to 30 seconds later, and
    # has no call to start one sooner, so this returns once the entry is
    # accepted: nil, the name not known yet. The reconciler follows the entry
    # (queued). Bambuddy keeps one copy of identical files, so a file sent
    # again runs under the name it had the first time.
    def start_print(serial, path, task_name:, plate:, ams_mapping:, options:, **_rest)
      id = printer_id(serial)
      upload = File.open(path, 'rb') do |file|
        call(:post, '/library/files', :multipart => { :multipart => true,
                                                      :file => UploadIO.new(file, "#{task_name}.gcode.3mf") })
      end
      begin
        entry = call(:post, '/queue/', :json => {
               'printer_id' => id, 'library_file_id' => upload['id'], 'plate_id' => plate,
               'ams_mapping' => ams_mapping, 'use_ams' => options[:use_ams],
               'bed_levelling' => options[:bed_leveling] ? 'on' : 'off', 'flow_cali' => options[:flow_cali] ? 'on' : 'off',
               'timelapse' => options[:timelapse], 'cleanup_library_after_dispatch' => true,
               'skip_filament_check' => true
             })
      rescue PrinterSystem::Error
        # The print file must not outlive a print that was not taken.
        remove_library_file(upload['id'])
        raise
      end
      yield "#{entry['id'].to_i}/#{upload['id'].to_i}" if block_given?
      nil
    end

    # What became of a queue entry: the name the printer shows once it has
    # started, nil while it waits. If it will not start, its library file is
    # removed and Refused is raised. Only the entry's own status can say it
    # will not start: an HTTP error says nothing about the entry, so it is
    # passed on as Error and the caller asks again.
    def queued(ref)
      queue_id, library_id = ref.to_s.split('/').map(&:to_i)
      status = begin
        call(:get, "/queue/#{queue_id}", :deadline => Time.now + QUEUE_LOOK_SECONDS)
      rescue PrinterSystem::Refused
        raise PrinterSystem::Error, 'Bambuddy did not say'
      end
      return status['archive_name'].to_s if %w[printing completed].include?(status['status'])
      return nil if status['status'] == 'pending'
      remove_library_file(library_id)
      raise PrinterSystem::Refused, "Bambuddy did not start the print (#{status['status']})"
    end

    def control(serial, action)
      raise ArgumentError, action unless PrinterSystem::ACTIONS.include?(action)
      call(:post, "/printers/#{printer_id(serial)}/print/#{action}")
    end

    # Withdraws a job still waiting in the queue, with its library file.
    # True if it was withdrawn.
    def withdraw(ref)
      queue_id, library_id = ref.to_s.split('/').map(&:to_i)
      entry = queue_id.to_i > 0 ? (call(:get, "/queue/#{queue_id}") rescue nil) : nil
      if entry && entry['status'] == 'pending'
        call(:delete, "/queue/#{queue_id}", :raw => true)
        remove_library_file(library_id)
        return true
      end
      false
    end

    # A snapshot needs a short-lived stream token as well as the API key. Its
    # three calls share CAMERA_SECONDS, so a slow camera never holds a worker.
    def camera(serial)
      deadline = Time.now + CAMERA_SECONDS
      token = call(:post, '/printers/camera/stream-token', :deadline => deadline)['token'].to_s
      call(:get, "/printers/#{printer_id(serial, deadline)}/camera/snapshot?token=#{URI.encode_www_form_component(token)}",
           :raw => true, :deadline => deadline)
    rescue PrinterSystem::Error
      nil
    end

    private

    # Removes a print file from Bambuddy's library. If Bambuddy cannot be
    # asked, there is nothing more to do from here.
    def remove_library_file(id)
      call(:delete, "/library/files/#{id.to_i}", :raw => true)
    rescue PrinterSystem::Error
      nil
    end

    # Bambuddy's own number for a printer, found by its serial number.
    def printer_id(serial, deadline = nil)
      found = call(:get, '/printers/', :deadline => deadline).find { |printer| printer['serial_number'] == serial }
      raise PrinterSystem::Error, 'Bambuddy does not have that printer' if found.nil?
      found['id'].to_i
    end

    # A file object named the way the printer system should see it.
    class UploadIO < SimpleDelegator
      attr_reader :original_filename

      def initialize(file, name)
        super(file)
        @original_filename = name
      end

      def path
        @original_filename
      end
    end

    # options[:deadline], a Time, caps the call's timeouts so that several
    # calls together end by then.
    def call(method, path, options = {})
      timeout = options[:multipart] ? UPLOAD_TIMEOUT : READ_TIMEOUT
      if options[:deadline]
        timeout = options[:deadline] - Time.now
        raise PrinterSystem::Error, 'Bambuddy took too long' unless timeout > 0
      end
      headers = { :accept => :json, 'X-API-Key' => File.read(@key_file).strip }
      request = { :method => method, :url => @url + path, :headers => headers,
                  :open_timeout => [OPEN_TIMEOUT, timeout].min, :read_timeout => timeout }
      if options[:multipart]
        request[:payload] = options[:multipart]
      elsif options[:json]
        request[:payload] = JSON.generate(options[:json])
        headers[:content_type] = :json
      end
      response = PrinterSystem::Request.execute(request)
      options[:raw] ? response.body : JSON.parse(response.body.to_s)
    rescue RestClient::ExceptionWithResponse => error
      raise PrinterSystem::Error, 'Bambuddy did not answer' if error.response.nil?
      raise PrinterSystem::Refused, "Bambuddy refused the request (HTTP #{error.response.code})"
    rescue RestClient::Exception, SocketError, SystemCallError, IOError, JSON::ParserError
      raise PrinterSystem::Error, 'Bambuddy could not be reached'
    end

    # One printer in the PrinterSystem status form, from Bambuddy's printer
    # entry and its status answer. Each field is picked by name.
    def status(printer, status)
      temps = status['temperatures'].is_a?(Hash) ? status['temperatures'] : {}
      fans = { 'part' => status['cooling_fan_speed'], 'aux' => status['big_fan1_speed'],
               'chamber' => status['big_fan2_speed'] }.compact
      {
        'source' => SOURCE,
        'name' => printer['name'].to_s.strip,
        'model' => printer['model'].to_s,
        'online' => status['connected'] == true,
        'task_name' => status['subtask_name'].to_s,
        'filaments_seen' => PrinterSystem.filaments_seen(Array(status['ams']).flat_map { |unit| Array(unit['tray']) } + Array(status['vt_tray'])),
        'state' => PrinterSystem.state(status['state']),
        'progress' => status['progress'].to_f.round,
        'layer' => status['layer_num'].to_i,
        'total_layers' => status['total_layers'].to_i,
        'remaining_minutes' => status['remaining_time'].to_i,
        'nozzles' => nozzles(temps, Array(status['nozzles'])),
        'bed' => { 'temp' => PrinterSystem.number(temps['bed']), 'target' => PrinterSystem.number(temps['bed_target']) }.compact,
        'ams' => Array(status['ams']).map { |unit| ams(unit, status['ams_extruder_map']) },
        'external' => Array(status['vt_tray']).map { |spool| external(spool, temps.key?('nozzle_2') ? 2 : 1) },
        'active' => active(status),
        'errors' => Array(status['hms_errors']).map { |error| PrinterSystem.hms(error['full_code']) }.reject(&:empty?),
        'firmware' => status['firmware_version'],
        'chamber_temp' => PrinterSystem.number(temps['chamber']),
        'speed_level' => status['speed_level'],
        'light' => status.key?('chamber_light') ? (status['chamber_light'] ? 'on' : 'off') : nil,
        'fans' => (fans.empty? ? nil : fans),
        'storage' => status.key?('sdcard') ? status['sdcard'] == true : nil
      }.compact
    end

    # Bambuddy calls the right nozzle of a two-nozzle printer "nozzle_2", and
    # lists nozzle sizes left first.
    def nozzles(temps, sizes)
      if temps.key?('nozzle_2')
        [nozzle(temps['nozzle_2'], temps['nozzle_2_target'], sizes[1]), nozzle(temps['nozzle'], temps['nozzle_target'], sizes[0])]
      else
        [nozzle(temps['nozzle'], temps['nozzle_target'], sizes[0])]
      end
    end

    def nozzle(temp, target, size)
      size = size.is_a?(Hash) ? size : {}
      type, flow = PrinterSystem.nozzle_kind(size['nozzle_type'])
      { 'temp' => temp, 'target' => target, 'diameter' => size['nozzle_diameter'], 'type' => type, 'flow' => flow }.reject { |_, value| value.nil? || value.to_s.empty? }
    end

    # Which tray feeds each extruder: "extruder_slots" on a two-extruder
    # printer, otherwise "tray_now" (a tray number as in OrcaSlicer's AMS
    # mapping, 254 the external spool, 255 none).
    def active(status)
      slots = status['extruder_slots']
      if slots.is_a?(Hash) && slots.any?
        found = slots.map do |extruder, slot|
          next unless slot.is_a?(Hash) && slot['has_filament'] && slot['ams_id']
          external = slot['ams_id'].to_i >= 254
          { 'extruder' => extruder.to_i, 'ams' => external ? 255 : slot['ams_id'].to_i, 'slot' => external ? 0 : slot['slot_id'].to_i }
        end.compact
        return found.empty? ? nil : found.sort_by { |entry| entry['extruder'] }
      end
      return nil unless status.key?('tray_now')
      entry = PrinterSystem.feeding(status['active_extruder'].to_i, status['tray_now'].to_i)
      entry ? [entry] : nil
    end

    def ams(unit, extruders)
      extruder = extruders.is_a?(Hash) ? extruders[unit['id'].to_s].to_i : 0
      { 'id' => unit['id'].to_i, 'extruder' => extruder, 'humidity' => unit['humidity'],
        'trays' => Array(unit['tray']).map { |entry| tray(entry) } }.compact
    end

    def tray(entry)
      return nil if entry['tray_type'].to_s.empty?
      { 'type' => entry['tray_type'].to_s, 'color' => entry['tray_color'].to_s,
        'filament_id' => entry['tray_info_idx'].to_s, 'remain' => entry['remain'].to_i }
    end

    def external(spool, extruders)
      entry = tray(spool)
      entry && entry.reject { |key, _| key == 'remain' }.merge('extruder' => PrinterSystem.spool_extruder(spool['id'], extruders))
    end
  end
end
