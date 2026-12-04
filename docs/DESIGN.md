# Design

How the print farm is put together, and why. Written for someone reviewing or maintaining the code.

## The parts

```
OrcaSlicer plugin  --HTTPS-->  Studio Manager + module  -->  printer system  -->  printers
   orca-plugin/                studio-manager-module/       Fleet Hub or Bambuddy
```

- **The plugin** runs inside OrcaSlicer as a printer agent, the interface OrcaSlicer 2.5 gives plugins that stand in for a printer's network connection. To OrcaSlicer a farm printer looks like a Bambu printer on the local network.
- **The module** is loaded by Studio Manager and shares its process, database and sign-in. It owns every decision.
- **The printer system** is the one thing that talks to printers. The module supports two, behind one interface in `lib/printer_system.rb`: Bambu Fleet Hubs and Bambuddy.

## Rules the code is held to

1. **Studio Manager decides.** The plugin is treated as untrusted input. Every figure used in a decision is read from the uploaded file on the server.
2. **OrcaSlicer never receives personal data.** No name, username, email, role or account number is in any API answer, log line or error message.
3. **Nothing is specific to one shop.** Printers, models and addresses come from config, admin settings or the printer system. The one exception is the name people see in OrcaSlicer, set in two lines of `print_farm.py`.
4. **Studio Manager's code is not changed.** Every use of something inside Studio Manager goes through `studio-manager-module/host.rb`.
5. **The plugin API never answers 401.** Studio Manager's sign-in layer turns a 401 into a redirect to the sign-in page. The API answers 403 with an error code.

## Signing in

The flow is OAuth for native apps, RFC 8252, with PKCE.

1. The plugin opens the member's browser at a listener on `127.0.0.1`, which redirects to Studio Manager with a PKCE challenge.
2. The member signs in to Studio Manager as usual.
3. Studio Manager redirects the browser back to the listener with a one-time code. It sends a code only to a loopback address.
4. The plugin trades the code and its PKCE secret for a token.

The code lasts two minutes and works once. The token is 256 random bits, lasts 30 days and is stored on the server only as a SHA-256 hash. A member lists and revokes their tokens on the Connected Devices page.

## The print rules

A print is accepted only if every rule holds, checked in this order in `lib/print_jobs.rb`:

1. The member still exists.
2. The printer is linked to a tool the member may reserve, and the tool is not locked out.
3. The member holds a reservation on that tool now.
4. The file is a sliced plate for that printer's model.
5. The print ends before the reservation does.
6. The printer is online and idle.
7. If the print trips a tech approval check, the member has ticked that a tech approved it.

Admins see every linked printer in OrcaSlicer and may pause, resume or stop any print. They still need a reservation to send one.

Tech approval checks are set by admins: grams, hours, number of colours, number of materials, and which filaments need no approval. A separate build plate warning asks the member to confirm a non-standard plate. Neither ever refuses a print outright.

The uploaded file is deleted from the server when the request ends, whatever the outcome.

## Filament

- A finished print counts the grams the slicer recorded in the file.
- A print that stops early counts what the G-code had extruded by the last layer the printer completed. That table is built when the print is accepted, by `lib/sliced_file.rb`.
- A file with no layer marks counts its estimate times the highest progress seen, marked approximate.

Each member's home page shows one line with their total for the period. Nothing is blocked, and none of it is sent to OrcaSlicer.

## Following a print

`scripts/reconcile.rb` runs from cron once a minute. It asks the printer system what each printer is doing, closes jobs that ended, counts their filament, and can stop a print that was started at the printer itself if an admin has turned that on.

Status and camera pictures reach OrcaSlicer through a file cache shared by every web worker, so many OrcaSlicers cost one request to the printer system every few seconds.

## The plugin API

All under `/api/print-farm/v1/`. All JSON except the camera picture and the plugin file. Every call but the first needs `Authorization: Bearer <token>`. A missing or unknown token gets `403` with `{"error": "not_authenticated"}`.

| Call | Answer |
|---|---|
| `POST token` with `code`, `code_verifier`, `redirect_uri` | `{"access_token", "expires_in"}` |
| `GET session` | `{"authenticated": true, "expires_in"}` |
| `DELETE session` | Revokes the token |
| `GET printers` | `{"printers": [{"id", "name", "model"}], "plugin_version", "plugin_sha256"}` |
| `GET plugin` | The plugin file this site hands out, for a plugin updating itself |
| `GET status` | `{"interval", "printers": [...]}` with each printer's state, progress, temperatures and AMS |
| `GET printers/:id/camera` | A JPEG, or `404` |
| `POST printers/:id/prints` | Multipart upload. `200`, `403 refused`, `409 tech_approval_needed`, `400 bad_file`, `413 too_large`, `502 printer_system` |
| `POST printers/:id/control` | `{"action": "pause" \| "resume" \| "stop"}` |

