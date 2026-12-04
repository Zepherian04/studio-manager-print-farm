#!/usr/bin/env bash
# Installs the print farm plugin into OrcaSlicer 2.5.1 on macOS, and on Linux
# when OrcaSlicer was installed from Flathub.
#
#   bash install-unix.sh [--uninstall] [--yes]
#
# It runs two ways from this one file (README.md in this folder, "One file to
# download"):
#   - from the repository, with print_farm.py in the folder above. On macOS,
#     double-click install-macos.command, which runs this file;
#   - as the file a member downloads from Studio Manager, which is this file
#     with the plugin added after a marker line at its end.
#
# With OrcaSlicer closed, it does what would otherwise be four steps inside
# OrcaSlicer: install the plugin, switch it on, approve its permissions, and
# tick Preferences > Developer > "Use printer agents instead of print hosts".
# OrcaSlicer reads these files when it starts. It lets no plugin write the two
# files that hold the approvals and the preference (.install_state.json and
# OrcaSlicer.conf), and it rewrites its settings file while it runs, so this
# must happen from outside, while OrcaSlicer is closed.
#
# The same steps as install-windows.ps1. The file formats are OrcaSlicer
# 2.5.1's own and undocumented (src/slic3r/plugin/PluginFsUtils.cpp
# write_install_state, and src/libslic3r/AppConfig.cpp). Outside Windows the
# settings file is plain JSON with no checksum line (AppConfig.cpp writes and
# checks one on Windows only). A later OrcaSlicer may change either. The
# settings file is backed up first.
#
# Written for the bash 3.2 that macOS ships. This has never been run on a Mac:
# the macOS lines below were not checked against OrcaSlicer's source, and were
# tried only on Linux with macOS's answers faked.

set -euo pipefail

APP_ID="com.orcaslicer.OrcaSlicer"          # OrcaSlicer's name on Flathub
UNINSTALL=0
YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) UNINSTALL=1 ;;
    --yes) YES=1 ;;
    *) echo "Unknown option: $1"; echo "Usage: bash $(basename "$0") [--uninstall] [--yes]"; exit 1 ;;
  esac
  shift
done

stop() { printf '\n%s\n\n' "$1"; exit 1; }
json_text() { local s=${1//\\/\\\\}; s=${s//\"/\\\"}; printf '"%s"' "$s"; }

# --- what differs between macOS and Linux ---------------------------------------
# DATA_DIR      OrcaSlicer's settings folder
# orca_running  whether OrcaSlicer is open
# OPENER        the program the plugin opens the browser with (browser_command
#               in the plugin)
# temp_dir      the folder Python's tempfile.gettempdir() gives the plugin

case "$(uname -s)" in
  Darwin)
    DATA_DIR="$HOME/Library/Application Support/OrcaSlicer"
    # The program inside OrcaSlicer.app is named OrcaSlicer.
    orca_running() { pgrep -u "$(id -u)" -x OrcaSlicer >/dev/null; }
    OPENER="open"
    # macOS gives every program the user starts the same TMPDIR.
    temp_dir() { printf '%s' "${TMPDIR:-/tmp}"; }
    ;;
  Linux)
    command -v flatpak >/dev/null || stop "Flatpak is not installed. This installer is for OrcaSlicer from Flathub."
    flatpak info "$APP_ID" >/dev/null 2>&1 || stop "OrcaSlicer ($APP_ID) is not installed with Flatpak. Install it from Flathub first."
    # A Flatpak app's settings live in its own folder under ~/.var/app.
    DATA_DIR="$HOME/.var/app/$APP_ID/config/OrcaSlicer"
    # OrcaSlicer's own program inside the Flatpak. Not "flatpak ps": that also
    # lists, for some seconds after, the Flatpak Python this script runs below.
    orca_running() { pgrep -u "$(id -u)" -f '^/app/bin/orca-slicer' >/dev/null; }
    OPENER="xdg-open"
    # Asked of the Flatpak's own Python, so it is the folder the plugin will see.
    temp_dir() {
      local found
      found=$(flatpak run --command=python3 "$APP_ID" -I -c 'import tempfile; print(tempfile.gettempdir())' 2>/dev/null | tail -1 || true)
      printf '%s' "${found:-/tmp}"
    }
    ;;
  *) stop "This installer is for macOS and Linux. On Windows, use the Windows one." ;;
