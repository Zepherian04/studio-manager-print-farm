# What the module's unit tests share. They cover the parts that need no
# Studio Manager and no database: the ZIP reader and writer, the sliced file
# reader, and the download a member is handed. Everything that touches Studio
# Manager is tested against a running copy instead (README.md, "Tests").

require 'minitest/autorun'
require_relative '../init'
require_relative '../lib/archive'
require_relative '../lib/sliced_file'
require_relative '../lib/plugin_bundle'

module PrintFarmTest
  # A real OrcaSlicer 2.5.1 slice of two cubes for a Bambu Lab X1E: one plate,
  # one PLA filament, 4.38 g, 100 layers. It holds no personal data.
  SLICED_FILE = File.expand_path('files/x1e-two-cubes.gcode.3mf', __dir__).freeze
end
