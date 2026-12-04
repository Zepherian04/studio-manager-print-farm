# The only code that opens a ZIP archive, which is what a .3mf file is.
# The byte offsets below are those of the ZIP local file header (30 bytes),
# central directory entry (46) and end of central directory record (22):
# PKWARE APPNOTE sections 4.3.7, 4.3.12 and 4.3.16.
#
#   Archive.read(path, name, max_bytes)  one entry, whole, or nil if the archive
#                                        has no such entry
#   Archive.each_line(path, name)        one entry, a line at a time, never held
#                                        in memory whole. False if absent
#   Archive.store(name, data, mode)      a new archive holding one file, for the
#                                        macOS download (lib/plugin_bundle.rb)
#
# Either raises Archive::TooLarge if the entry is larger than its limit, and
# Archive::Bad if the file is not a ZIP archive it can read.
# Students upload these files, so sizes come from the central directory only,
# nothing is inflated past the size it declares, and what OrcaSlicer never
# writes (encryption, ZIP64, methods other than stored and deflate) is refused.

require 'zlib'

module PrintFarm
  module Archive
    class Bad < StandardError; end
    class TooLarge < Bad; end

    MAX_STREAM = 2 * 1024**3 # G-code: the same as the upload limit
    MAX_LINE = 1024**2
    CHUNK = 16 * 1024

    def self.read(path, name, max_bytes)
      out = String.new
      each_chunk(path, name, max_bytes) { |data| out << data } ? out : nil
    end

    def self.each_line(path, name)
      rest = String.new
      found = each_chunk(path, name, MAX_STREAM) do |data|
        lines = (rest << data).lines
        rest = lines.empty? || lines.last.end_with?("\n") ? String.new : lines.pop
        raise Bad, 'line too long' if rest.bytesize > MAX_LINE
        lines.each { |line| yield line }
      end
      yield rest if found && !rest.empty?
      found
    end

    # Yields the entry in pieces of at most CHUNK bytes. False if there is no
    # such entry. Raises TooLarge if it declares more than max_bytes.
    def self.each_chunk(path, name, max_bytes)
      File.open(path, 'rb') do |file|
        method, flags, crc, left, size, offset = entries(file)[name] || (return false)
        raise TooLarge if size > max_bytes
        raise Bad, 'encrypted or unknown method' if flags.odd? || ![0, 8].include?(method)
        file.seek(offset)
        local = file.read(30).to_s
        raise Bad, 'no local header' unless local.bytesize == 30 && local.start_with?("PK\3\4")
        file.seek(offset + 30 + local.unpack('@26vv').sum)
        raise Bad, 'entry past the end' if file.pos + left > file.size
        inflater = Zlib::Inflate.new(-Zlib::MAX_WBITS) if method == 8
        got = sum = 0
        piece = lambda do |data|
          raise Bad, 'larger than declared' if (got += data.bytesize) > size
          sum = Zlib.crc32(data, sum)
          yield data
        end
        while left > 0
          data = file.read([left, CHUNK].min) || raise(Bad, 'truncated')
          left -= data.bytesize
          inflater ? inflater.inflate(data, &piece) : piece.call(data)
        end
        raise Bad, 'size or CRC mismatch' unless got == size && sum == crc && (inflater.nil? || inflater.finished?)
        true
      ensure
        inflater&.close
      end
    rescue Zlib::Error, SystemCallError, IOError
      raise Bad
    end

    # A ZIP archive, as bytes, holding one file: stored, not compressed, with
    # its Unix permissions, which is what lets macOS unpack a file it can run.
    # The fields shared by the local header and the central directory entry
    # are: version needed 1.0, no flags, method 0 (stored), time and date
    # (fixed at midnight on 1 January 1980, the earliest a ZIP can say, so the
    # same file always gives the same archive), CRC-32, both sizes, the
    # name's length and no extra field. The central entry adds "version made
    # by" 0x031E (3 = Unix, APPNOTE 4.4.2) and the permissions in the top 16
    # bits of the external attributes (4.4.15), beside the bit for a regular file.
    REGULAR_FILE = 0o100000

    def self.store(name, data, mode)
      name = name.b
      data = data.b
      shared = [10, 0, 0, 0, 0x21, Zlib.crc32(data), data.bytesize, data.bytesize, name.bytesize, 0].pack('vvvvvVVVvv')
      local = "PK\3\4".b + shared + name
      central = "PK\1\2".b + [0x031E].pack('v') + shared + [0, 0, 0, (REGULAR_FILE | mode) << 16, 0].pack('vvvVV') + name
      ending = "PK\5\6".b + [0, 0, 1, 1, central.bytesize, local.bytesize + data.bytesize, 0].pack('vvvvVVv')
      local + data + central + ending
    end

    # name => [method, flags, crc, compressed size, size, local header offset]
    def self.entries(file)
      file.seek([file.size - 65_557, 0].max) # 22-byte record + longest comment
      tail = file.read.to_s
      at = tail.rindex("PK\5\6")
      raise Bad, 'not a ZIP archive' unless at && at + 22 <= tail.bytesize
      count, length, start = tail.unpack("@#{at + 10}vVV")
      raise Bad, 'central directory out of range' if start + length > file.size - tail.bytesize + at
      file.seek(start)
      directory = file.read(length).to_s
      pos = 0
      Array.new(count) do
        raise Bad, 'bad central directory' unless pos + 46 <= directory.bytesize && directory[pos, 4] == "PK\1\2"
        flags, method, crc, packed, size, name_length, extra, comment, offset =
          directory.unpack("@#{pos + 8}vv@#{pos + 16}VVVvvv@#{pos + 42}V")
        entry = [directory[pos + 46, name_length].force_encoding('UTF-8'), [method, flags, crc, packed, size, offset]]
        pos += 46 + name_length + extra + comment
        entry
      end.to_h
    end
  end
end
