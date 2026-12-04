-- One row for each printer the printer system has reported, and the tool it is
-- linked to. Safe to run more than once.
--
-- A column named hub_ holds what the printer system reports, whichever system
-- the shop uses: hub_name is the name of the Fleet Hub in the print_farm config
-- block, or "bambuddy"; hub_serial is the printer's serial number;
-- hub_printer_name is its name there. on_hub says the printer system still
-- reports it. display_name is the name staff gave it, and public_id the id
-- OrcaSlicer is given.

CREATE TABLE IF NOT EXISTS `print_farm_printers` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `service_space_id` int(11) NOT NULL,
  `hub_name` varchar(255) NOT NULL,
  `hub_serial` varchar(255) NOT NULL,
  `hub_printer_name` varchar(255) DEFAULT NULL,
  `model` varchar(255) DEFAULT NULL,
  `display_name` varchar(255) DEFAULT NULL,
  `public_id` varchar(32) NOT NULL,
  `resource_id` int(11) DEFAULT NULL,
  `on_hub` tinyint(1) NOT NULL DEFAULT 1,
  `created_at` datetime DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `print_farm_printers_serial` (`service_space_id`, `hub_serial`),
  UNIQUE KEY `print_farm_printers_public_id` (`public_id`),
  UNIQUE KEY `print_farm_printers_resource` (`resource_id`)
) ENGINE=InnoDB;
