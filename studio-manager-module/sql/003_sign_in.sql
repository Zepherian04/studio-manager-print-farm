-- Signing in from OrcaSlicer: the tokens handed out, and the one-time codes a
-- browser carries back to the plugin. Safe to run more than once.

-- One row for each OrcaSlicer a member has signed in. The token itself is never
-- stored, only its SHA-256 hash.
CREATE TABLE IF NOT EXISTS `print_farm_tokens` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `service_space_id` int(11) NOT NULL,
  `user_id` int(11) NOT NULL,
  `token_hash` char(64) NOT NULL,
  `last_used_at` datetime DEFAULT NULL,
  `expires_at` datetime NOT NULL,
  `revoked_at` datetime DEFAULT NULL,
  `created_at` datetime DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `print_farm_tokens_hash` (`token_hash`),
  KEY `print_farm_tokens_user` (`user_id`)
) ENGINE=InnoDB;

-- One row for each code a signed-in browser has carried back to a plugin and
-- the plugin has not yet traded. Rows last two minutes and work once.
CREATE TABLE IF NOT EXISTS `print_farm_device_grants` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `service_space_id` int(11) NOT NULL,
  `code_hash` char(64) NOT NULL,
  `code_challenge` varchar(128) NOT NULL,
  `redirect_uri` varchar(255) NOT NULL,
  `user_id` int(11) NOT NULL,
  `expires_at` datetime NOT NULL,
  `created_at` datetime DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `print_farm_device_grants_code` (`code_hash`)
) ENGINE=InnoDB;