esac

PLUGIN_FILE="print_farm.py"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SELF="$HERE/$(basename "${BASH_SOURCE[0]}")"
PLUGINS_DIR="$DATA_DIR/orca_plugins"
# OrcaSlicer's own install names the folder after the whole file name
# (PluginLoader.cpp:79-84). Using the same name means a later install from
# OrcaSlicer's Plugins window replaces this one instead of adding a second.
TARGET="$PLUGINS_DIR/$PLUGIN_FILE"
CONF="$DATA_DIR/OrcaSlicer.conf"
BACKUP="$CONF.before-print-farm"

# --- checks -------------------------------------------------------------------

orca_running && stop "Close OrcaSlicer first, then run this again."

if [ "$UNINSTALL" = 1 ]; then
  if [ -e "$TARGET" ]; then rm -rf -- "$TARGET"; echo "Removed the plugin from OrcaSlicer."
  else echo "The plugin is not installed."; fi
  # The plugin's storage folder, named after the file's stem (PluginLoader.cpp:88,
  # PluginManager.cpp:603): its sign-in token, kept printer list and log go with it.
  STORAGE="$PLUGINS_DIR/plugin_data/${PLUGIN_FILE%.py}"
  if [ -e "$STORAGE" ]; then rm -rf -- "$STORAGE"; echo "Removed its saved data, including the stored sign-in."; fi
  # The settings backup dates from the first install. Kept any longer, it would
  # only invite someone to put very old settings back.
  rm -f -- "$BACKUP"
  echo 'The presets it wrote and the "Use printer agents" setting are left as they are.'
  exit 0
fi

# Where the plugin is: after the marker line in this file, when this is the
# downloaded file, else in the folder above, as in the repository. The marker
# is put together here so that this line is not itself a marker.
MARKER="#==== $PLUGIN_FILE"" ===="
MARKER_LINE=$(grep -n -x -m 1 -- "$MARKER" "$SELF" | cut -d: -f1 || true)
if [ -n "$MARKER_LINE" ]; then
  SOURCE=$(mktemp "${TMPDIR:-/tmp}/print-farm-plugin.XXXXXX")
  trap 'rm -f -- "$SOURCE"' EXIT
  tail -n "+$((MARKER_LINE + 1))" "$SELF" > "$SOURCE"
else
  SOURCE="$(dirname "$HERE")/$PLUGIN_FILE"
  [ -f "$SOURCE" ] || stop "Cannot find $PLUGIN_FILE next to this installer's folder."
fi

[ -f "$CONF" ] || stop "Open OrcaSlicer once and finish its setup, adding a Bambu Lab printer. Then close it and run this again."
grep -qE '"vendor"[[:space:]]*:[[:space:]]*"BBL"' "$CONF" ||
  stop "Add a Bambu Lab printer in OrcaSlicer first (any model). Then close OrcaSlicer and run this again."
# OrcaSlicer 2.5.1 always saves this setting, as true or false (AppConfig.cpp).
grep -qE '"use_printer_agents"[[:space:]]*:[[:space:]]*(true|false)' "$CONF" ||
  stop "This needs OrcaSlicer 2.5.1 or later. Open it once, close it, then run this again."

