-- What Studio Manager does with a print started at the printer (from USB, the
-- screen or another slicer), not sent through Studio Manager. Set by admins on
-- the Settings page:
--   never                Leave it running. The default.
--   without_reservation  Stop it unless someone holds a reservation on the
--                        printer's tool at that moment.
--   always               Stop it.
-- Safe to run more than once: the column is added only if it is missing. Checked
-- through information_schema, which MariaDB and MySQL both have.

SET @print_farm_add = (
  SELECT IF(COUNT(*) = 0,
            'ALTER TABLE `print_farm_settings` ADD COLUMN `local_prints` varchar(32) NOT NULL DEFAULT ''never''',
            'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'print_farm_settings' AND COLUMN_NAME = 'local_prints'
);
PREPARE print_farm_step FROM @print_farm_add;
EXECUTE print_farm_step;
DEALLOCATE PREPARE print_farm_step;
