-- One row for each print Studio Manager sent to a printer, and one row for each
-- filament in it. Safe to run more than once.
--
-- job_number is the task name the printer is given. It is random and says
-- nothing about the member. task_name is the name the printer system said the
-- printer would show for the job: the job number, or for Bambuddy, which keeps
-- one copy of identical files, the job number of the first time the file was
-- sent. system_ref is what the printer system calls the job while it waits to
-- start (for Bambuddy, its queue entry and library file), so the member's Stop
-- can withdraw it. layer_table is the filament-by-layer table: for each layer,
-- the millimetres of each filament the file has pushed out by the end of that
-- layer, as JSON. It is how a print that stops early is counted.

CREATE TABLE IF NOT EXISTS `print_farm_jobs` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `service_space_id` int(11) NOT NULL,
  `user_id` int(11) NOT NULL,
  `printer_id` int(11) NOT NULL,
  `resource_id` int(11) NOT NULL,
  `reservation_id` int(11) DEFAULT NULL,
  `job_number` varchar(16) NOT NULL,
  `task_name` varchar(255) DEFAULT NULL,
  `system_ref` varchar(64) DEFAULT NULL,
  `file_name` varchar(255) NOT NULL,
  `plate` int(11) NOT NULL,
  `estimated_seconds` int(11) NOT NULL,
  `tech_approved` tinyint(1) NOT NULL DEFAULT 0,
  `state` varchar(16) NOT NULL,
  `stop_requested` tinyint(1) NOT NULL DEFAULT 0,
  `highest_layer` int(11) NOT NULL DEFAULT 0,
  `highest_progress` int(11) NOT NULL DEFAULT 0,
  `layer_table` mediumtext DEFAULT NULL,
  `approximate` tinyint(1) NOT NULL DEFAULT 0,
  `ended_at` datetime DEFAULT NULL,
  `created_at` datetime DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `print_farm_jobs_number` (`job_number`),
  KEY `print_farm_jobs_printer` (`printer_id`, `created_at`),
  KEY `print_farm_jobs_user` (`user_id`, `ended_at`),
  KEY `print_farm_jobs_state` (`state`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `print_farm_job_filaments` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `job_id` int(11) NOT NULL,
  `position` int(11) NOT NULL,
  `material` varchar(64) NOT NULL,
  `color` varchar(16) NOT NULL,
  `estimated_grams` decimal(10,2) NOT NULL,
  `counted_grams` decimal(10,2) DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `print_farm_job_filaments_job` (`job_id`)
) ENGINE=InnoDB;
