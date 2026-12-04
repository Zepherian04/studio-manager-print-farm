# Print farm module for Studio Manager (unl/reservations).
#
# Studio Manager loads this file. It does nothing unless Studio Manager's
# config (config/server.json) has a "print_farm" block, so having the module
# installed changes nothing for a shop that has not configured it.

module PrintFarm
  # The module's own version, shown on its admin page. It is independent of the
  # OrcaSlicer plugin's version: the two agree through the plugin API's
  # address, /api/print-farm/v1/. The plugin's version is written in one
  # place, the plugin file's own header, and the module reads it from there
  # (lib/plugin_bundle.rb) to tell a plugin which version this site hands out.
  VERSION = '0.5.0'.freeze
  ROOT_DIR = File.expand_path(__dir__).freeze
  VIEWS_DIR = File.join(ROOT_DIR, 'views').freeze

  # The commit of unl/reservations this version was last tested against.
  TESTED_AGAINST = '498fae0fc3ae24990298efb758a6e20e882832c5'.freeze

  def self.configured?
    defined?(::CONFIG) && ::CONFIG['print_farm'].is_a?(Hash)
  end

  # Loads the module. Studio Manager gets everything. The cron script
  # (scripts/reconcile.rb) passes false and gets everything but the pages.
  def self.load_all(with_routes = true)
    require File.join(ROOT_DIR, 'host')
    return false unless configured?
    folders = with_routes ? %w[lib models routes] : %w[lib models]
    folders.each do |folder|
      Dir.glob(File.join(ROOT_DIR, folder, '*.rb')).sort.each { |file| require file }
    end
    true
  end
end

PrintFarm.load_all if PrintFarm.configured?
