# The Studio Manager module

An add-on for Studio Manager, `unl/reservations`, that lets members print from OrcaSlicer through their reservations. It is the middle of the flow from OrcaSlicer to Studio Manager to the printer system. Studio Manager loads it, and none of Studio Manager's files are changed.

It does nothing unless Studio Manager's `config/server.json` has a `print_farm` block.

- Installing, settings, updating and removing: [docs/install-studio-manager.md](../docs/install-studio-manager.md)
- The print rules, the plugin API and the security model: [docs/DESIGN.md](../docs/DESIGN.md)

## What is here

| Path | Purpose |
|---|---|
| `init.rb` | The entry point Studio Manager loads |
| `host.rb` | The only file that uses anything inside Studio Manager. If a Studio Manager update breaks the module, the fix is here |
| `lib/printer_system.rb` | The one interface to printers, with its two clients `fleet_hub_client.rb` and `bambuddy_client.rb` |
| `lib/print_jobs.rb` | The print rules, sending a print, and counting its filament |
| `lib/sliced_file.rb`, `lib/archive.rb` | Reading a sliced `.gcode.3mf` file safely |
| `lib/sign_in.rb` | Sign-in codes and tokens for OrcaSlicer |
| `lib/status_view.rb`, `lib/shared_cache.rb` | What OrcaSlicer is told about each printer, from a cache shared by every worker |
| `lib/reconciler.rb` | Following prints to their end |
| `lib/plugin_bundle.rb` | The plugin download for each operating system |
| `models/` | The module's own tables |
| `routes/` | The plugin API and the pages |
| `views/` | The pages, shown inside Studio Manager's own layout |
| `scripts/reconcile.rb` | The reconciler, run from cron |
| `scripts/filament_catalog.rb` | Regenerates `sql/006_filament_catalog.sql` from OrcaSlicer's filament list |
| `sql/` | The tables, in order. Every file is safe to run again |
| `test/` | Unit tests |

## Pages

| Address | Who | What |
|---|---|---|
| `/print-farm/` | Members | Links to the pages below |
| `/print-farm/set-up-orcaslicer/` | Members | Instructions and the installer downloads |
| `/print-farm/devices/` | Members | Connected Devices: each OrcaSlicer signed in, with Disconnect |
| `/admin/print-farm/` | Staff with "Manage Print Farm" | Printers and Settings |

Every page uses Studio Manager's own layout and the UNL framework's classes. The module adds no stylesheet.

## Changing a table

A change to a table that already exists ships as a new numbered file that adds the column only if it is missing. `sql/007_local_prints.sql` is the pattern. The older `CREATE TABLE` is left as it was, so a new server and an updated one reach the same tables by running the same files.

## Tests

On Ruby 2.6 or later, from the repository's top folder:

```sh
ruby -e 'Dir["studio-manager-module/test/test_*.rb"].each { |file| require File.expand_path(file) }'
```

| File | What it tests |
|---|---|
| `test_archive.rb` | The ZIP reader and writer, with damaged and oversized input |
| `test_sliced_file.rb` | The figures read from a real OrcaSlicer slice, `test/files/x1e-two-cubes.gcode.3mf` |
| `test_plugin_bundle.rb` | The three downloads, built from the real plugin and installers |

These cover the parts that need no Studio Manager. The routes, the print rules and both printer system clients need a running Studio Manager and database. They are exercised by a scripted end-to-end test against a copy of Studio Manager with simulated printers, kept outside this repository.
