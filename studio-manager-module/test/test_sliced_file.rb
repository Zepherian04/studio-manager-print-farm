# Tests lib/sliced_file.rb against a real OrcaSlicer slice: the figures the
# print rules and the filament count are built on.

require_relative 'support'
require 'tempfile'

class SlicedFileTest < Minitest::Test
  SlicedFile = PrintFarm::SlicedFile

  def sliced
    @sliced ||= SlicedFile.read(PrintFarmTest::SLICED_FILE, 1)
  end

  def test_the_model_matches_by_name_code_or_full_name
    assert sliced.for_model?('X1E')
    assert sliced.for_model?('Bambu Lab X1E')
    refute sliced.for_model?('H2D')
    refute sliced.for_model?('')
  end

  def test_the_filament_and_its_grams
    assert_equal ['PLA'], sliced.materials
    assert_in_delta 4.38, sliced.grams, 0.005
    assert_equal 1, sliced.colours.length
  end

  def test_the_time_and_the_build_plate
    assert_in_delta 600, sliced.seconds, 120
    assert_includes SlicedFile::PLATE_TYPES.keys, sliced.plate_type
  end

  def test_the_layer_table_has_one_entry_a_layer_and_only_grows
    table = sliced.layer_table
    assert_equal 101, table.length
    position = sliced.filaments.first.position.to_s
    pushed = table.map { |entry| entry.fetch(position, 0.0) }
    assert_equal pushed.sort, pushed
    assert_operator pushed.last, :>, 0
  end

  def test_a_plate_the_file_does_not_have_is_refused_in_words
    error = assert_raises(SlicedFile::Bad) { SlicedFile.read(PrintFarmTest::SLICED_FILE, 2) }
    assert_match(/no sliced plate 2/, error.message)
  end

  def test_a_file_that_is_not_a_sliced_file_is_refused_in_words
    file = Tempfile.new('model')
    file.write('solid cube')
    file.close
    error = assert_raises(SlicedFile::Bad) { SlicedFile.read(file.path, 1) }
    assert_equal SlicedFile::NOT_SLICED, error.message
  end
end
