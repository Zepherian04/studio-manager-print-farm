-- The print farm's settings, one row for each service space, edited by admins
-- on the Settings page. A space with no row uses these defaults. Safe to run
-- more than once.
--
-- The filament notice: the threshold in grams, and the rolling period in days
-- (empty: every print ever counts).
--
-- The five tech approval checks, each on or off. A print that trips one that
-- is on needs the member's tick that a tech approved it; it is never refused.
--   grams      the file uses at least approval_grams of filament
--   hours      the file's estimate is longer than approval_hours
--   colours    the file uses at least approval_colours different colours
--   materials  the file uses at least approval_materials different materials
--   products   the file uses a filament whose code is not in allowed_products
--              (codes from print_farm_filaments, separated by commas)
-- The defaults: no approval needed under 200 g,
-- 12 hours or less, one colour, one material, and Bambu PLA Basic (GFA00) only.

CREATE TABLE IF NOT EXISTS `print_farm_settings` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `service_space_id` int(11) NOT NULL,
  `notice_grams` int(11) NOT NULL DEFAULT 1000,
  `rolling_days` int(11) DEFAULT NULL,
  `check_grams` tinyint(1) NOT NULL DEFAULT 1,
  `approval_grams` int(11) NOT NULL DEFAULT 200,
  `check_hours` tinyint(1) NOT NULL DEFAULT 1,
  `approval_hours` int(11) NOT NULL DEFAULT 12,
  `check_colours` tinyint(1) NOT NULL DEFAULT 1,
  `approval_colours` int(11) NOT NULL DEFAULT 2,
  `check_materials` tinyint(1) NOT NULL DEFAULT 1,
  `approval_materials` int(11) NOT NULL DEFAULT 2,
  `check_products` tinyint(1) NOT NULL DEFAULT 1,
  `allowed_products` varchar(2000) NOT NULL DEFAULT 'GFA00',
  `created_at` datetime DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `print_farm_settings_space` (`service_space_id`)
) ENGINE=InnoDB;