Every answer is built field by field from an allow-list. Printer serial numbers, addresses and the linked tool are never returned. Whether a job is the member's own, and its name, are returned only to that member.

## Handing out the plugin

`lib/plugin_bundle.rb` builds one download for each operating system: an installer followed by the plugin, with the site's address written into the plugin's one `STUDIO_MANAGER = ...` line. The format is described once, in [orca-plugin/install/README.md](../orca-plugin/install/README.md). Every member of a site gets the same bytes.

The plugin updates itself when the member clicks **Update now**. It fetches `GET plugin` from the Studio Manager it is signed in to, checks the SHA-256 that `GET printers` gave, checks that the file compiles and names the same plugin, address and sign-in port, and replaces its own file in one step. A failure changes nothing on disk.

## Security

| Concern | Control |
|---|---|
| OrcaSlicer learning who the member is | No identity field exists in any API answer. Sign-in happens in the system browser |
| A stolen token | Stored hashed on the server, expires in 30 days, revocable. It grants printing only while its member holds a reservation, and reveals nothing about them |
| The token on the member's disk | A file readable by the member's account only. Another plugin in the same OrcaSlicer could read it |
| The token on the network | The plugin refuses plain HTTP to any computer but its own |
| Signing in someone else's OrcaSlicer | Codes go only to a loopback address, last two minutes, work once and need the plugin's PKCE secret |
| Cross-site request forgery | The API accepts bearer tokens only and ignores cookies. The module's forms carry a CSRF token |
| A malicious upload | Size limit. The module's own ZIP reader never inflates past an entry's declared size and refuses anything OrcaSlicer does not write. Nothing is extracted to disk or executed |
| Leaking other members' activity | Job names and ownership are returned only to the job's owner |
| Printer system credentials | Files readable only by the app's user, outside the web root and outside git |
| A changed plugin reaching members | Whoever controls the Studio Manager server controls the plugin it hands out. The SHA-256 check guards against a damaged download, not against the server. The protection is the server's own security and HTTPS |

## What may break

The project leans on details other programs do not promise. Each is kept in one place, so a fix is one edit.

| Depends on | Kept in | How a break shows |
|---|---|---|
| Studio Manager's helpers, layout, models and page markers | `studio-manager-module/host.rb` | A module page fails, or the home page line and admin button are left out |
| rest-client's `net_http_object` | `PrinterSystem::Request` in `lib/printer_system.rb` | The first call to the printer system fails with an error naming the method |
| The Fleet Hub API | `lib/fleet_hub_client.rb` | The Printers page is empty or printing fails with `502` |
| Bambuddy's API, read from its source at commit `1aa7bce` | `lib/bambuddy_client.rb` | The same |
| The contents of a sliced `.gcode.3mf` file | `lib/sliced_file.rb` | Prints are refused as "not a sliced print file" |
| The status report OrcaSlicer expects from a Bambu printer | `FarmPrinter` in `print_farm.py` | The Device tab shows wrong or empty values |
| OrcaSlicer's bundled printer and filament lists | `read_bambu_models` and `_load_filament_ids` | No printers appear, or filament sync picks generic presets. The log says which |
| OrcaSlicer's local preset bundle format, and unlocking a printer by selecting its preset | The `presets` section of `print_farm.py` | Printers do not appear, or ask for an access code |
| The exact text OrcaSlicer compares for a plugin's permissions | The `permissions` section of `print_farm.py` and the installers' grant lines | OrcaSlicer asks for permission at each use |
| That a plugin may replace its own file | `_replace_plugin_file` | **Update now** fails and the member is sent to the download page |
| The format of `OrcaSlicer.conf` and `.install_state.json` | The two installers | The installer stops with a message, or the plugin is left switched off |

Comments in the code cite the file and line of OrcaSlicer 2.5.1's source for each of these. The plugin shows a notice once at each start in an OrcaSlicer newer than the release series it was tested with. That is `TESTED_ORCA_VERSION` in `print_farm.py`.

## Known gaps against Bambu's own plugin

- Fields the printer system does not report are left empty, never invented.
- Lights, speed, temperature and AMS controls do nothing.
- The camera is still pictures, about three a second.
- The printer preset changes by itself for a moment for each new printer, to unlock it.
- The printers appear only while a **Design Hub** preset is selected.
- Sign out and Reconnect are in OrcaSlicer's Plugins window, not on its home page.
- After a refusal the print window stays on "Task canceled." until its Cancel button is pressed.
- A printer removed on the server stays in OrcaSlicer's device list, offline.

## Left out on purpose

- Staff pages for a live printer board, a print log and usage by person. Admins use OrcaSlicer itself.
- Shop filament and process presets. The plugin handles printers only.
- Reserving from inside OrcaSlicer. A refusal can open Studio Manager's reservation page in the browser.
- Log retention. Everything is kept until a retention policy is decided.
