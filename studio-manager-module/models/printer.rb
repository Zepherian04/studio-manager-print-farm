# One row for each printer the printer system has reported. Linking a printer
# to the tool members reserve fills in resource_id.

require 'active_record'
require 'securerandom'

module PrintFarm
  class Printer < ActiveRecord::Base
    self.table_name = 'print_farm_printers'

    scope :in_space, ->(service_space_id) { where(:service_space_id => service_space_id) }

    before_create :give_public_id

    def linked?
      !resource_id.nil?
    end

    # The name OrcaSlicer shows: the one staff gave it, else its name on the
    # printer system, else the linked tool's. Never the serial number.
    def orca_name(tool_label)
      [display_name, hub_printer_name, tool_label].map { |name| name.to_s.strip }.find { |name| !name.empty? }.to_s
    end

    # The name staff see on the admin pages, which also show serial numbers.
    def shown_name
      name = orca_name(nil)
      name.empty? ? hub_serial : name
    end

    private

    # The id OrcaSlicer is given for this printer. Random, so it says nothing
    # about the printer, the hub or the shop.
    def give_public_id
      self.public_id ||= SecureRandom.hex(8)
    end
  end
end