# The plugin's own settings, read from the plugin file, so that the name and
# the approvals written here are exactly its own (requested_permissions there).
PLUGIN_NAME=$(sed -nE 's/^#[[:space:]]*name[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$SOURCE" | head -1)
VERSION=$(sed -nE 's/^#[[:space:]]*version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$SOURCE" | head -1)
STUDIO_MANAGER=$(sed -nE 's/^STUDIO_MANAGER[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$SOURCE" | head -1)
SIGN_IN_PORT=$(sed -nE 's/^SIGN_IN_PORT[[:space:]]*=[[:space:]]*([0-9]+).*/\1/p' "$SOURCE" | head -1)
[ -n "$PLUGIN_NAME" ] || stop "Cannot read the name from the plugin file."
[ -n "$VERSION" ] || stop "Cannot read the version from the plugin file."
[ -n "$STUDIO_MANAGER" ] || stop "Cannot read STUDIO_MANAGER from the plugin file."
[ -n "$SIGN_IN_PORT" ] || stop "Cannot read SIGN_IN_PORT from the plugin file."

[[ "$STUDIO_MANAGER" =~ ^(https?)://([^/:?#]+) ]] || stop "STUDIO_MANAGER is not an http or https address: $STUDIO_MANAGER"
# OrcaSlicer records a network= request as scheme://host (PluginAuditManager.cpp:290-311).
NETWORK_GRANT=$(printf '%s://%s' "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" | tr '[:upper:]' '[:lower:]')
# The plugin opens its three browser addresses with subprocess.Popen, which
# OrcaSlicer checks as the Python list written out as text.
SIGN_IN_GRANT="['$OPENER', 'http://127.0.0.1:$SIGN_IN_PORT/sign-in']"
RESERVE_GRANT="['$OPENER', '${STUDIO_MANAGER%/}/print-farm/reserve/']"
SET_UP_GRANT="['$OPENER', '${STUDIO_MANAGER%/}/print-farm/set-up-orcaslicer/']"
# The folder OrcaSlicer slices into: Python's temp folder, then
# orcaslicer_<uid> (the plugin's sliced_file_folder).
TEMP_DIR=$(temp_dir)
READ_GRANT="${TEMP_DIR%/}/orcaslicer_$(id -u)/orcaslicer_model/*"

# --- consent ------------------------------------------------------------------

echo
echo "Install $PLUGIN_NAME $VERSION into OrcaSlicer"
echo
echo "This adds the plugin and switches it on. It allows the plugin to:"
echo "  - talk to Studio Manager at $NETWORK_GRANT"
echo "  - listen on this computer only (127.0.0.1), for the sign-in and the camera"
echo "  - open three addresses in your web browser: to sign in, to reserve a printer, and to get a newer plugin"
echo "  - read the file OrcaSlicer slices, to send it to the printer"
echo "  - run in the background"
echo "OrcaSlicer would normally ask you this itself. Installed this way, it will not ask."
echo
echo 'It also turns on Preferences > Developer > "Use printer agents instead of print hosts".'
echo "OrcaSlicer's settings file is backed up first."
echo
if [ "$YES" != 1 ]; then
  read -r -p "Continue? (y/n) " answer
  [[ "$answer" =~ ^([yY]|[yY][eE][sS])$ ]] || { echo "Nothing was changed."; exit 1; }
fi

# --- install ------------------------------------------------------------------

# Again, in case OrcaSlicer was opened while the question waited: it would save
# its own settings over this change when it closes.
orca_running && stop "Close OrcaSlicer first, then run this again."

mkdir -p -- "$TARGET"
cp -- "$SOURCE" "$TARGET/$PLUGIN_FILE"
chmod 644 "$TARGET/$PLUGIN_FILE"

cat > "$TARGET/.install_state.json" <<EOF
{
  "installed_from": "local",
  "installed_version": $(json_text "$VERSION"),
  "plugin_name": $(json_text "$PLUGIN_NAME"),
  "enabled": true,
  "permissions": {
    "fs_read": [$(json_text "$READ_GRANT")],
    "fs_readwrite": [],
    "network_http": [$(json_text "$NETWORK_GRANT")],
    "network_socket": ["127.0.0.1"],
    "process": [$(json_text "$SIGN_IN_GRANT"), $(json_text "$RESERVE_GRANT"), $(json_text "$SET_UP_GRANT")],
    "threading": true,
    "events": [],
    "full_access": false
  },
  "capabilities": []
}
EOF

[ -e "$BACKUP" ] || cp -p -- "$CONF" "$BACKUP"
# The new settings file starts as a copy, so that it keeps the old one's
# permissions when it takes its place.
NEW="$CONF.print-farm-new"
cp -p -- "$CONF" "$NEW"
sed -E 's/("use_printer_agents"[[:space:]]*:[[:space:]]*)false/\1true/' "$CONF" > "$NEW"
grep -qE '"use_printer_agents"[[:space:]]*:[[:space:]]*true' "$NEW" || { rm -f -- "$NEW"; stop "Could not turn on \"Use printer agents\". Nothing in the settings file was changed."; }
mv -f -- "$NEW" "$CONF"

echo
echo "Done. Open OrcaSlicer."
echo "Your web browser opens once so you can sign in. The print farm printers appear by themselves."
echo "Settings backup, from the first install: $BACKUP"
echo

# Nothing below this line is read: in the downloaded file the plugin follows.
exit 0
