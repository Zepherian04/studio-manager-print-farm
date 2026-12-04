# The two tables behind signing in from OrcaSlicer. The rules are in
# lib/sign_in.rb.

require 'active_record'

module PrintFarm
  # One OrcaSlicer a member has signed in. Holds the hash of its token, never
  # the token.
  class Token < ActiveRecord::Base
    self.table_name = 'print_farm_tokens'

    scope :live, -> { where(:revoked_at => nil).where('expires_at > ?', Time.now) }

    def live?
      revoked_at.nil? && expires_at > Time.now
    end

    def seconds_left
      [(expires_at - Time.now).to_i, 0].max
    end
  end

  # A one-time code on its way back to a plugin.
  class DeviceGrant < ActiveRecord::Base
    self.table_name = 'print_farm_device_grants'
  end
end
