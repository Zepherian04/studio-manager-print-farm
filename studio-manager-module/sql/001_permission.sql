-- The one permission the print farm module adds. It gates the module's admin pages.
-- The number is kept well away from Studio Manager's own permissions.
-- The number 1001 is written here and is also the module's default
-- (DEFAULT_PERMISSION_ID in host.rb). Nothing ties the two together: a shop that
-- sets "permission_id" in the print_farm config block must change the number in
-- this file to match before running it, and again after every update of the module.
-- Safe to run more than once.

INSERT IGNORE INTO `permissions` (`id`, `name`) VALUES (1001, 'Manage Print Farm');
