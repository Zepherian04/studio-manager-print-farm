# Keeps the list of printers in step with what the printer system reports.
#
# A printer appears here by itself the first time the printer system reports
# it. Nothing is typed by hand: the serial number, name and model all come
# from the printer system.

module PrintFarm
  module PrinterRegistry
    STATE_WORDS = {
      'IDLE' => 'Idle',
      'PREPARE' => 'Preparing',
      'RUNNING' => 'Printing',
      'PAUSE' => 'Paused',
      'FINISH' => 'Finished',
      'FAILED' => 'Failed'
    }.freeze

    # Records any printer the printer system reports that is not yet listed,
    # and marks those it no longer reports.
    #
    # Returns two things:
    #   problems  a sentence for each part of the printer system that could not be asked
    #   live      for each serial number, what the printer is doing right now
    def self.refresh(service_space_id)
      snapshot = StatusView.snapshot
      live = {}
      snapshot['printers'].each do |serial, status|
        record(service_space_id, serial, status)
        live[serial] = status['online'] ? STATE_WORDS.fetch(status['state'], 'Unknown') : 'Offline'
      end
      snapshot['answered'].each do |source|
        Printer.in_space(service_space_id).where(:hub_name => source)
               .where.not(:hub_serial => snapshot['printers'].keys).update_all(:on_hub => false)
      end
      [snapshot['problems'], live]
    end

    def self.record(service_space_id, serial, status)
      printer = Printer.in_space(service_space_id).find_or_initialize_by(:hub_serial => serial)
      printer.hub_name = status['source']
      printer.hub_printer_name = status['name']
      printer.model = status['model']
      printer.on_hub = true
      printer.save! if printer.new_record? || printer.changed?
    end
  end
end
