# The print farm's settings for one service space. Edited on the Settings page.
# The columns and defaults are described in sql/005_settings.sql,
# sql/007_local_prints.sql and sql/008_plate_check.sql.

require 'active_record'

module PrintFarm
  class Setting < ActiveRecord::Base
    self.table_name = 'print_farm_settings'

    # This space's settings, or a new row holding the defaults.
    def self.for(service_space_id)
      find_or_initialize_by(:service_space_id => service_space_id)
    end

    def allowed_codes
      allowed_products.to_s.split(',').map(&:strip).reject(&:empty?)
    end

    def allowed_plate_types
      allowed_plates.to_s.split(',').map(&:strip).reject(&:empty?)
    end
  end
end
