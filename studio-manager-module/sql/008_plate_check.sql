-- The build plate warning: the plate a print was sliced for. A print on a
-- plate the shop does not list as standard gets a warning the member must
-- acknowledge with a tick of its own; it is not tech approval.
--   check_plates    on or off. On by default.
--   allowed_plates  the standard plate types, with no warning, as OrcaSlicer names
--                   them in a sliced file (lib/sliced_file.rb, PLATE_TYPES),
--                   separated by commas. Default: textured_plate, the Textured
--                   PEI Plate.
-- Safe to run more than once: each column is added only if it is missing.
-- Checked through information_schema, which MariaDB and MySQL both have.

SET @print_farm_add = (
  SELECT IF(COUNT(*) = 0,
            'ALTER TABLE `print_farm_settings` ADD COLUMN `check_plates` tinyint(1) NOT NULL DEFAULT 1',
            'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'print_farm_settings' AND COLUMN_NAME = 'check_plates'
);
PREPARE print_farm_step FROM @print_farm_add;
EXECUTE print_farm_step;
DEALLOCATE PREPARE print_farm_step;

SET @print_farm_add = (
  SELECT IF(COUNT(*) = 0,
            'ALTER TABLE `print_farm_settings` ADD COLUMN `allowed_plates` varchar(255) NOT NULL DEFAULT ''textured_plate''',
            'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'print_farm_settings' AND COLUMN_NAME = 'allowed_plates'
);
PREPARE print_farm_step FROM @print_farm_add;
EXECUTE print_farm_step;
DEALLOCATE PREPARE print_farm_step;
