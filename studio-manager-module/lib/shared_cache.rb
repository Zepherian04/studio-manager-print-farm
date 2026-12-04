# A short-lived cache shared by every web worker and the reconciler: one file
# for each entry, in the storage directory, outside the web root.
#
# Many OrcaSlicers ask for status every few seconds. Only the first request in
# each interval asks the printer system. The others, in any worker, read its
# answer from the file. A failed answer is kept for the same interval, so a
# printer system that is down is asked again only every few seconds.

require 'fileutils'

module PrintFarm
  module SharedCache
    # How long a request waits while another process asks the printer system,
    # and how old an answer it then takes instead. Keep this: a printer
    # system that trickles its answer is not bounded by the clients' timeouts
    # (see the notes in lib/fleet_hub_client.rb and lib/bambuddy_client.rb),
    # and without it every web worker would queue behind one slow answer.
    LOCK_WAIT = 2
    STALE_SECONDS = 30

    # The value stored under name if it is younger than seconds. Otherwise
    # runs the block, one process at a time, and stores and returns its value,
    # a String. If another process has been running it for LOCK_WAIT seconds,
    # returns the last value up to STALE_SECONDS old, or nil, and does not wait.
    def self.fetch(name, seconds)
      path = File.join(directory, name.gsub(/[^A-Za-z0-9._-]/, '_'))
      value = fresh(path, seconds)
      return value unless value.nil?
      File.open("#{path}.lock", File::RDWR | File::CREAT, 0o600) do |lock|
        give_up = Time.now + LOCK_WAIT
        until lock.flock(File::LOCK_EX | File::LOCK_NB)
          return fresh(path, STALE_SECONDS) if Time.now > give_up
          sleep 0.1
        end
        value = fresh(path, seconds)
        return value unless value.nil?
        value = yield.to_s
        File.binwrite("#{path}.#{Process.pid}", value)
        File.rename("#{path}.#{Process.pid}", path)
        value
      end
    end

    def self.fresh(path, seconds)
      return nil unless File.exist?(path) && Time.now - File.mtime(path) < seconds
      File.binread(path)
    end

    def self.directory
      path = File.join(Host.config['storage_dir'].to_s, 'cache')
      FileUtils.mkdir_p(path, :mode => 0o700)
      path
    end
  end
end
