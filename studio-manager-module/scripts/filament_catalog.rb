# Writes sql/006_filament_catalog.sql from the filament list OrcaSlicer ships:
# one row for each Bambu filament code, with its name, its material type and
# OrcaSlicer's own code for it. Run it again against a newer OrcaSlicer:
#
#   ruby scripts/filament_catalog.rb /path/to/OrcaSlicer/resources > sql/006_filament_catalog.sql
#
# The list is resources/printers/bambu_filament_ids.json, which OrcaSlicer
# itself uses to translate between the two kinds of code. Codes that are not
# on it are added by the module as it sees them, in sliced files and in the
# printers' AMS reports (lib/filament_catalog.rb).

require 'json'

source = File.join(ARGV.fetch(0), 'printers', 'bambu_filament_ids.json')
list = JSON.parse(File.read(source))

quote = ->(text) { "'" + text.to_s.gsub("'", "''") + "'" }
rows = list['filaments'].map { |orca_code, entry| [entry['bambu_id'], entry['name'], entry['type'], orca_code] }
                        .reject { |code, _, _, _| code.to_s.empty? }
                        .uniq(&:first).sort

puts <<~SQL
  -- The filaments the shop can clear for printing without tech approval, as a
  -- list to pick from on the Settings page. One row for each Bambu filament code
  -- (the code a sliced file and a printer's AMS give, such as GFA00 for Bambu
  -- PLA Basic). Safe to run more than once.
  --
  -- Made by scripts/filament_catalog.rb from OrcaSlicer's own list,
  -- #{list['source']}, generated #{list['generated']}. Do not edit by hand: run
  -- the script again. learned is 1 for a code the module added because it saw
  -- it in a sliced file or an AMS report.

  CREATE TABLE IF NOT EXISTS `print_farm_filaments` (
    `id` int(11) NOT NULL AUTO_INCREMENT,
    `code` varchar(16) NOT NULL,
    `orca_code` varchar(16) DEFAULT NULL,
    `name` varchar(120) NOT NULL,
    `material` varchar(32) NOT NULL,
    `learned` tinyint(1) NOT NULL DEFAULT 0,
    `created_at` datetime DEFAULT NULL,
    `updated_at` datetime DEFAULT NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `print_farm_filaments_code` (`code`)
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

  INSERT IGNORE INTO `print_farm_filaments` (`code`, `orca_code`, `name`, `material`, `created_at`, `updated_at`) VALUES
SQL
puts rows.map { |code, name, material, orca| "  (#{[code, orca, name, material].map(&quote).join(', ')}, UTC_TIMESTAMP(), UTC_TIMESTAMP())" }.join(",\n") + ';'
