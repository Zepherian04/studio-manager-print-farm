# Tests lib/archive.rb: reading entries out of a ZIP archive, and writing the
# one-file archive the macOS download is.

require_relative 'support'
require 'tempfile'

class ArchiveTest < Minitest::Test
  Archive = PrintFarm::Archive

  def stored(data, mode = 0o755)
    file = Tempfile.new(['archive', '.zip'])
    file.binmode
    file.write(Archive.store('inner.command', data, mode))
    file.close
    file
  end

  def test_a_stored_file_reads_back_byte_for_byte
    data = "#!/bin/bash\necho one\n" * 1000
    assert_equal data, Archive.read(stored(data).path, 'inner.command', data.bytesize)
  end

  def test_a_stored_file_is_marked_executable_for_unix
    bytes = Archive.store('inner.command', 'x', 0o755)
    central = bytes.index("PK\1\2".b)
    made_by, = bytes.unpack("@#{central + 4}v")
    attributes, = bytes.unpack("@#{central + 38}V")
    assert_equal 3, made_by >> 8
    assert_equal 0o100755, attributes >> 16
  end

  def test_the_same_file_always_gives_the_same_archive
    assert_equal Archive.store('a', 'data', 0o755), Archive.store('a', 'data', 0o755)
  end

  def test_an_entry_that_is_not_there_is_nil
    assert_nil Archive.read(stored('x').path, 'other', 10)
  end

  def test_an_entry_over_the_limit_is_refused
    assert_raises(Archive::TooLarge) { Archive.read(stored('x' * 100).path, 'inner.command', 99) }
  end

  def test_a_file_that_is_not_an_archive_is_refused
    file = Tempfile.new('not-an-archive')
    file.write('this is not a ZIP archive')
    file.close
    assert_raises(Archive::Bad) { Archive.read(file.path, 'inner.command', 10) }
  end

  def test_a_changed_byte_fails_the_checksum
    file = stored('some data to protect')
    bytes = File.binread(file.path)
    bytes[bytes.index('some')] = 'S'
    File.binwrite(file.path, bytes)
    assert_raises(Archive::Bad) { Archive.read(file.path, 'inner.command', 100) }
  end

  def test_a_deflated_entry_is_read_a_line_at_a_time
    lines = []
    found = Archive.each_line(PrintFarmTest::SLICED_FILE, 'Metadata/plate_1.gcode') { |line| lines << line }
    assert found
    assert_operator lines.length, :>, 1000
    assert(lines.all? { |line| line.count("\n") <= 1 })
  end
end
