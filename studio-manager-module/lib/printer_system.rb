# The one way the rest of the module reaches printers.
#
# A shop chooses its printer system once, at setup, with "backend" in the
# print_farm config block: "fleet_hub" (the default: one or more Bambu Fleet
# Hubs, in "hubs") or "bambuddy" (one Bambuddy server, in "bambuddy"). It is
# not changeable on the web. Each system has a client with the same five calls:
#
#   snapshot                every printer it has, by serial number, each with
#                           its name, model, whether it is online and its status
#                           in the form below, and a sentence for each part of
#                           the system that could not be asked. Never raises
#   start_print(...)        sends a sliced file to one printer, and returns the
#                           name the printer will show for it, or nil if that
#                           is not known yet. It may yield a reference to a
#                           job that waits in a queue to start
#   control(serial, action) "pause", "resume" or "stop"
#   withdraw(ref)           takes back a job still waiting to start, true if it did
#   camera(serial)          a JPEG snapshot, or nil if there is none
#
# A system that yields a reference also has queued(ref): the name the printer
# shows once the job has started, nil while it waits, Refused if it will not
# start. Only Bambuddy has a queue.
#
# The status form is what the plugin API's status answer is built from
# (lib/status_view.rb), plus "task_name", which only Studio Manager reads:
#
#   online, state (IDLE PREPARE RUNNING PAUSE FINISH FAILED), progress, layer,
#   total_layers, remaining_minutes, nozzles [{temp, target, diameter}] with
#   index 0 the right extruder (each may have type and flow too), bed
#   {temp, target}, ams [{id, extruder, humidity (per cent), trays}], external [{extruder,
#   type, color, filament_id}], errors (HMS codes), and, when the system
#   reports them, active [{extruder, ams, slot}] (the tray feeding each
#   extruder; ams 255 is the external spool), firmware, chamber_temp,
#   speed_level, light, fans {part, aux, chamber} and storage.
#
# Also "filaments_seen" (code => [name, material]), for the filament catalog.

require 'rest-client'

module PrintFarm
  module PrinterSystem
    # Every request to a printer system is made through this, so that a
    # timeout is the limit it says it is. Ruby's Net::HTTP sends a GET, PUT or
    # DELETE that timed out a second time by itself (net/http.rb, max_retries
    # = 1). rest-client 2.1.0 has no setting for that, so it is turned off on
    # the connection rest-client builds. net_http_object is a public method
    # of rest-client but not a documented place to do this
    # (docs/DESIGN.md, "What may break").
    class Request < RestClient::Request
      def net_http_object(hostname, port)
        super.tap { |connection| connection.max_retries = 0 }
      end
    end

    # The printer system could not be reached, or its answer could not be read.
    class Error < StandardError; end

    # The printer system answered and said no.
    class Refused < Error; end

    STATES = %w[IDLE PREPARE RUNNING PAUSE FINISH FAILED].freeze
    ACTIONS = %w[pause resume stop].freeze

    # The client for this shop's printer system, one for each process.
    def self.current
      @current ||= begin
        config = Host.config
        case config.fetch('backend', 'fleet_hub')
        when 'fleet_hub' then FleetHubSystem.new(config['hubs'])
        when 'bambuddy' then BambuddyClient.new(config['bambuddy'])
        else raise ArgumentError, 'print_farm "backend" must be "fleet_hub" or "bambuddy"'
        end
      end
    end

    # A state as one of STATES. Spellings seen in Bambu's documents are mapped.
    def self.state(word)
      word = word.to_s.upcase
      word = 'PAUSE' if word == 'PAUSED'
      word = 'FINISH' if word == 'FINISHED'
      STATES.include?(word) ? word : 'IDLE'
    end

    # An HMS code written the way Bambu's wiki writes it: 0300-0100-0001-0004.
    def self.hms(hex)
      hex.to_s.upcase.scan(/[0-9A-F]{4}/).join('-')
    end

    # One entry of "active": the tray feeding an extruder, from a tray number
    # as in OrcaSlicer's AMS mapping. ams 255 is the external spool. nil for none.
    def self.feeding(extruder, tray)
      return nil if tray.negative? || tray == 255
      return { 'extruder' => extruder, 'ams' => 255, 'slot' => 0 } if tray == 254
      return { 'extruder' => extruder, 'ams' => tray, 'slot' => 0 } if tray >= 128
      { 'extruder' => extruder, 'ams' => tray / 4, 'slot' => tray % 4 }
    end

    # A nozzle type as Bambu reports it: a word such as "hardened_steel", or a
    # code such as "HS01" (H, then S standard flow, H high flow or U TPU high
    # flow, then the material). Returns [type, flow], flow nil if not known.
    NOZZLE_FLOWS = { 'S' => 'standard', 'H' => 'high' }.freeze
    NOZZLE_MATERIALS = { '00' => 'stainless_steel', '01' => 'hardened_steel', '05' => 'tungsten_carbide' }.freeze

    def self.nozzle_kind(type)
      type = type.to_s
      return [type.empty? ? nil : type, nil] unless type =~ /\AH[SHU]\d\d\z/
      [NOZZLE_MATERIALS[type[2, 2]], NOZZLE_FLOWS[type[1]]]
    end

    # External spool 254 feeds the left extruder of a two-extruder printer.
    # On a one-extruder printer either id is its only spool.
    def self.spool_extruder(id, extruders)
      extruders > 1 && id.to_i == 254 ? 1 : 0
    end

    # The filaments a printer reports loaded, for the filament catalog
    # (lib/filament_catalog.rb): code => [name, material], from the trays as the
    # printer system gives them. Only Studio Manager reads this.
    def self.filaments_seen(trays)
      seen = {}
      trays.each do |tray|
        next unless tray.is_a?(Hash) && !tray['tray_info_idx'].to_s.empty?
        seen[tray['tray_info_idx'].to_s] = [tray['tray_sub_brands'].to_s, tray['tray_type'].to_s]
      end
      seen
    end

    def self.number(value)
      Float(value)
    rescue ArgumentError, TypeError
      nil
    end
  end
end
