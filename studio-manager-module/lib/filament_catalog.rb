# The filament catalog: what each Bambu filament code is. A code that is not
# in it yet is added the first time it is seen, in a sliced file or in a
# printer's AMS report, so staff can allow it on the Settings page.
#
# A name is taken only from a printer's report, never from a member's file,
# because it is shown to staff and in other members' approval sentences. A code
# first seen in a file is listed under the code itself until a printer reports
# it with a name.

module PrintFarm
  module FilamentCatalog
    # A material is a type such as PLA, PETG-CF or TPU-AMS.
    PLAIN_WORD = %r{\A[A-Za-z0-9+-]{1,32}\z}.freeze

    # The catalog's code for a code as a file or printer gives it: a Bambu code
    # such as GFA00, or OrcaSlicer's own code for the same filament.
    def self.code_for(code)
      code = code.to_s.strip
      return nil if code.empty?
      Filament.where(:orca_code => code).pluck(:code).first || code
    end

    # name is nil for a code seen in a file.
    def self.learn(code, name, material)
      code = code_for(code)
      return if code.nil? || code !~ /\A[A-Za-z0-9_-]{1,16}\z/
      name = name.to_s.strip[0, 120]
      found = Filament.find_by(:code => code)
      if found
        found.update!(:name => name) if found.learned && found.name == code && !name.empty?
        return
      end
      material = material.to_s.strip
      Filament.create!(:code => code, :name => name.empty? ? code : name, :learned => true,
                       :material => material =~ PLAIN_WORD ? material : 'Unknown')
    rescue ActiveRecord::RecordNotUnique
      nil
    end

    # Name for each code, for the sentences a member is shown.
    def self.names(codes)
      Hash[Filament.where(:code => codes).pluck(:code, :name)]
    end
  end
end
