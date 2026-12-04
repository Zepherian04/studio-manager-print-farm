# Installing on Studio Manager

For the person who runs the Studio Manager server. About 20 minutes.

The module is an add-on. It edits no Studio Manager file, and it does nothing until Studio Manager's config has a `print_farm` block.

## Before you start

You need:

- A working Studio Manager, on Ruby 2.6, with shell access as the user the app runs as.
- A printer system the server can reach: one or more Bambu Fleet Hubs, or a Bambuddy server.
- For Fleet Hubs: the hub's API account, its client certificate and key, and Bambu's root CA certificate.
- For Bambuddy: an API key for a Bambuddy user that may read printers, control them, and use the queue, the library and the camera.
- HTTPS on Studio Manager's public address. The plugin refuses to send its token over plain HTTP.

## Install

1. **Clone this repository** on the server, outside Studio Manager's own folder.

   ```sh
   git clone <this repository's address> /opt/studio-manager-print-farm
   ```

   Keep the two folders `studio-manager-module` and `orca-plugin` side by side. The module hands out the plugin from the second one.

2. **Tell Studio Manager to load the module.** In Studio Manager's `routes/` folder, create `zz_print_farm.rb` with one line:

   ```ruby
   require '/opt/studio-manager-print-farm/studio-manager-module/init'
   ```

3. **Add a `print_farm` block** to Studio Manager's `config/server.json`.

   For Fleet Hubs:

   ```json
   "print_farm": {
     "backend": "fleet_hub",
     "hubs": [ {
       "name": "main",
       "url": "https://hub.example.invalid:8443",
       "username": "the hub's API account",
       "password": "its password",
       "client_cert": "/full/path/to/client.crt",
       "client_key": "/full/path/to/client.key",
       "ca_file": "/full/path/to/bambu-root-ca.crt"
     } ],
     "storage_dir": "/full/path/to/a/folder/outside/the/web/root"
   }
   ```

   For Bambuddy:

   ```json
   "print_farm": {
     "backend": "bambuddy",
     "bambuddy": {
       "url": "http://bambuddy.example.invalid:8000",
       "api_key_file": "/full/path/to/a/file/holding/the/api/key"
     },
     "storage_dir": "/full/path/to/a/folder/outside/the/web/root"
   }
   ```

   The key file, the certificate key and `storage_dir` must be readable only by the app's user. Never commit any of them.

4. **Create the tables.** Run every file in `studio-manager-module/sql/` against Studio Manager's database, in order.

   ```sh
   for file in /opt/studio-manager-print-farm/studio-manager-module/sql/*.sql; do
     mysql -u DB_USER -p DB_NAME < "$file"
   done
   ```

   Each file is safe to run again.

5. **Schedule the reconciler.** It follows running prints and counts their filament. Add this to the app user's crontab:

   ```
   * * * * * cd /path/to/studio-manager && flock -n /tmp/print-farm-reconcile.lock bundle exec ruby /opt/studio-manager-print-farm/studio-manager-module/scripts/reconcile.rb
   ```

6. **Restart Unicorn.**

7. **Give staff the "Manage Print Farm" permission** in Studio Manager's admin screens.

## First use

1. Open **Admin**, then **Bambu Management**, then **Printers**. Every printer the printer system reports is listed.
2. Link each printer to the tool members reserve. A printer that is not linked is never shown to OrcaSlicer.
3. Open **Settings** and set the filament notice, the tech approval checks and the build plate warning.
4. Open `/print-farm/set-up-orcaslicer/` and follow [install-orcaslicer.md](install-orcaslicer.md) on your own computer to confirm the whole path.

## Settings in `server.json`

A change takes effect when Unicorn restarts.

| Key | What it does | Default |
|---|---|---|
| `backend` | The printer system: `fleet_hub` or `bambuddy` | `fleet_hub` |
| `hubs` | A list with one entry for each Fleet Hub | Needed for `fleet_hub` |
| `hubs[].name` | A label for the hub, stored with each printer it reports | None |
| `hubs[].url` | Where the hub listens | None |
| `hubs[].username`, `hubs[].password` | The hub's API account | None |
| `hubs[].client_cert`, `hubs[].client_key` | The client certificate the hub requires, and its key | None |
| `hubs[].ca_file` | The CA the hub's certificate is checked against | The system's CAs |
| `bambuddy.url` | Where Bambuddy listens | Needed for `bambuddy` |
| `bambuddy.api_key_file` | A file holding a Bambuddy API key | Needed for `bambuddy` |
| `storage_dir` | A writable folder outside the web root. Holds a print file while it is passed on, and the shared status cache | Always needed |
| `max_upload_bytes` | The largest print file accepted | 2147483648 |
| `permission_id` | The id of the "Manage Print Farm" permission row. If 1001 is taken in your `permissions` table, set another number here and change it in `sql/001_permission.sql` before running that file | 1001 |

Everything else is set by an admin on the web.

## Updating

```sh
cd /opt/studio-manager-print-farm && git pull
```

Then run every file in `sql/` again, as in step 4, and restart Unicorn. No setting is lost.

Members are then offered the new plugin inside OrcaSlicer. Nobody needs to reinstall.

## When Studio Manager itself is updated

The module uses parts of Studio Manager that are not a promised interface. Every such use is in `studio-manager-module/host.rb`. After a Studio Manager update, check that the module's pages load, that a member's home page shows the filament line, and that a print can be sent. If something broke, the fix belongs in `host.rb`. Then set `TESTED_AGAINST` in `init.rb` to the new Studio Manager commit.

## Removing

1. Delete `routes/zz_print_farm.rb` and the cron line.
2. Restart Unicorn.
3. Drop the tables whose names start with `print_farm_`, and delete the "Manage Print Farm" row from `permissions`.
4. Remove the `print_farm` block from `server.json`.

## If something goes wrong

| What you see | Likely cause |
|---|---|
| The Printers page is empty | The printer system cannot be reached. Check the address, the certificate paths or the key file, and Unicorn's error log |
| The set-up page says the installer cannot be downloaded | The `orca-plugin` folder is missing beside the module, or Studio Manager's `app` `URL` in its config is not a plain `http` or `https` address. Unicorn's error log gives the reason |
| OrcaSlicer says it cannot reach Studio Manager safely | The site's public address is plain HTTP |
| Prints never finish in the log, or filament is not counted | The reconciler is not running. Check the cron line |
