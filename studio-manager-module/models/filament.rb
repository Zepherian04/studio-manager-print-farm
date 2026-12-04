# One Bambu filament code and what it is: the list staff pick allowed filaments
# from on the Settings page. Seeded from OrcaSlicer's own list
# (sql/006_filament_catalog.sql) and added to as new codes are seen
# (lib/filament_catalog.rb).

require 'active_record'

module PrintFarm
  class Filament < ActiveRecord::Base
    self.table_name = 'print_farm_filaments'
  end
end
