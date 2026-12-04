# The OrcaSlicer plugin

The plugin that shows a shop's printers in OrcaSlicer and sends prints to Studio Manager. It is OrcaSlicer's end of the flow from OrcaSlicer to Studio Manager to the printer system.

| Here | What it is |
|---|---|
| `print_farm.py` | The plugin. One file, Python's standard library only. Its docstring maps the file |
| `install/` | The installers, and the format of the one file a member downloads. See [install/README.md](install/README.md) |
| `tests/` | The tests |

How a member installs it is in [docs/install-orcaslicer.md](../docs/install-orcaslicer.md).

## What it does

- **Signs in** through the member's browser. It stores an opaque token and is never told who the member is.
- **Lists printers** from `GET printers`, and writes one **Design Hub** printer preset per model. It writes no filament or process presets.
- **Shows status, AMS and camera** from Studio Manager. A field Studio Manager does not send is left empty.
- **Sends a print** by uploading the sliced file. Studio Manager's answer decides what the member sees: accepted, tech approval needed, build plate warning, or refused in Studio Manager's own words.
- **Pauses, resumes and stops** through Studio Manager.
- **Updates itself** when the member clicks **Update now**.

Where it differs from Bambu's own network plugin is listed in [docs/DESIGN.md](../docs/DESIGN.md), under "Known gaps against Bambu's own plugin".

## Working on it

Install from this folder with OrcaSlicer closed:

| System | Command |
|---|---|
| Windows | `install\install-windows.cmd` |
| macOS | `install/install-macos.command` |
| Linux, Flathub | `bash install/install-unix.sh` |

The plugin as it is in git talks to a Studio Manager at `http://localhost:9393`. That is the one line `STUDIO_MANAGER = ...` near the top of `print_farm.py`. Studio Manager writes its own address there in every copy it hands out.

The name people see and the version are each written twice in `print_farm.py`: once in the header OrcaSlicer reads, and once as a Python constant. A test fails if a pair disagrees.

Comments marked `UNCONFIRMED` describe behaviour read in OrcaSlicer's source that no run has yet shown.

## Tests

From the repository's top folder, with Python 3.9 or later:

```sh
python -m unittest discover -s orca-plugin/tests -v
```

| File | What it tests |
|---|---|
| `test_print_farm.py` | The printer list, sign-in and sign-out, refusals, what reaches the log, the token file, and that the installers grant exactly what the plugin asks for |
| `test_presets.py` | The preset folder the plugin writes, byte for byte |
| `test_update.py` | Updating in place: every check on the offered file, and that a failure changes nothing |
| `test_installers.py` | The installers, run for real against a made-up OrcaSlicer settings folder. The Windows ones run on Windows, the others on Linux |
| `fake_orca.py`, `support.py`, `bundle.py` | Shared: a stand-in for OrcaSlicer, an agent in a temporary folder, and the joining of the downloaded file |

The tests start no OrcaSlicer, open no browser and use no network. They show the plugin does what it assumes OrcaSlicer wants. Whether OrcaSlicer agrees is found only by [docs/testing-in-orcaslicer.md](../docs/testing-in-orcaslicer.md).

## Files the plugin writes

In OrcaSlicer's configuration folder, under `orca_plugins/plugin_data/print_farm`:

| File | What it holds |
|---|---|
| `plugin_log.txt` | What the plugin did. Never the token, a name, or a file or project name. Home folder paths are replaced with `<home>` |
| `printer_list.json` | Studio Manager's last good printer list, for an offline start |
| `activated_printers.json` | Which printers are unlocked |
| `first_selection_done.json` | So the first preset selection happens once |
| `sign_in_token.txt` | The stored sign-in, readable by the member's account only |

The presets are under `user/<profile>/_local/print-farm` in the same configuration folder.
