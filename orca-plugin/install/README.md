# The installers

What is here, and the format of the one file a member downloads. How a member installs the plugin is in [docs/install-orcaslicer.md](../../docs/install-orcaslicer.md).

| File | What it is |
|---|---|
| `install-windows.cmd` | What a person double-clicks on Windows. It runs `install-windows.ps1` |
| `install-windows.ps1` | The Windows installer itself |
| `install-unix.sh` | The installer for macOS, and for Linux when OrcaSlicer came from Flathub |
| `install-macos.command` | What a person double-clicks on macOS, when working from the repository. It runs `install-unix.sh` |

Each installer does the same four things with OrcaSlicer closed: puts the plugin in OrcaSlicer's plugin folder, switches it on, approves the permissions it asks for, and turns on "Use printer agents instead of print hosts". Each also removes the plugin with `-Uninstall` on Windows, or `--uninstall` elsewhere.

## Two ways to run them

**From the repository.** The installers take the plugin from `print_farm.py` in the folder above this one. This is for people working on the code.

**As one downloaded file.** Studio Manager's "Set up OrcaSlicer" page hands out one file per system, built from the files here with that site's address written into the plugin. The same installers run from inside it. Nothing is installed twice and no second copy of any logic exists: an installer looks for the marker lines described below in the file it was started from, and uses the plugin it finds there.

## One file to download

This is the one description of the format. Two things follow it and must be changed together with it: the code that builds the file, `studio-manager-module/lib/plugin_bundle.rb`, and the code that reads it, the installers here. The tests build it a third time, in `../tests/bundle.py`, and run the result.

A downloaded file is an installer followed by named sections. A section starts with a marker line that holds nothing else, and runs to the next marker line or the end of the file. Every part is given Unix line endings and a final newline before it is joined, so a marker is always a line of its own.

| System | File name | Line endings | Contents, in order |
|---|---|---|---|
| Windows | `print-farm-setup.cmd` | CRLF throughout | `install-windows.cmd`, the line `::==== install-windows.ps1 ====`, `install-windows.ps1`, the line `::==== print_farm.py ====`, `print_farm.py` |
| Linux | `print-farm-setup.sh` | LF throughout | `install-unix.sh`, the line `#==== print_farm.py ====`, `print_farm.py` |
| macOS | `print-farm-setup.zip` | | A ZIP with one entry, `print-farm-setup.command`, marked executable with mode 0755, holding exactly the Linux file's bytes. A file downloaded bare loses the executable mark, which is the only reason for the ZIP |

In the plugin, the one line that starts `STUDIO_MANAGER =` is replaced by `STUDIO_MANAGER = "<the site's address>"`. Nothing about the member goes into the file, so every member of a site is handed the same bytes.

What the installers rely on:

- **An installer stops before the first marker.** `install-windows.cmd` ends with `exit /b` and `install-unix.sh` with `exit 0`. Neither program reads past that line, so the text after it is never run as commands. Checking the whole Linux file with `bash -n` fails for the same reason, and means nothing.
- **A marker is found as a whole line.** No line of an installer or of the plugin may be exactly a marker line. The installers build the marker text out of pieces where they search for it, so their own lines are not markers.
- **The plugin is installed byte for byte as it is in the file**: with CRLF line endings from the Windows file and LF from the others. Python reads both.
- **Windows:** `install-windows.cmd` copies the `install-windows.ps1` section to a temporary file, runs it with `-ExecutionPolicy Bypass -File`, and deletes it. It names the downloaded file in the environment variable `PRINT_FARM_BUNDLE`, and the script reads the plugin from that file's last section. The script must stay plain ASCII, because Windows PowerShell reads a script without a byte-order mark in the computer's own code page.
- **macOS and Linux:** `install-unix.sh` looks for the marker in the file it was started as, and copies what follows to a temporary file. It works when started as `bash print-farm-setup.sh`, when double-clicked as a `.command`, and from a folder with spaces in its name.

## Testing

Run `python -m unittest discover -s orca-plugin/tests -v` from the repository's top folder. `test_installers.py` builds the three files and runs the installers for real against a made-up OrcaSlicer settings folder: the Windows ones on Windows, the macOS and Linux ones on Linux with `flatpak`, `pgrep` and `uname` faked. The macOS installer has never been run on a Mac.
