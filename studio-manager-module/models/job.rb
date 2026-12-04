# One print Studio Manager sent to a printer, and its filaments. The rules for
# starting, tracking and counting a print are in lib/print_jobs.rb and
# lib/reconciler.rb.

require 'active_record'

module PrintFarm
  class Job < ActiveRecord::Base
    self.table_name = 'print_farm_jobs'

    # submitting: accepted and handed to the printer system, not yet seen
    # printing. The others are the ends a print can come to.
    ACTIVE = %w[submitting printing].freeze

    has_many :filaments, :class_name => 'PrintFarm::JobFilament', :foreign_key => 'job_id', :dependent => :delete_all

    scope :in_space, ->(service_space_id) { where(:service_space_id => service_space_id) }
    scope :active, -> { where(:state => ACTIVE) }

    def active?
      ACTIVE.include?(state)
    end
  end

  class JobFilament < ActiveRecord::Base
    self.table_name = 'print_farm_job_filaments'
  end
end
