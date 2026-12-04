# /// script
# requires-python = ">=3.12"
#
# [tool.orcaslicer.plugin]
# name = "Design Hub"
# description = "Shows the print farm's printers and sends prints to them through Studio Manager. You sign in once, in your web browser."
# author = "Print farm project"
# version = "0.10.0"
# ///
"""The print farm plugin for OrcaSlicer 2.5.1, written from its source (tag
v2.5.1, commit eef7710c). It is OrcaSlicer's end of the flow OrcaSlicer ->
Studio Manager -> printer system: OrcaSlicer talks only to Studio Manager
(STUDIO_MANAGER below), which alone talks to the printers. The printers,
status, camera and every print answer come from Studio Manager; nothing is
made up. References are to OrcaSlicer's source, paths under src/slic3r/ unless
they start with libslic3r/.

The file, in reading order:
  constants          addresses, names, files, the tech approval page
  logging            the log file in the plugin's storage folder
  permissions        what the plugin asks OrcaSlicer to allow
  Studio Manager     send() and call_api(), the only code that talks to it
  FarmPrinter        one printer; turns Studio Manager's status into the
                     report OrcaSlicer expects from a Bambu printer
  FarmAgent          the printer agent OrcaSlicer calls, in sections marked
                     "# -- name": lifecycle, finding and connecting printers,
                     status, commands, printing, presets, updating, sign-in,
                     camera
  the actions        Reconnect and Sign out, in OrcaSlicer's Plugins window
  registration       what OrcaSlicer loads

To follow one print: start_local_print -> _upload -> _refuse.
To follow start-up: on_load -> _sync_thread -> _sync -> _preset_step_locked.
To follow an update: _offer_update -> _act_on_clicks -> _update_now.

Three words mark values this file gives OrcaSlicer that Studio Manager did
not send:
  REQUIRED     OrcaSlicer reads the key without checking it is there
  NEUTRAL      a value that only says "nothing" or "not known"
  UNCONFIRMED  what the comment says was read in the source or reasoned out,
               and no run in OrcaSlicer has shown it

Words used throughout:
  window thread  OrcaSlicer's main (user interface) thread, "MainThread" in
                 the log. Nothing the plugin does may make it wait
  announce       tell OrcaSlicer a printer exists, as a Bambu printer does on
                 the network (_announce_all)
  push           hand OrcaSlicer one printer's status report (_push)
  unlocked, activated  the same thing: OrcaSlicer holds an access code for
                 the printer, so it connects without asking for one
  preset step    writing this plugin's printer presets and selecting each
                 new printer's preset for a moment, which unlocks it
"""

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

import orca

# ---------------------------------------------------------------------------
# Where Studio Manager is: the one host this plugin talks to. The address here
# is a Studio Manager on the developer's own computer. Studio Manager replaces
# this one line with its own address in every copy it hands out
# (studio-manager-module/lib/plugin_bundle.rb).
# ---------------------------------------------------------------------------

STUDIO_MANAGER = "http://localhost:9393"

# The sign-in listener on this computer. The port is fixed on purpose: the
# browser is opened at one exact address, and OrcaSlicer lets a plugin run only
# the exact text approved when it loaded (plugin/PluginAuditManager.cpp:1190-1195
# picks the target, :1800-1835 matches it). Another port would be another
# address and bring a permission question at run time, so a busy port means
# stop, not "try the next one". 47613 is below Windows' dynamic port range.
SIGN_IN_PORT = 47613
SIGN_IN_WAIT_SECONDS = 300                  # how long the listener waits for the browser

# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------

# Four names identify this plugin to OrcaSlicer. None is shown to people, and
# they need not match each other, but changing any one orphans what OrcaSlicer
# saved under it, so the installers would have to clean up the old one:
#   AGENT_ID              written into every preset as "printer_agent" and into
#                         OrcaSlicer's settings file beside each saved printer.
#                         Must not be "bbl" or any built-in ID
#   BUNDLE_ID (below)     the preset folder, user/<folder>/_local/<BUNDLE_ID>,
#                         and the start of each preset's full name
#   CAPABILITY_NAME       what FarmAgent.get_name() answers: the capability's
#                         name in the plugin's .install_state.json
#   this file's name      OrcaSlicer names the plugin's folder after the whole
#                         file name and its storage folder after the name
#                         without ".py" (plugin/PluginLoader.cpp:79-88)
AGENT_ID = "print_farm"
CAPABILITY_NAME = "print-farm"
# The name people see: the plugin, its notices and its presets. To change it for
# another shop, change it here and in "# name" in the header above, which
# OrcaSlicer and the installers read and which cannot share this constant.
AGENT_NAME = "Design Hub"
VERSION = "0.10.0"                          # also "# version" in the header above
USER_AGENT = "print-farm/" + VERSION        # the plugin's version and nothing about the computer
# The newest OrcaSlicer release series this plugin has been run in. In a newer
# one the plugin still runs, and says once at each start that it was not tested
# with it (_warn_if_newer), because the plugin interface it leans on is new and
# may change. Only the first two numbers count: a patch release (2.5.2 after
# 2.5.1) says nothing. This is the one place the version lives. Raise it by
# hand after docs/testing-in-orcaslicer.md has passed in the newer OrcaSlicer.
TESTED_ORCA_VERSION = "2.5.1"
# File names in the storage folder. OrcaSlicer blocks any path part named
# secret(s), cert(s), certificate(s), conf or config, and .conf and .ini files
# (plugin/PluginAuditManager.cpp:770, :781 and :815). None of these is one.
LOG_NAME = "plugin_log.txt"
LOG_BYTES_MAX = 5 * 1024 * 1024             # at a start with a bigger log, it becomes LOG_NAME + ".old"
UPDATE_NAME = "plugin_update.tmp"           # a newer plugin file, for the moment before it replaces this one
UPDATE_BYTES_MAX = 2 * 1024 * 1024          # the most accepted as a plugin file; this one is about 150 KB
REPLACE_TRIES, REPLACE_WAIT_SECONDS = 5, 1.0   # Windows may hold the plugin file for a moment (a virus scan)
ACTIVATED_NAME = "activated_printers.json"  # printers reached by preset that are unlocked
TOKEN_NAME = "sign_in_token.txt"            # the stored sign-in; never logged
PRINTERS_NAME = "printer_list.json"         # Studio Manager's last good printer list
FIRST_SELECTION_NAME = "first_selection_done.json"   # see _switch_target
UNLOCK_WAIT_SECONDS = 15.0                  # how long to wait for OrcaSlicer to connect one
SYNC_SECONDS = 600                          # how often the printer list is fetched again
DIRTY_WAIT_SECONDS = 60.0                   # see _wait_until_saved
NO_CAMERA_SECONDS = 60.0                    # how long a 404 from the camera route hides the camera
LIST_BYTES = 16 * 1024 * 1024               # the most read from the printer list or a status answer
UPLOAD_TIMEOUT = 120                        # seconds a socket read or write may take while a print is sent
UPLOAD_BLOCK_BYTES = 256 * 1024             # read from the sliced file at a time; Cancel is looked at between blocks
STOP_TRIES, STOP_WAIT_SECONDS = 12, 5.0     # a minute of trying to stop a print accepted after Cancel
CAMERA_BYTES_MAX = 8 * 1024 * 1024          # the most read as one camera picture
CAMERA_TIMEOUT = 10                         # seconds to wait for one camera picture
REQUEST_BYTES_MAX = 16384                   # the most read of one request to the sign-in listener
WINDOW_WIDTH = 560                          # of the plugin's own window, in OrcaSlicer's units
STATUS_SECONDS = 5.0                        # between GET /status calls, until Studio Manager says how often
STATUS_SECONDS_MAX = 300.0                  # the longest interval accepted from Studio Manager
ANNOUNCE_SECONDS = 30                       # how often the printers are announced again (see _announce_all)
PUSH_SECONDS = 2                            # how often each printer's last status is pushed again (see _push)
PRESET_WAIT_TRIES, PRESET_WAIT_SECONDS = 60, 2.0   # two minutes for OrcaSlicer's main window to exist
POLL_SECONDS = 0.25                         # how often a waiting thread looks again

# ---------------------------------------------------------------------------
# The presets this plugin writes. Its own local preset bundle: OrcaSlicer reads
# <data>/user/<folder>/_local/<BUNDLE_ID>/machine/<name>.json
# (libslic3r/PresetBundle.cpp:1446-1459 at start, :1609-1690 on reload;
# folder names libslic3r/Preset.hpp:33-35) and names each preset
# "_local/<BUNDLE_ID>/<name>", the name being the file name
# (libslic3r/Preset.cpp:2074-2077, :134-138).
# ---------------------------------------------------------------------------

BUNDLE_ID = "print-farm"
FARM_PRESET = AGENT_NAME + " %s"            # one per model, %s the product name, "H2D"
BAMBU_PREFIX = "Bambu Lab "                 # full model names start with this
NOZZLE_VARIANT = "0.4"                      # the built-in preset each farm preset inherits
# Characters a printer name may not carry. OrcaSlicer makes the ID of a printer
# reached through a preset from its address, cutting a leading http:// or
# https://, everything from the first "/", and with a port everything from the
# first ":" (GUI/DeviceManager.cpp:495-517). The address is the display name
# here, and the name is also a preset's file name, so the characters Windows
# forbids in a file name go as well.
UNSAFE_NAME_CHARACTERS = '<>:"/\\|?*'
# Each <resources>/printers/<model code>.json keeps its values under this one
# key, in OrcaSlicer 2.5.1 on Linux and on Windows (seen by running there).
# UNCONFIRMED: what the key stands for (it looks like the firmware version the
# values apply from) and whether a later OrcaSlicer adds other keys; where
# OrcaSlicer reads it was not looked up.
MODEL_FILE_KEY = "00.00.00.00"
# Part of OrcaSlicer's English error text when a preset outside this plugin's
# bundle inherits from one inside it: "Preset outside this bundle depends on
# it: <name>" (libslic3r/PresetBundle.cpp:1734-1766). It is the only way to
# tell that failure from the others (_write_bundle). If the wording changes,
# the plugin treats it as any failed reload and puts the old files back.
BLOCKING_COPY_ERROR = "depends on it"
NAME_CHARACTERS_MAX = 100                   # the most kept of a printer's or a job's name
MODEL_CODE_CHARACTERS_MAX = 16              # longer than any model code; keeps a made-up one out of a file path
# OrcaSlicer's nozzle material codes, the last two characters of a nozzle type
# such as "HS01" (GUI/DeviceCore/DevNozzleSystem.cpp:429-443).
NOZZLE_CODES = {"stainless_steel": "00", "hardened_steel": "01", "tungsten_carbide": "05"}

# The plugin's one window of its own: tech approval and the build plate
# warning, for Studio Manager's "tech_approval_needed" and "plate_check_needed"
# answers (docs/DESIGN.md, "The print rules"), with a separate tick for
# each. OrcaSlicer's own message box has no tick box, so this cannot be one.
# A page may use only the window.orca bridge and the --orca-* theme variables
# OrcaSlicer gives plugin pages, so it follows light and dark mode
# (GUI/Widgets/WebHosting.cpp:17).
CHECK_TITLE = "Tech approval needed"
PLATE_TITLE = "Build plate warning"
PAGE_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<style>
  body { margin: 0; padding: 20px 24px; font-family: var(--orca-font, sans-serif); font-size: 14px;
         background: var(--orca-bg); color: var(--orca-fg); }
  p { margin: 0 0 10px; }
  ul { margin: 0 0 16px; padding-left: 20px; }
  li { margin-bottom: 6px; }
  label { display: flex; gap: 8px; align-items: flex-start; padding: 10px 0;
          border-top: 1px solid var(--orca-border); }
  .buttons { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
  button { min-width: 88px; padding: 6px 14px; border-radius: 4px; font: inherit;
           border: 1px solid var(--orca-border); background: var(--orca-bg); color: var(--orca-fg); }
  #send { background: var(--orca-accent); color: var(--orca-accent-fg); border-color: var(--orca-accent); }
  #send:disabled { opacity: 0.45; }
  .part + .part { margin-top: 18px; padding-top: 12px; border-top: 2px solid var(--orca-border); }
</style></head>
"""
# One part for each thing Studio Manager asks the member to confirm. Send stays
# off until every tick shown is set, and the answer says which were.
TECH_PART = """<div class="part">
  <p><strong>Tech approval</strong></p>
  <p>This print needs tech approval before sending to <strong>%(printer)s</strong>:</p>
  <ul>%(reasons)s</ul>
  <label><input type="checkbox" id="tech"> A tech has approved this print.</label>
</div>
"""
PLATE_PART = """<div class="part">
  <p><strong>Build plate</strong></p>
  <p>%(warning)s</p>
  <label><input type="checkbox" id="plate"> I have checked the build plate on %(printer)s.</label>
</div>
"""
CHECK_PAGE = PAGE_HEAD + """<body>
%(parts)s  <div class="buttons">
    <button type="button" id="cancel">Cancel</button>
    <button type="button" id="send" disabled>Send</button>
  </div>
<script>
  var boxes = Array.prototype.slice.call(document.querySelectorAll("input[type=checkbox]"));
  var send = document.getElementById("send");
  function ticked(id) { var box = document.getElementById(id); return !!(box && box.checked); }
  function ready() { return boxes.every(function (box) { return box.checked; }); }
  boxes.forEach(function (box) { box.addEventListener("change", function () { send.disabled = !ready(); }); });
  send.addEventListener("click", function () { if (ready()) window.orca.submit({ tech: ticked("tech"), plate: ticked("plate") }); });
  document.getElementById("cancel").addEventListener("click", function () { window.orca.close(); });
</script>
</body></html>
"""
RECONNECT_NAME = "Reconnect print farm printers"
SIGN_OUT_NAME = "Sign out of the print farm"
RECONNECT_TEXT = ("The print farm printer list is being fetched again now. Printers that came back locked are set "
                  "up again the next time OrcaSlicer starts.\n\n"
                  "Close OrcaSlicer, open it again, and wait about 30 seconds. "
                  "The printer preset will change a few times on its own while the printers are set up.")
# Menu wording: the printer list on the Prepare tab ends with this item, which
# opens the printer page of the setup wizard (GUI/PresetComboBoxes.cpp:1542 and :1039).
NO_BAMBU_TEXT = ("Add any Bambu Lab printer in OrcaSlicer first: on the Prepare tab, open the printer list, choose "
                 "\"Select/Remove printers (system presets)\", tick any Bambu Lab printer and finish. "
                 "Then restart OrcaSlicer, and the print farm printers appear.")

# ---------------------------------------------------------------------------
# Values from OrcaSlicer's headers
# ---------------------------------------------------------------------------

SUCCESS = 0                # BAMBU_NETWORK_SUCCESS, Utils/bambu_networking.hpp:16
ERR_CANCELED = -18         # BAMBU_NETWORK_ERR_CANCELED, bambu_networking.hpp:34
ERR_SEND_FAILED = -4030    # BAMBU_NETWORK_ERR_PRINT_LP_PUBLISH_MSG_FAILED, bambu_networking.hpp:90
# Print stages, bambu_networking.hpp:147. Only these three are ever reported.
# Stage 6 (Finished) is never reported: for it PrintJob's update_fn hides the
# dialog's Cancel button straight from the print thread (GUI/Jobs/PrintJob.cpp:478-485)
# while Python holds the GIL. On Windows that waits for the window thread, and
# if the window thread is waiting for the GIL, both wait for ever: the likely
# cause of the freeze on 2026-11-17. Stages 0 to 3 only queue text and a
# percentage (:517). Returning 0 is what closes the print dialog and opens the
# Device tab (GUI/Jobs/PrintJob.cpp:716-731, GUI/Plater.cpp:21296-21325).
STAGE_CREATE, STAGE_UPLOAD, STAGE_SENDING = 0, 1, 3
CONNECT_OK, CONNECT_LOST = 0, 2   # ConnectStatusOk and ConnectStatusLost, bambu_networking.hpp:175-178

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


class _Log:
    """One text file, one line per event. Lines written before the storage
    folder is known are kept and written once it is.

    Folder names that would say who uses the computer never reach the file:
    the home folder and OrcaSlicer's data folder are written as placeholders
    (hide). Tracebacks and error texts carry full paths, and on a shared
    computer the account's folder is the member's username."""

    def __init__(self):
        self._lock = threading.Lock()
        self._file = None
        self._waiting = []
        self._hidden = []           # (pattern, placeholder), longest folder first

    def hide(self, folder, placeholder):
        """Write `placeholder` wherever `folder` appears, with either kind of
        slash, single or doubled (repr() doubles a backslash), in any case on
        Windows, where case does not matter in a path."""
        parts = [re.escape(part) for part in re.split(r"[\\/]+", folder) if part]
        if not parts:
            return
        start = "" if re.match(r"[A-Za-z]:", folder) else r"[\\/]+"
        pattern = re.compile(start + r"[\\/]+".join(parts), re.IGNORECASE if os.name == "nt" else 0)
        with self._lock:
            self._hidden.append((pattern, placeholder))
            self._hidden.sort(key=lambda item: -len(item[0].pattern))

    def _clean(self, line):
        for pattern, placeholder in self._hidden:
            line = pattern.sub(lambda match: placeholder, line)
        return line

    def open(self, path):
        """Start writing to `path`, after what it already holds. A file over
        LOG_BYTES_MAX is first kept as one ".old" copy, replacing the last."""
        with self._lock:
            try:
                if os.path.getsize(path) > LOG_BYTES_MAX:
                    os.replace(path, path + ".old")
            except OSError:
                pass                # no log yet, or the old copy is in use: carry on in the same file
            self._file = open(path, "a", encoding="utf-8")
            for line in self._waiting:
                self._file.write(self._clean(line))
            self._waiting = []
            self._file.flush()

    def write(self, text):
        now = time.time()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + ".%03d" % int((now % 1) * 1000)
        line = "%s [%s] %s\n" % (stamp, threading.current_thread().name, text)
        with self._lock:
            if self._file is None:
                self._waiting.append(line)
                return
            try:
                self._file.write(self._clean(line))
                self._file.flush()
            except Exception:
                pass  # a failed log line must never break a call from OrcaSlicer


LOG = _Log()
LOG.hide(os.path.expanduser("~"), "<home>")
log = LOG.write


def traced(default):
    """Wraps each method OrcaSlicer calls. An exception is logged and `default`
    is returned, so OrcaSlicer always gets a value of the right type."""

    def wrap(method):
        name = method.__name__

        def inner(self, *args):
            try:
                result = method(self, *args)
            except Exception:
                log("ERROR in %s:\n%s" % (name, traceback.format_exc()))
                return default
            return result

        return inner

    return wrap


# ---------------------------------------------------------------------------
# Permissions. Asked for once, when the plugin is switched on.
# ---------------------------------------------------------------------------


def sign_in_start():
    """The one address the plugin opens in the browser: its own listener."""
    return "http://127.0.0.1:%d/sign-in" % SIGN_IN_PORT


def sign_in_return():
    """Where Studio Manager sends the browser back, with the one-time code.
    Studio Manager accepts only http, a loopback host and a port, with no
    query (studio-manager-module/lib/sign_in.rb, loopback?)."""
    return "http://127.0.0.1:%d/callback" % SIGN_IN_PORT


def version_numbers(text):
    """The two numbers an OrcaSlicer version starts with, for comparing as
    numbers: "2.10.0-rc" gives (2, 10), and a text that does not start with two
    numbers gives None. The patch number and anything after it are ignored, so
    a patch release or a beta counts as its release series."""
    match = re.match(r"(\d+)\.(\d+)", text) if isinstance(text, str) else None
    return (int(match.group(1)), int(match.group(2))) if match else None


def is_newer(offered, current):
    """Whether the plugin version `offered` is newer than `current`, comparing
    each dotted number as a number, so "0.10.0" is newer than "0.9.9". Anything
    that is not dotted numbers is not newer."""
    def numbers(text):
        return tuple(int(part) for part in text.split(".")) if isinstance(text, str) and re.fullmatch(r"\d+(\.\d+)*", text) else None
    offered, current = numbers(offered), numbers(current)
    return offered is not None and current is not None and offered > current


def address_is_safe(address):
    """Whether the sign-in token may be sent to this address: https, or http
    to this computer itself, for development. Plain http to any other computer
    would send the token where anyone on the network can read it."""
    parts = urllib.parse.urlsplit(address)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1"))


def studio_manager(path):
    return STUDIO_MANAGER.rstrip("/") + path


def reserve_page():
    """The second address the plugin opens, from a refusal Studio Manager marks
    "reserve": it sends the browser on to its reservation page."""
    return studio_manager("/print-farm/reserve/")


def set_up_page():
    """The third address the plugin opens, from the notice that an update
    could not be installed in place: Studio Manager's page with the installer
    to download."""
    return studio_manager("/print-farm/set-up-orcaslicer/")


def browser_command(address):
    """What is run to open the browser on macOS and Linux."""
    return ["open" if sys.platform == "darwin" else "xdg-open", address]


def browser_permission_target(address):
    """The exact text OrcaSlicer compares when this plugin opens the browser.
    A "process" permission is matched word for word against the audit event's
    target (plugin/PluginAuditManager.cpp:1190-1195 picks it, :1800-1835
    matches it): os.startfile's first argument on Windows (UNCONFIRMED with
    this address), and subprocess.Popen's list as text elsewhere (confirmed on
    Linux on the first run; macOS UNCONFIRMED)."""
    if sys.platform == "win32":
        return address                                  # os.startfile(address)
    return str(browser_command(address))                # subprocess.Popen([...])


def sliced_file_folder():
    """Where OrcaSlicer writes the sliced file before a print:
    <temp>/orcaslicer_model/... on Windows and <temp>/orcaslicer_<uid>/orcaslicer_model/...
    elsewhere (src/OrcaSlicer.cpp:1350, libslic3r/utils.cpp:1559, libslic3r/Model.cpp:1105).
    Confirmed on Linux and Windows on the first runs."""
    base = tempfile.gettempdir().replace("\\", "/")
    if sys.platform != "win32":
        base += "/orcaslicer_%d" % os.getuid()
    return base + "/orcaslicer_model"


def requested_permissions():
    """Asked for once, when the plugin is switched on
    (plugin/PythonPluginBridge.cpp:564-622). Nothing is asked at run time as
    long as everything the plugin does is listed here.
    install/install-windows.ps1 and install/install-unix.sh approve these same
    texts in advance: they read STUDIO_MANAGER, SIGN_IN_PORT and the "# name"
    and "# version" header lines from this file and rebuild network, process
    and fs_read the same way. If what the plugin asks for changes and the
    installers do not, OrcaSlicer asks the member once when the plugin loads
    (the tests in tests/ fail first)."""
    return {
        "threading": True,                                # the plugin's own threads
        # Studio Manager. Only network= is reduced to scheme://host, so one
        # grant covers every path and port (plugin/PythonPluginBridge.cpp:590-600).
        # The sockets a granted urlopen opens are covered by it
        # (plugin/PluginAuditManager.cpp:151 and :1866-1868).
        "network": [STUDIO_MANAGER],
        # The sign-in listener and the camera listener, this computer only.
        # A socket target is matched by host, so this covers any port.
        "network_socket": ["127.0.0.1"],
        "process": [browser_permission_target(sign_in_start()), browser_permission_target(reserve_page()),
                    browser_permission_target(set_up_page())],
        "fs_read": [sliced_file_folder() + "/*"],         # reading the sliced file
    }


# ---------------------------------------------------------------------------
# Talking to Studio Manager. No cookies, no proxy, never a redirect followed.
# ---------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None          # a redirect from the plugin API is an error, not a place to go


# No cookie handler is added, so none is kept. ProxyHandler({}) stops urllib
# reading the system proxy, so the plugin always connects to Studio Manager
# directly and never through a proxy. Whether a real server must be reachable
# through a campus proxy is not decided.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


class _Cancelled(Exception):
    """Raised inside an upload when the user has pressed Cancel."""


def send(method, path, token, data=None, headers=None, limit=65536, timeout=15):
    """One request to the plugin API. Answers (status, body bytes), or
    (None, error text) when no answer came. `data` may be bytes or an
    iterable of bytes, sent as it is iterated; _Cancelled raised by the
    iterable ends the request and is raised again. Never logs the token."""
    if not address_is_safe(STUDIO_MANAGER):
        return None, "not sent: Studio Manager's address is plain http to another computer"
    headers = dict(headers or {}, **{"User-Agent": USER_AGENT})
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(studio_manager("/api/print-farm/v1" + path), data=data, headers=headers, method=method)
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read(limit)
    except urllib.error.HTTPError as error:
        return error.code, error.read(limit)
    except _Cancelled:
        raise
    except Exception as error:
        return None, "%s: %s" % (type(error).__name__, error)


def call_api(method, path, token=None, payload=None, limit=65536):
    """A JSON request. Answers (status or None, JSON object or None, text)."""
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    status, raw = send(method, path, token, data, headers, limit)
    if status is None:
        return None, None, raw
    text = raw.decode("utf-8", "replace")
    try:
        body = json.loads(text)
    except ValueError:
        body = None
    return status, body if isinstance(body, dict) else None, text


def printer_path(printer, route):
    return "/printers/%s/%s" % (urllib.parse.quote(printer.public_id, safe=""), route)


def pkce_pair():
    """A PKCE verifier and its S256 challenge (RFC 7636). Studio Manager wants
    43 to 128 characters of [A-Za-z0-9._~-] for both (studio-manager-module/lib/sign_in.rb)."""
    verifier = secrets.token_urlsafe(48)                      # 64 characters
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


# The pages the listener answers. Nothing on them says who signed in: the
# plugin is never told.
SIGNED_IN_PAGE = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>OrcaSlicer</title></head>"
                  "<body><p>OrcaSlicer is signed in. You can close this tab.</p></body></html>")
NOT_SIGNED_IN_PAGE = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>OrcaSlicer</title></head>"
                      "<body><p>OrcaSlicer is not signed in. Return to OrcaSlicer.</p></body></html>")


def http_answer(connection, status, extra_headers=(), body=""):
    reason = {200: "OK", 302: "Found", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed"}.get(status, "OK")
    data = body.encode("utf-8")
    lines = ["HTTP/1.1 %d %s" % (status, reason), "Cache-Control: no-store", "Referrer-Policy: no-referrer",
             "Connection: close", "Content-Length: %d" % len(data)]
    if body:
        lines.append("Content-Type: text/html; charset=utf-8")
    lines.extend(extra_headers)
    connection.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + data)


# ---------------------------------------------------------------------------
# Names, files and OrcaSlicer's own model list
# ---------------------------------------------------------------------------


def safe_name(text):
    """A printer's display name, made safe as an address and a file name: each
    character in UNSAFE_NAME_CHARACTERS becomes "-", control characters go,
    runs of spaces become one, and trailing dots and spaces go. Empty if
    nothing is left. So the result never holds "/", ":" or "http://"."""
    if not isinstance(text, str):
        return ""
    cleaned = "".join("-" if c in UNSAFE_NAME_CHARACTERS else c for c in text if ord(c) >= 32 and ord(c) != 127)
    return " ".join(cleaned.split()).rstrip(". ")[:NAME_CHARACTERS_MAX]


def read_json(path):
    with open(path, "r", encoding="utf-8") as stream:
        return json.load(stream)


def find_resources_dir():
    """OrcaSlicer's resources folder, which a plugin may read
    (plugin/PluginAuditManager.cpp:2229-2234) but is not told. It sits beside
    the built-in Python's folder, sys.prefix, in every layout OrcaSlicer 2.5.1
    uses (src/OrcaSlicer.cpp:8176, plugin/PythonInterpreter.cpp:356): Windows
    <install>/resources, macOS Contents/Resources, Linux <root>/resources,
    Flatpak /app/share/OrcaSlicer (seen in a tester's install). "" if none."""
    for base in (os.path.dirname(sys.prefix), os.path.dirname(os.path.dirname(sys.prefix))):
        for folder in ("resources", "Resources", os.path.join("share", "OrcaSlicer")):
            path = os.path.normpath(os.path.join(base, folder))
            if os.path.isfile(os.path.join(path, "printers", "bambu_filament_ids.json")):
                return path
    return ""


def read_bambu_models(resources):
    """OrcaSlicer's own list of Bambu models: full name -> model ID, such as
    "Bambu Lab H2D" -> "O1D". Read from <resources>/printers/<code>.json, one
    file per model, whose "display_name" and "model_id" are the name and the code
    a Bambu printer reports (GUI/DeviceCore/DevConfigUtil.h:180-200). The
    profile index BBL.json is not used: an installed OrcaSlicer 2.5.1 keeps it
    packed in BBL.opc, a binary format of its own (libslic3r/PresetCacheFormat.hpp:158)."""
    table = {}
    folder = os.path.join(resources, "printers") if resources else ""
    for file_name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not file_name.endswith(".json"):
            continue
        try:
            data = read_json(os.path.join(folder, file_name))[MODEL_FILE_KEY]
        except Exception:
            continue                                   # bambu_filament_ids.json and the like
        name, code = data.get("display_name"), data.get("model_id")
        if isinstance(name, str) and isinstance(code, str) and code and name not in table:
            table[name] = code
    return table


def printer_info(resources, code):
    """OrcaSlicer's description of a model code, <resources>/printers/<code>.json
    (GUI/DeviceCore/DevConfigUtil.h:180-200), or {}."""
    if not resources or not code.replace("-", "").isalnum() or len(code) > MODEL_CODE_CHARACTERS_MAX:
        return {}
    try:
        return read_json(os.path.join(resources, "printers", code + ".json"))[MODEL_FILE_KEY]
    except Exception:
        return {}


def match_model(value, table, resources):
    """Studio Manager's model string to (model ID, full name), or None. It may
    be Bambu's model code ("O1D"), the product name ("H2D") or the full name
    ("Bambu Lab H2D"), in any case. A code OrcaSlicer's model files do not use
    (two codes can share one model, as O1C and O1C2 for the H2C) is looked up
    by its display name in printer_info."""
    if not isinstance(value, str) or not value.strip():
        return None
    wanted = value.strip().lower()
    for full, code in table.items():
        if code.lower() == wanted:
            return code, full
    for full, code in table.items():
        if full.lower() in (wanted, (BAMBU_PREFIX + value.strip()).lower()):
            return code, full
    shown = str(printer_info(resources, value.strip()).get("display_name", "")).lower()
    for full in table:
        if shown and full.lower() == shown:
            return value.strip(), full
    return None


# ---------------------------------------------------------------------------
# One printer, and the Bambu report OrcaSlicer reads, built from Studio
# Manager's status
# ---------------------------------------------------------------------------


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _packed(entry):
    """A temperature as OrcaSlicer's newer format packs it: target in the high
    16 bits, current in the low 16. REQUIRED where it is used, so a value
    Studio Manager did not send is 0 there."""
    target = entry.get("target") if _is_number(entry.get("target")) else 0
    temp = entry.get("temp") if _is_number(entry.get("temp")) else 0
    return (int(target) << 16) | int(temp)


def _hms(errors):
    """Studio Manager's error codes, "0300-0100-0001-0004", as Bambu's HMS
    items: the first two groups are "attr", the last two "code"
    (GUI/DeviceCore/DevHMS.cpp:49-74). A code in another shape is left out."""
    items = []
    for text in errors:
        parts = str(text).split("-")
        try:
            if len(parts) == 4 and all(len(p) == 4 for p in parts):
                items.append({"attr": int(parts[0] + parts[1], 16), "code": int(parts[2] + parts[3], 16)})
        except ValueError:
            pass
    return items


class FarmPrinter:
    """One printer Studio Manager listed: its name (also OrcaSlicer's ID and
    address for it, see below), public ID and model from GET /printers, and
    its last entry from GET /status (`report`), which status() turns into the
    Bambu report OrcaSlicer reads. A field Studio Manager does not send is left
    out, and OrcaSlicer keeps its own default (each parser checks for the
    key). The few fixed values left are ones a parser reads without a check,
    or that only say "nothing"; each is marked REQUIRED or NEUTRAL.

    OrcaSlicer makes the ID of a printer it creates from a preset from the
    address (GUI/GUI_App.cpp:4497, GUI/DeviceManager.cpp:495), so ID, name and
    address are one text. The address equals the name so that the print window
    shows no address after it (GUI/SelectMachine.cpp:188).

    `model` is a dict built in FarmAgent._model_info: "id" (the model
    code, "O1D"), "full" ("Bambu Lab H2D"), "product" ("H2D"), "parent" (the
    built-in preset), "preset" (this plugin's preset for the model),
    "extruders" and "new_format"."""

    def __init__(self, name, public_id, model):
        self.name = name
        self.public_id = public_id          # Studio Manager's ID, used in the print, control and camera routes
        self.model = model
        self.report = {}                    # this printer's entry in the last GET /status
        self.no_camera_until = 0.0          # a 404 from the camera route hides the camera until then
        self.unreadable = False             # its last status could not be turned into a report (_push)

    def online(self):
        return self.report.get("online") is True

    @staticmethod
    def _tray(slot, tray_id, tray_ids):
        """One AMS slot or external spool, in the fields OrcaSlicer reads, each
        with a check (GUI/DeviceCore/DevFilaSystem.cpp:656-790,
        GUI/DeviceManager.cpp:5184-5215). filament_id is Bambu's code;
        OrcaSlicer 2.5.1 matches trays by its own codes only
        (libslic3r/PresetBundle.cpp:4640), so it is translated with the list
        from OrcaSlicer's resources folder."""
        if not isinstance(slot, dict) or not slot.get("type"):
            return {"id": tray_id}                  # an empty slot carries only its number
        code = str(slot.get("filament_id") or "")
        tray = {"id": tray_id, "tray_info_idx": tray_ids.get(code, code), "tray_type": str(slot["type"])}
        if slot.get("color"):
            tray["tray_color"] = str(slot["color"])
            tray["cols"] = [str(slot["color"])]
        if isinstance(slot.get("remain"), int):
            tray["remain"] = slot["remain"]
        return tray

    def _active(self, extruder):
        """Studio Manager's "active" entry for an extruder: the tray feeding
        it, {"ams", "slot"}, ams 255 being the external spool. None if not said."""
        return next((a for a in self.report.get("active") or []
                     if isinstance(a, dict) and a.get("extruder") == extruder
                     and _is_number(a.get("ams")) and _is_number(a.get("slot"))), None)

    def _ams(self, tray_ids):
        """The "ams" part. Bits go by AMS id (GUI/DeviceCore/DevFilaSystem.cpp:556-569,
        :800-814): an AMS is bit id of ams_exist_bits and its slot s bit id * 4 + s
        of tray_exist_bits; an AMS HT, id 128 and up with one slot, is bit
        4 + (id - 128) and bit 16 + (id - 128). An AMS's "info" is a hex string:
        bits 0-3 the unit type (1 = AMS, 4 = AMS HT) and bits 8-11 the extruder
        it feeds (:476). The older format has no "info", and OrcaSlicer then puts
        every AMS on the right extruder (:502). The read-done bits are the exist
        bits; "reading" is NEUTRAL, none. Studio Manager's humidity is a
        percentage: "humidity_raw" (:597-605). In the older format the feeding
        tray is "tray_now": id * 4 + slot, or 254 for the external spool."""
        units, ams_bits, tray_bits = [], 0, 0
        for unit in self.report["ams"]:
            if not isinstance(unit, dict) or not _is_number(unit.get("id")):
                continue
            ams_id = int(unit["id"])
            is_ams_ht = ams_id >= 128
            ams_bits |= 1 << ((4 + ams_id - 128) if is_ams_ht else ams_id)
            slots = (list(unit.get("trays") or []) + [None] * 4)[:1 if is_ams_ht else 4]
            trays = []
            for slot, entry in enumerate(slots):
                tray = self._tray(entry, str(slot), tray_ids)
                if "tray_type" in tray:
                    tray_bits |= 1 << ((16 + ams_id - 128) if is_ams_ht else ams_id * 4 + slot)
                trays.append(tray)
            item = {"id": str(ams_id), "tray": trays}
            if _is_number(unit.get("humidity")):
                item["humidity_raw"] = str(int(unit["humidity"]))
            if self.model["new_format"]:
                extruder = unit.get("extruder") if _is_number(unit.get("extruder")) else 0
                item["info"] = "%x" % ((int(extruder) << 8) | (4 if is_ams_ht else 1))
            units.append(item)
        ams = {"ams": units, "ams_exist_bits": "%x" % ams_bits, "tray_exist_bits": "%x" % tray_bits,
               "tray_read_done_bits": "%x" % tray_bits, "tray_reading_bits": "0"}
        active = self._active(0)
        if active is not None and not self.model["new_format"]:
            ams["tray_now"] = "254" if active["ams"] == 255 else str(int(active["ams"]) * 4 + int(active["slot"]))
        return ams

    @staticmethod
    def _nozzle_type(nozzle):
        """OrcaSlicer's spelling of Studio Manager's nozzle type and flow:
        a code such as "HS01" when both are known (flow in the second
        character, material in the last two, DevNozzleSystem.cpp:445-461), the
        material name alone when only it is known (libslic3r/PrintConfig.hpp:548-555),
        else "": REQUIRED, and read as unknown."""
        kind, flow = nozzle.get("type"), nozzle.get("flow")
        if kind in NOZZLE_CODES and flow in ("standard", "high"):
            return "H" + ("S" if flow == "standard" else "H") + NOZZLE_CODES[kind]
        return kind if kind in NOZZLE_CODES else ""

    def _device(self, nozzles):
        """The "device" block of the newer format, which is the only place
        OrcaSlicer learns how many extruders a printer has
        (GUI/DeviceCore/DevExtruderSystem.cpp:293-345) and which nozzles are
        fitted (GUI/DeviceCore/DevNozzleSystem.cpp:529-600). Those parsers read
        these keys without a check, so each extruder carries them all:
        REQUIRED and NEUTRAL spre/star 0xFFFF (no slot), stat 0, filam_bak []
        and hnow (its own nozzle); snow is Studio Manager's feeding tray, ams
        id << 8 | slot, the external spool being 255 on the right extruder and
        254 on the left (DeviceCore/DevDefs.h:89-90), else 0xFFFF. A nozzle's
        "diameter" is Studio Manager's, or 0.0, which OrcaSlicer reads as
        unknown. The extruder count is OrcaSlicer's own preset's for the model.
        UNCONFIRMED: shaped from the parsers, not copied from a real H2 report."""
        count = self.model["extruders"]
        extruders, fitted = [], []
        for number in range(count):
            nozzle = nozzles[number] if number < len(nozzles) else None
            active, snow = self._active(number), 0xFFFF
            if active is not None:
                ams_id = int(active["ams"]) if active["ams"] != 255 else (255 if number == 0 else 254)
                snow = (ams_id << 8) | int(active["slot"])
            extruders.append({"id": number, "info": (1 << 3) if nozzle else 0,   # bit 3: a nozzle is fitted
                              "temp": _packed(nozzle) if nozzle else 0, "spre": 0xFFFF, "snow": snow, "star": 0xFFFF,
                              "stat": 0, "hnow": number, "filam_bak": []})
            if nozzle:
                try:
                    diameter = float(nozzle.get("diameter"))
                except (TypeError, ValueError):
                    diameter = 0.0
                fitted.append({"id": number, "type": self._nozzle_type(nozzle), "diameter": diameter})
        device = {
            # count in bits 0-3; current, target and loading extruder 0
            "extruder": {"state": count, "info": extruders},
            "nozzle": {"exist": sum(1 << n["id"] for n in fitted), "state": 0, "info": fitted},
        }
        bed = self.report.get("bed")
        if isinstance(bed, dict) and _is_number(bed.get("temp")) and _is_number(bed.get("target")):
            device["bed_temp"] = _packed(bed)
        return device

    def status(self, sequence, tray_ids):
        """The "print" part of a Bambu status report, from this printer's
        entry in GET /status. Every key and its type was checked against
        GUI/DeviceManager.cpp parse_json (from line 3452) and the parsers under
        GUI/DeviceCore/; a wrong type there aborts the parse. A key is sent
        only when Studio Manager gave its value."""
        given = self.report                 # what Studio Manager gave for this printer
        report = {
            "command": "push_status",
            "msg": 0,                               # 0 = a full report, not a difference
            # The model ID. A printer created from a preset gets the preset's
            # model *name* as its model, which OrcaSlicer does not recognise
            # (GUI/GUI_App.cpp:4513, GUI/DeviceCore/DevConfigUtil.h:217); a
            # status report corrects it (GUI/DeviceManager.cpp:3604).
            "printer_type": self.model["id"],
            "sequence_id": str(sequence),
        }
        if isinstance(given.get("errors"), list):
            report["hms"] = _hms(given["errors"])
        if isinstance(given.get("ams"), list):
            report["ams"] = self._ams(tray_ids)
        state = given.get("state")
        if state in ("IDLE", "PREPARE", "RUNNING", "PAUSE", "FINISH", "FAILED"):
            report["gcode_state"] = state
            report["print_type"] = "idle" if state == "IDLE" else "local"
            report["mc_print_stage"] = "2" if state in ("RUNNING", "PAUSE") else "1"   # 1 idle, 2 printing
        if given.get("mine") and isinstance(given.get("job_name"), str):
            report["subtask_name"] = given["job_name"]
        for key, field in (("mc_percent", "progress"), ("mc_remaining_time", "remaining_minutes"),
                           ("layer_num", "layer"), ("total_layer_num", "total_layers"), ("spd_lvl", "speed_level")):
            if _is_number(given.get(field)):
                report[key] = int(given[field])
        nozzles = [n for n in given.get("nozzles") or [] if isinstance(n, dict)]
        bed = given.get("bed") if isinstance(given.get("bed"), dict) else {}
        for key, source, field in (("nozzle_temper", nozzles[0] if nozzles else {}, "temp"),
                                   ("nozzle_target_temper", nozzles[0] if nozzles else {}, "target"),
                                   ("bed_temper", bed, "temp"), ("bed_target_temper", bed, "target")):
            if _is_number(source.get(field)):
                report[key] = float(source[field])
        if _is_number(given.get("chamber_temp")):
            report["chamber_temper"] = float(given["chamber_temp"])
        if given.get("light") in ("on", "off"):
            report["lights_report"] = [{"node": "chamber_light", "mode": given["light"]}]
        fans = given.get("fans") if isinstance(given.get("fans"), dict) else {}
        for key, name in (("cooling_fan_speed", "part"), ("big_fan1_speed", "aux"), ("big_fan2_speed", "chamber")):
            if _is_number(fans.get(name)):
                # Bambu's 0-15 steps, read at GUI/DeviceCore/DevFan.cpp:112-129. Studio Manager gives 0-100.
                report[key] = str(int(round(fans[name] * 15 / 100)))
        storage = given.get("storage")
        if self.model["new_format"]:
            # REQUIRED: all four hex flag strings, or OrcaSlicer ignores the
            # newer format (GUI/DeviceManager.cpp:5345-5347). NEUTRAL: every
            # option bit 0, except the speed level in cfg bits 8-10
            # (DevPrintOptions.cpp:47-51), which overrides spd_lvl, and the
            # storage state in aux bits 12-13, 1 = present and normal (:5543).
            # External spools go in "vir_slot", 255 for the right extruder and
            # 254 for the left (GUI/DeviceManager.cpp:4150-4174).
            level = int(given["speed_level"]) if _is_number(given.get("speed_level")) else 0
            report.update({"cfg": "%x" % (level << 8), "fun": "0", "aux": "%x" % ((1 << 12) if storage is True else 0),
                           "stat": "0", "device": self._device(nozzles),
                           "vir_slot": [self._tray(e, "254" if e.get("extruder") == 1 else "255", tray_ids)
                                        for e in given.get("external") or [] if isinstance(e, dict)]})
        else:
            if isinstance(storage, bool):
                # Storage present: the print dialog will not send without it.
                # home_flag bits 8-9 carry it too (GUI/DeviceManager.cpp:1204);
                # its other bits, homing and options, are NEUTRAL 0.
                report["sdcard"] = storage
                report["home_flag"] = (1 << 8) if storage else 0
            # Read only as a pair (GUI/DeviceManager.cpp:3828).
            if nozzles and nozzles[0].get("type") in NOZZLE_CODES and nozzles[0].get("diameter"):
                report["nozzle_type"] = nozzles[0]["type"]
                report["nozzle_diameter"] = str(nozzles[0]["diameter"])
            right = next((e for e in given.get("external") or [] if isinstance(e, dict) and e.get("extruder", 0) == 0), None)
            if right is not None:
                report["vt_tray"] = self._tray(right, "254", tray_ids)    # read as the main spool (:4176-4178)
        return report


# ---------------------------------------------------------------------------
# The printer agent
# ---------------------------------------------------------------------------


class FarmAgent(orca.printer_agent.PrinterAgentBase):
    """OrcaSlicer calls these methods (Utils/IPrinterAgent.hpp). The ones it
    requires a Python plugin to define are listed in
    plugin/pluginTypes/printerAgent/PrinterAgentPluginCapabilityTrampoline.hpp.
    OrcaSlicer calls them from its own threads: mostly the window thread
    ("MainThread" in the log), and a worker thread for a print. Every method
    the window thread calls answers from memory and never waits. The plugin's
    own threads do the slow work:
      farm-timer    status pushes from the last answer, announcements
                    (see _timer_thread)
      farm-sync     signing in, fetching the printer list, writing the presets
                    and unlocking printers (see _sync_thread)
      farm-status   GET /status at the interval Studio Manager sets
      farm-upload   sending a print, while the print thread waits
      farm-control  pause, resume and stop, sent to Studio Manager
      farm-project  putting the farm preset back after a project opens
      farm-browser  opening the browser
      farm-refusal  showing Studio Manager's refusal while the print thread waits
      farm-camera   pictures from Studio Manager, while OrcaSlicer shows the camera
      farm-update   fetching a newer plugin file and putting it in place
    """

    def __init__(self):
        orca.printer_agent.PrinterAgentBase.__init__(self)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        # From Studio Manager's printer list (see _apply_list). Each is replaced
        # whole, under the lock, never changed in place.
        self._printers = []             # FarmPrinter, one per listed printer whose model matched
        self._farm_models = {}          # full model name -> model dict (see FarmPrinter)
        self._bambu_models = None       # OrcaSlicer's model list, read once (read_bambu_models)
        self._resources = ""            # OrcaSlicer's resources folder (find_resources_dir)
        self._status_wanted = threading.Event()     # fetch GET /status now, not at the next interval
        self._sync_wanted = threading.Event()       # Reconnect, or a 403, asks for a sync
        self._version_wanted = {}       # printer name -> sequence_id of a get_version not yet answered
        self._bundle_pinned = False     # see _write_bundle
        self._callbacks = {}            # name -> function OrcaSlicer gave, or None
        self._selected = ""             # what set_user_selected_machine was given
        self._connected = ""            # the printer OrcaSlicer last connected
        self._discovery_on = False
        self._preset_lock = threading.Lock()        # one preset step or reselection at a time
        self._unlock_blocked = False    # set by Reconnect: no unlocking until a restart
        self._shown_this_run = set()    # messages shown once per run
        self._token = ""                # in memory; never logged
        self._farm_live = False         # the printer preset being edited selects this agent
        self._activated = set()         # names of preset-route printers OrcaSlicer has connected
        self._sequence = 0
        self._tray_ids = {}             # Bambu filament code -> OrcaSlicer's own code
        self._storage = ""
        self._data_dir = ""
        self._camera_socket = None
        self._camera_port = 0
        self._camera_requests = 0
        self._orca_version = None       # the running OrcaSlicer's version, once read (get_agent_info)
        self._version_checked = False   # see _warn_if_newer
        self._update = (None, None)     # the plugin version and SHA-256 Studio Manager last offered
        self._update_offered = False    # the update notice was shown this run
        self._updating = False          # an update is being fetched or written
        self._update_clicked = threading.Event()    # "Update now" was clicked
        self._download_clicked = threading.Event()  # "Get it from Studio Manager" was clicked
        self._status_problem = None     # the last GET /status failure logged (_status_thread)

    # -- identity and lifecycle --------------------------------------------

    def get_name(self):
        return CAPABILITY_NAME

    @traced(None)
    def get_agent_info(self):
        if self._orca_version is None:
            self._orca_version = self._read_orca_version()
        return orca.printer_agent.AgentInfo(
            id=AGENT_ID, name=AGENT_NAME, version=VERSION,
            description="The printers Studio Manager lists.")

    @staticmethod
    def _read_orca_version():
        """The running OrcaSlicer's version: orca.host.app_info()["version"],
        which is the build's version text, "2.5.1" in the 2.5.1 release
        (plugin/host/PluginHostApp.cpp:115; version.inc:10). OrcaSlicer's own
        build reads only the three numbers it starts with (version.inc:11-15).
        UNCONFIRMED: what follows them in a beta, release candidate or nightly
        build; version_numbers() ignores it. app_info() raises anywhere but on
        the window thread (PluginHostApp.cpp:113 and :73-77), and on_load is
        not on it, so this is called from get_agent_info, the first call
        OrcaSlicer 2.5.1 makes on the window thread. None if it
        cannot be read, so the next call tries again. Nothing about it is sent
        anywhere."""
        try:
            return str(orca.host.app_info()["version"])
        except Exception:
            return None

    def _warn_if_newer(self):
        """On the sync thread, at start and before each later fetch until the
        version has been read: one notice a start when this OrcaSlicer is of a
        newer release series than TESTED_ORCA_VERSION. The same series, an
        older one or a version that cannot be understood says nothing. The
        plugin carries on either way."""
        if self._version_checked or self._orca_version is None:
            return
        self._version_checked = True
        running, tested = version_numbers(self._orca_version), version_numbers(TESTED_ORCA_VERSION)
        log("OrcaSlicer version %r; tested with %s" % (self._orca_version, TESTED_ORCA_VERSION))
        if running is not None and running > tested:
            self._notify("%s: this OrcaSlicer (%s) is newer than the version this plugin was tested with (%s). "
                         "If the printers do not appear or printing fails, tell the shop's staff."
                         % (AGENT_NAME, self._orca_version, TESTED_ORCA_VERSION))

    def _path(self, name):
        return os.path.join(self._storage, name)

    def _path_for_log(self, path):
        """A path for the log, relative to OrcaSlicer's data folder, so the log
        carries no user name (C:\\Users\\<name>\\...)."""
        try:
            return os.path.relpath(path, self._data_dir)
        except ValueError:
            return os.path.basename(path)

    @traced(None)
    def on_load(self):
        try:
            self._storage = orca.host.plugin.storage()     # plugin/host/PluginHost.cpp:19
            # Storage is <data folder>/orca_plugins/plugin_data/<plugin key>
            # (plugin/PluginManager.cpp:592-604), so the data folder is three levels up.
            self._data_dir = os.path.dirname(os.path.dirname(os.path.dirname(self._storage)))
            LOG.hide(self._data_dir, "<OrcaSlicer folder>")
            LOG.open(self._path(LOG_NAME))
        except Exception:
            log("ERROR: no storage folder, so the plugin does nothing:\n" + traceback.format_exc())
            return
        self._resources = find_resources_dir()
        log("plugin %s loaded. Python %s on %s. Storage %s, resources %s" % (
            VERSION, sys.version.split()[0], sys.platform, self._path_for_log(self._storage), "found" if self._resources else "NOT found"))
        log("Studio Manager: %s. Sign-in listener: 127.0.0.1 port %d" % (STUDIO_MANAGER, SIGN_IN_PORT))
        _AGENTS.append(self)            # so the Reconnect action reaches this agent
        self._load_activated()
        self._start_camera()
        for target, name in ((self._timer_thread, "farm-timer"), (self._sync_thread, "farm-sync"),
                             (self._status_thread, "farm-status")):
            threading.Thread(target=target, name=name, daemon=True).start()

    @traced(None)
    def on_unload(self):
        self._stop.set()
        self._sync_wanted.set()             # wake the sync and status threads so they can stop
        self._status_wanted.set()
        camera, self._camera_socket = self._camera_socket, None
        if camera is not None:
            camera.close()

    # -- which preset-route printers are unlocked -----------------------------

    def _load_activated(self):
        try:
            found = set(read_json(self._path(ACTIVATED_NAME)))
        except FileNotFoundError:
            found = set()
        except Exception as error:
            log("unlocked printers: %s could not be read, so all are treated as locked: %s" % (ACTIVATED_NAME, type(error).__name__))
            found = set()
        with self._lock:
            self._activated = found
        log("unlocked printers, from earlier runs: %s" % (", ".join(sorted(found)) or "none"))

    def _is_activated(self, printer):
        with self._lock:
            return printer.name in self._activated

    def forget_unlocked(self):
        """For the Reconnect action: forget which printers are unlocked, so the
        next start unlocks every printer again, and fetch the printer list now.
        Printers OrcaSlicer holds locked are not fixed this session: they stay
        in its memory until it closes, and the unlock step leaves an existing
        printer as it is (GUI/GUI_App.cpp:4507). They are not saved
        (GUI/DeviceCore/DevManager.cpp:135), so a restart drops them."""
        with self._lock:
            self._activated = set()
            # Unlocking now would select each printer's preset and wait in vain.
            self._unlock_blocked = True
        try:
            os.remove(self._path(ACTIVATED_NAME))
        except FileNotFoundError:
            pass
        log("reconnect: unlocked printers forgotten; every printer is unlocked again at the next start")
        self._sync_wanted.set()

    def _mark_activated(self, printer):
        """OrcaSlicer connects only to a printer that has a code, and for these
        printers that code came from the preset step, which also saved the
        printer in OrcaSlicer's settings (GUI/DeviceCore/DevManager.cpp:144).
        So a first connect means the printer is unlocked for good."""
        with self._lock:
            if printer.name in self._activated:
                return
            self._activated.add(printer.name)
            names = sorted(self._activated)
        log("unlocked printers: %s is now unlocked" % printer.name)
        try:
            with open(self._path(ACTIVATED_NAME), "w", encoding="utf-8") as stream:
                json.dump(names, stream)
        except Exception as error:
            log("unlocked printers: %s could not be written: %s" % (ACTIVATED_NAME, type(error).__name__))

    # -- callbacks OrcaSlicer hands over. None means "stop calling" ----------

    def _keep(self, name, fn):
        with self._lock:
            self._callbacks[name] = fn
        return SUCCESS

    def _callback(self, name):
        with self._lock:
            return self._callbacks.get(name)

    @traced(-1)
    def set_on_ssdp_msg_fn(self, fn):
        self._keep("ssdp", fn)
        with self._lock:
            announce = fn is not None and self._discovery_on
        if announce:
            self._announce_all()
        return SUCCESS

    @traced(-1)
    def set_on_local_message_fn(self, fn):
        return self._keep("local_message", fn)

    @traced(-1)
    def set_on_local_connect_fn(self, fn):
        return self._keep("local_connect", fn)

    @traced(-1)
    def set_on_printer_connected_fn(self, fn):
        return self._keep("printer_connected", fn)

    # Required by the bridge; this agent has no use for them.
    @traced(-1)
    def set_on_message_fn(self, fn):
        return SUCCESS

    @traced(-1)
    def set_on_user_message_fn(self, fn):
        return SUCCESS

    @traced(-1)
    def set_on_subscribe_failure_fn(self, fn):
        return SUCCESS

    @traced(-1)
    def set_queue_on_main_fn(self, fn):
        return SUCCESS

    @traced(-1)
    def set_server_callback(self, fn):
        return SUCCESS

    # -- finding printers ---------------------------------------------------

    @traced(False)
    def start_discovery(self, start, sending):
        # Window thread: only flags here.
        with self._lock:
            self._discovery_on = bool(start)
            if start:
                # OrcaSlicer starts discovery on the agent it has just made live
                # (GUI/GUI_App.cpp:4418), and only an agent the printer preset
                # being edited names is made live (:4357-4358), so this is the
                # farm agent in use.
                self._farm_live = True
        if start:
            self._announce_all()
        return True

    def _announce_all(self):
        """Tell OrcaSlicer the printers exist. All seven first keys are required
        (GUI/DeviceCore/DevManager.cpp:282-290): connect_type "lan" and
        bind_state "free" say how OrcaSlicer reaches it, and dev_signal is
        NEUTRAL "", because Studio Manager reports no signal. OrcaSlicer moves
        the call to its window thread itself (Utils/NetworkAgent.cpp:169).
        Only printers that are unlocked (announcing one earlier would lock it)
        and that Studio Manager reports online. Announcing keeps a printer
        online in the device list (DevManager.cpp:427-431)."""
        fn = self._callback("ssdp")
        if fn is None:
            return
        for printer in self._printers:
            if not self._is_activated(printer) or not printer.online():
                continue
            message = {"dev_name": printer.name, "dev_id": printer.name, "dev_ip": printer.name,
                       "dev_type": printer.model["id"], "dev_signal": "", "connect_type": "lan", "bind_state": "free"}
            try:
                fn(json.dumps(message))
            except Exception:
                log("ERROR announcing %s:\n%s" % (printer.name, traceback.format_exc()))

    @traced(-1)
    def bind_detect(self, dev_ip, sec_link, detect):
        printer = self._printer(dev_ip)
        if printer is None:
            return -1
        detect.dev_id = printer.name
        detect.dev_name = printer.name
        detect.model_id = printer.model["id"]
        detect.version = str(printer.report.get("firmware") or "")
        detect.connect_type = "lan"
        detect.bind_state = "free"
        return SUCCESS

    @traced("")
    def get_user_selected_machine(self):
        with self._lock:
            return self._selected

    @traced(-1)
    def set_user_selected_machine(self, dev_id):
        with self._lock:
            self._selected = dev_id
        return SUCCESS

    # -- connecting ---------------------------------------------------------

    @traced(-1)
    def connect_printer(self, params):
        printer = self._printer(params.dev_id)
        if printer is None:
            log("connect_printer: %r is not one of this plugin's printers" % params.dev_id)
            return -1
        with self._lock:
            self._connected = printer.name
        self._mark_activated(printer)
        # A built-in agent reports the result through both callbacks
        # (Utils/MoonrakerPrinterAgent.cpp:2549). OrcaSlicer then asks for the
        # firmware version and a full status (GUI/GUI_App.cpp:2378 and :2414).
        # A printer Studio Manager does not report online is reported lost
        # (GUI/GUI_App.cpp:2463-2469).
        connected, online = self._callback("local_connect"), self._callback("printer_connected")
        if not printer.online():
            if connected is not None:
                connected(CONNECT_LOST, printer.name, "0")
            return SUCCESS
        if connected is not None:
            connected(CONNECT_OK, printer.name, "0")
        if online is not None:
            online(printer.name)
        self._push(printer)
        return SUCCESS

    @traced(-1)
    def disconnect_printer(self):
        with self._lock:
            self._connected = ""
        return SUCCESS

    # These four have defaults in OrcaSlicer, but the Python bridge still
    # requires a plugin to define them.
    @traced(-1)
    def check_cert(self):
        return SUCCESS

    @traced(-1)
    def ping_bind(self, ping_code):
        return SUCCESS

    @traced(-1)
    def bind(self, dev_ip, dev_id, dev_model, sec_link, timezone, improved, update_fn):
        return SUCCESS

    @traced(-1)
    def unbind(self, dev_id):
        return SUCCESS

    @traced(None)
    def install_device_cert(self, dev_id, lan_only):
        return None

    # -- status, filament and camera ----------------------------------------

    @traced(None)
    def get_filament_sync_mode(self):
        # Loaded filament travels inside the pushed status, as with Bambu's own
        # agent (Utils/BBLPrinterAgent.cpp:850).
        return orca.printer_agent.FilamentSyncMode.Subscription

    @traced(None)
    def get_camera_stream_mode(self):
        # No camera for a while after Studio Manager answered 404 for one.
        modes = orca.printer_agent.CameraStreamMode
        with self._lock:
            printer = self._printer(self._connected)
        if not self._camera_port or (printer is not None and time.monotonic() < printer.no_camera_until):
            return modes.None_
        return modes.HTTP_SNAPSHOT

    @traced("")
    def get_camera_url(self):
        # OrcaSlicer loads this as a picture five times a second while the
        # camera view is open (GUI/WebMediaController.cpp:39), and cannot send
        # the token, so it names this computer's listener, which fetches each
        # picture from Studio Manager for the printer last connected
        # (_camera_loop). Nothing is fetched while nobody watches.
        return "http://127.0.0.1:%d/camera.jpg" % self._camera_port if self._camera_port else ""

    def _printer(self, name):
        return next((p for p in self._printers if p.name == name), None)

    def _push(self, printer):
        """Send one printer's status through the local-message callback, the
        way a LAN printer's report arrives (GUI/GUI_App.cpp:2548, moved to the
        window thread there). OrcaSlicer drops it while the printer is still
        locked (DevManager.cpp:888). Nothing is sent for a printer Studio
        Manager reports offline, so OrcaSlicer sees no report from it."""
        fn = self._callback("local_message")
        with self._lock:
            if fn is None or not printer.online():
                return
            self._sequence += 1
            try:
                report = printer.status(self._sequence, self._tray_ids)
                text = json.dumps({"print": report})
            except Exception:
                if not printer.unreadable:              # once, not at every push
                    log("ERROR turning the status of %s into a report:\n%s" % (printer.name, traceback.format_exc()))
                printer.unreadable = True
                return
            printer.unreadable = False
        try:
            fn(printer.name, text)
        except Exception:
            log("ERROR pushing status for %s:\n%s" % (printer.name, traceback.format_exc()))
            return

    def _send_version(self, printer, sequence_id):
        """OrcaSlicer will not enable Send until it has a firmware version
        (GUI/DeviceManager.cpp:2816 and :3142). The version is Studio Manager's
        "firmware"; until it has sent one, the request is kept and answered
        when it does (_take_status). hw_ver "OTA" names the module, as a
        Bambu printer's reply does; product_name is the model's product name.
        No serial number is given."""
        fn = self._callback("local_message")
        firmware = printer.report.get("firmware")
        if fn is None or not isinstance(firmware, str) or not firmware:
            with self._lock:
                self._version_wanted[printer.name] = sequence_id
            return
        with self._lock:
            self._version_wanted.pop(printer.name, None)
        reply = {"info": {"command": "get_version", "sequence_id": sequence_id, "result": "success",
                          "module": [{"name": "ota", "sw_ver": firmware, "hw_ver": "OTA",
                                      "product_name": printer.model["product"]}]}}   # "H2D"; UNCONFIRMED that a real printer says the same
        fn(printer.name, json.dumps(reply))
        log("sent firmware version %s for %s" % (firmware, printer.name))

    # -- commands from OrcaSlicer --------------------------------------------

    @traced(-1)
    def send_message(self, dev_id, json_str, qos, flag):
        return self._command(dev_id, json_str)

    @traced(-1)
    def send_message_to_printer(self, dev_id, json_str, qos, flag):
        return self._command(dev_id, json_str)

    def _command(self, dev_id, json_str):
        """Commands arrive in Bambu's format, on OrcaSlicer's window thread
        (GUI/DeviceManager.cpp:4819), so nothing here waits. The names are
        built in GUI/DeviceManager.cpp:1411-1632. Pause, resume and stop go to
        Studio Manager on a thread of their own. Any other command, which the
        plugin API does not cover (lights, speed, temperatures, AMS settings
        and the rest) is not done and not pretended: it is logged and answered
        -1. UNCONFIRMED: what OrcaSlicer shows for each such -1."""
        printer = self._printer(dev_id)
        if printer is None:
            log("command for %r, which is not one of this plugin's printers" % dev_id)
            return -1
        message = json.loads(json_str)
        if "pushing" in message:                       # "send me a full status"
            self._push(printer)
            return SUCCESS
        if message.get("info", {}).get("command") == "get_version":
            self._send_version(printer, message["info"].get("sequence_id", "0"))
            return SUCCESS
        if message.get("system", {}).get("command") == "get_access_code":
            return SUCCESS                             # no reply: keep the code OrcaSlicer has
        command = message.get("print", {}).get("command")
        if command in ("pause", "resume", "stop"):
            threading.Thread(target=self._control, args=(printer, command), name="farm-control", daemon=True).start()
            return SUCCESS
        log("command for %s NOT done, the plugin API has no such command: %s" % (printer.name, json_str[:300]))
        return -1

    def _control(self, printer, action, quiet=False):
        """POST /printers/<id>/control. A refusal is shown in Studio Manager's
        words, unless `quiet`; a sign-in Studio Manager no longer accepts
        starts the sign-in. True when it is done or cannot be retried."""
        token = self._token
        status, body, text = call_api("POST", printer_path(printer, "control"), token=token, payload={"action": action})
        log("%s on %s: Studio Manager answered %r %s" % (action, printer.name, status, text[:300]))
        if status == 200:
            self._status_wanted.set()                  # show the new state without waiting a whole interval
            return True
        if status == 403 and body is not None and body.get("error") == "not_authenticated":
            if token == self._token:                   # not when the member signed out meanwhile
                self._sync_wanted.set()
            return True
        if not quiet:
            message = body.get("message") if body is not None else None
            self._message(message if isinstance(message, str) and message else
                          "Studio Manager could not be reached, so the printer was not told to %s." % action, "warning")
        return False

    def _stop_after_cancel(self, printer):
        """Studio Manager accepted a print after Cancel was pressed: stop it,
        quietly, again every 5 seconds for up to a minute while Studio Manager
        refuses (the job may not have started yet) or cannot be reached. On a
        thread of its own, never the print thread."""
        for _attempt in range(STOP_TRIES):
            if self._control(printer, "stop", quiet=True) or self._stop.wait(STOP_WAIT_SECONDS):
                return
        log("print: the print accepted after Cancel could NOT be stopped within a minute")

    # -- the status thread ------------------------------------------------------

    def _status_thread(self):
        """GET /status every "interval" seconds, as Studio Manager says. Each
        printer's entry is kept as its report; the timer thread pushes it. A
        printer Studio Manager reports offline, or every printer when Studio
        Manager cannot be reached, stops being announced and pushed, and the
        connected one is reported lost, as Bambu's agent does when a LAN
        printer drops (GUI/GUI_App.cpp:2463-2469). A 403 hands over to the sync
        thread, which signs in again."""
        interval = STATUS_SECONDS
        while not self._stop.is_set():
            with self._lock:
                printers = list(self._printers)
            token = self._token
            if printers and token:
                status, body, text = call_api("GET", "/status", token=token, limit=LIST_BYTES)
                entries = body.get("printers") if (status == 200 and body is not None) else None
                if status == 403 and token != self._token:
                    continue        # signed out, or signed in again, while this was on its way: not news
                problem = None if isinstance(entries, list) else "%s: %s" % (status, text[:200])
                if problem != self._status_problem:     # once per change, not at every poll
                    log("status: GET /status %s" % ("works again" if problem is None else "did not work (%s)" % problem))
                    self._status_problem = problem
                if status == 403:
                    self._sync_wanted.set()
                if isinstance(body, dict) and _is_number(body.get("interval")) and body["interval"] > 0:
                    interval = min(float(body["interval"]), STATUS_SECONDS_MAX)
                self._take_status(printers, entries if isinstance(entries, list) else [])
            self._status_wanted.wait(interval)
            self._status_wanted.clear()

    def _take_status(self, printers, entries):
        by_id = {e.get("id"): e for e in entries if isinstance(e, dict)}
        lost, back = [], []
        with self._lock:
            for printer in printers:
                was = printer.online()
                printer.report = by_id.get(printer.public_id) or {}
                if was and not printer.online():
                    lost.append(printer)
                elif printer.online() and not was:
                    back.append(printer)
            connected = self._connected
            wanted = [(p, self._version_wanted[p.name]) for p in printers
                      if p.name in self._version_wanted and p.report.get("firmware")]
        for printer in lost:
            log("status: %s is offline" % printer.name)
            fn = self._callback("local_connect")
            if printer.name == connected and fn is not None:
                fn(CONNECT_LOST, printer.name, "0")
        if back:
            log("status: online: %s" % ", ".join(p.name for p in back))
            if self._discovery_on:
                self._announce_all()
        for printer, sequence_id in wanted:
            self._send_version(printer, sequence_id)

    # -- printing -------------------------------------------------------------

    @traced(-1)
    def start_send_gcode_to_sdcard(self, params, update_fn, cancel_fn, wait_fn):
        # Before a LAN print OrcaSlicer sends a tiny file under the project name
        # "verify_job" and gives up unless this returns 0 (GUI/Jobs/PrintJob.cpp:248).
        # It is not sent anywhere: the real file follows in start_local_print.
        if params.project_name == "verify_job":
            return SUCCESS
        log("a 'send to storage' request: the plugin API has no such route")
        return -1

    @traced(-1)
    def start_local_print(self, params, update_fn, cancel_fn):
        """The real print call, on OrcaSlicer's print-job thread ("send_worker",
        GUI/SelectMachine.cpp:786), which holds the GIL while Python runs.
        update_fn(stage, code, text) moves the print dialog's progress bar;
        cancel_fn() says whether the user pressed Cancel. Both are made in
        GUI/Jobs/PrintJob.cpp:438-523 and point at that function's own
        variables, so they are dead once this returns.

        The print-thread rules, kept here and in everything this calls:
          * report only stages 0, 1 and 3; never 5 or 6
          * call update_fn and cancel_fn only on this thread, keep neither,
            never call one after returning, call no other OrcaSlicer callback
          * never wait on the window thread or the network while holding the
            GIL: the upload runs on its own thread, and this one waits with
            threading.Event.wait, which lets the GIL go, checking Cancel
          * return promptly: 0 as soon as Studio Manager accepts the print

        Cancel always cancels: ERR_CANCELED, nothing shown. Cancel itself puts
        the print dialog back on Send (GUI/SelectMachine.cpp:3613-3619 and
        :3946-3954), as with Bambu's plugin; prepare_mode() waits for this job
        (:1070), so it must end within a moment of Cancel.
        A refusal from Studio Manager is shown in its words (_refuse), and the
        print then ends as cancelled: OrcaSlicer writes "Task canceled." with
        no error screen (GUI/Jobs/PrintJob.cpp:704-713), and the dialog stays on
        that line with its Cancel button, which puts it back on Send. Nothing
        a plugin can reach does that by itself: the dialog leaves its sending
        state only from that button, a success, or a failed LAN check
        (:3795-3807); no return code or update_fn call does it."""
        if update_fn is None:
            update_fn = lambda stage, code, text: None
        if cancel_fn is None:
            cancel_fn = lambda: False
        token = self._token
        if not token:
            log("print: not signed in, so the sign-in starts and nothing is sent")
            self._sync_wanted.set()
            return ERR_CANCELED
        printer = self._printer(params.dev_id)
        if printer is None:
            log("print: %r is not a printer Studio Manager listed (any more)" % params.dev_id)
            return ERR_SEND_FAILED
        update_fn(STAGE_CREATE, 0, "")
        confirmed = {}            # "tech_approved" and "plate_acknowledged", once the member has ticked them
        while True:
            outcome, status, raw, sent_all = self._upload(printer, params, confirmed, update_fn, cancel_fn)
            if outcome == "cancelled":
                return ERR_CANCELED
            body = {}
            if status is not None:
                try:
                    body = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    pass
            body = body if isinstance(body, dict) else {}
            error = body.get("error")
            if status == 200:
                update_fn(STAGE_SENDING, 0, "")
                return SUCCESS
            if status == 409 and error in ("tech_approval_needed", "plate_check_needed") and not confirmed:
                reasons = [str(reason) for reason in body.get("reasons") or [] if reason]
                warning = body.get("plate_warning") if isinstance(body.get("plate_warning"), str) else ""
                confirmed = self._ask_to_send(printer, reasons, warning, cancel_fn)
                if not confirmed:
                    return ERR_CANCELED
                continue
            if status == 403 and error == "not_authenticated":
                if token == self._token:                # not when the member signed out meanwhile
                    log("print: Studio Manager no longer accepts the sign-in; the sign-in starts")
                    self._sync_wanted.set()
                return ERR_CANCELED
            message = body.get("message")
            if not isinstance(message, str) or not message:
                # The only words the plugin writes itself: Studio Manager gave none.
                if status is not None:
                    message = "Studio Manager did not accept the print (HTTP %s)." % status
                elif sent_all:
                    message = ("Studio Manager's answer did not arrive, so the print may or may not have been sent. "
                               "Check the Device tab.")
                else:
                    message = "Studio Manager could not be reached, so the print was not sent."
            return self._refuse(message, body.get("reserve") is True, cancel_fn)

    def _upload(self, printer, params, confirmed, update_fn, cancel_fn):
        """POST /printers/<id>/prints, multipart, streamed from the sliced file
        by an "farm-upload" thread. This thread waits for it four times a
        second, moving the progress bar to the share sent so far and checking
        Cancel; on Cancel it tells the upload to stop at its next block and
        returns at once. If the file was already all sent and Studio Manager
        then accepts the print, the upload thread asks Studio Manager to stop
        it, so Cancel always cancels.
        plate_index is 1-based (GUI/Jobs/PrintJob.cpp:215-227); ams_mapping is
        a JSON list of slot numbers, -1 for none (GUI/SelectMachine.cpp:3717).
        The file is named after the project, as OrcaSlicer names the job
        (GUI/Jobs/PrintJob.cpp:414, GUI/SelectMachine.cpp:3691-3713).
        Answers (outcome, status, body, whether the whole file was sent)."""
        try:
            mapping = json.loads(params.ams_mapping or "[]")
            if not isinstance(mapping, list) or not all(isinstance(slot, int) for slot in mapping):
                raise ValueError("not a list of numbers")
        except ValueError as error:
            log("print: ams_mapping %r could not be read (%s), so [] is sent" % (params.ams_mapping, error))
            mapping = []
        fields = [("plate", str(params.plate_index)), ("ams_mapping", json.dumps(mapping))]
        fields += [(name, "true" if getattr(params, attribute) else "false")
                   for name, attribute in (("use_ams", "task_use_ams"), ("bed_leveling", "task_bed_leveling"),
                                           ("flow_cali", "task_flow_cali"), ("timelapse", "task_record_timelapse"))]
        fields += [(name, "true") for name in sorted(confirmed)]
        job = safe_name(params.project_name) or safe_name(os.path.basename(params.filename))
        boundary = "print-farm-" + secrets.token_hex(16)
        head = "".join('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, name, value)
                       for name, value in fields)
        head += '--%s\r\nContent-Disposition: form-data; name="file"; filename="%s.gcode.3mf"\r\nContent-Type: application/octet-stream\r\n\r\n' % (
            boundary, job.removesuffix(".gcode.3mf"))
        head, tail = head.encode("utf-8"), ("\r\n--%s--\r\n" % boundary).encode("ascii")
        size = os.path.getsize(params.filename)
        cancelled, done, sent_all, lock = threading.Event(), threading.Event(), threading.Event(), threading.Lock()
        state = {"percent": 0, "result": (None, "")}

        def body():
            yield head
            sent = 0
            with open(params.filename, "rb") as stream:
                while True:
                    if cancelled.is_set():
                        raise _Cancelled()
                    block = stream.read(UPLOAD_BLOCK_BYTES)
                    if not block:
                        break
                    sent += len(block)
                    state["percent"] = int(100 * sent / size) if size else 100
                    yield block
            yield tail
            sent_all.set()

        def run():
            try:
                state["result"] = send("POST", printer_path(printer, "prints"), self._token, data=body(),
                                       headers={"Accept": "application/json",
                                                "Content-Length": str(len(head) + size + len(tail)),
                                                "Content-Type": "multipart/form-data; boundary=" + boundary},
                                       timeout=UPLOAD_TIMEOUT)
            except _Cancelled:
                state["result"] = (None, "cancelled")
            # `lock` makes "done" and "cancelled" one decision: either this
            # thread sees Cancel and stops an accepted print, or the print
            # thread sees "done" and checks Cancel itself, below.
            with lock:
                done.set()
                stop = cancelled.is_set() and state["result"][0] == 200
            if stop:
                log("print: Cancel was pressed after the file was sent, but Studio Manager accepted it; stopping it")
                self._stop_after_cancel(printer)

        log("print: sending %d bytes to %s%s" % (size, printer.name, "".join(", with " + name for name in sorted(confirmed))))
        threading.Thread(target=run, name="farm-upload", daemon=True).start()
        shown = -1
        while not done.wait(POLL_SECONDS):
            if cancel_fn():
                with lock:
                    if not done.is_set():
                        cancelled.set()
                        log("print: Cancel pressed; the print is cancelled")
                        return "cancelled", None, b"", sent_all.is_set()
                break
            if state["percent"] != shown:
                shown = state["percent"]
                update_fn(STAGE_UPLOAD, shown, "%d%%" % shown)   # Upload needs non-empty text (PrintJob.cpp:454)
        if state["percent"] != shown:
            update_fn(STAGE_UPLOAD, state["percent"], "%d%%" % state["percent"])
        status, raw = state["result"]
        if cancel_fn():                                 # pressed just as the answer came
            log("print: Cancel pressed as Studio Manager answered %r; the print is cancelled" % status)
            if status == 200:
                threading.Thread(target=self._stop_after_cancel, args=(printer,), name="farm-control", daemon=True).start()
            return "cancelled", None, b"", True
        log("print on %s: Studio Manager answered %r %s" % (
            printer.name, status, (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)[:300]))
        return "answered", status, raw, sent_all.is_set()

    def _refuse(self, text, reserve, cancel_fn):
        """Show Studio Manager's refusal, word for word, in OrcaSlicer's own
        message box, then report the print as cancelled, so the print window
        says "Task canceled." and nothing about Bambu's server. OrcaSlicer's
        own failed-send screen is not used: it shows a fixed text about Bambu's
        server, with the real reason hidden as extra detail. A refusal marked "reserve" (no reservation, or one the print
        does not fit) gets Yes and No instead of OK, and Yes opens
        reserve_page() in the browser. The buttons' labels cannot be changed
        (plugin/host/PluginHostUi.cpp:315-344), so Studio Manager's sentence
        has to end as the question they answer. The text for the buttons must
        be exactly "yes_no": any other spelling gives an OK box without an error.

        orca.host.ui.message waits for the window thread to show the box and
        for the user to close it (plugin/host/PluginHostUi.cpp:346-353,
        run_on_ui_blocking at :259-304). If the window thread is itself waiting
        for this print job (Cancel pressed before the box is up), the box would
        never appear and both would wait for ever. So the box is shown from a
        short-lived plugin thread, and this thread waits for it with Cancel
        checked. A box still waiting when Cancel is pressed appears
        afterwards; its Yes then opens nothing."""
        log("refusal: showing it, then cancelling: %r" % text)
        done, gave_up = threading.Event(), threading.Event()

        def show():
            answer = None
            try:
                answer = orca.host.ui.message(text, buttons="yes_no" if reserve else "ok",
                                              icon="question" if reserve else "warning")
            except Exception:
                log("ERROR: the message box could not be shown:\n" + traceback.format_exc())
                self._notify(text)                  # so the member still sees the sentence
            finally:
                done.set()
            if reserve and answer == "yes" and not gave_up.is_set():
                self._open_browser(reserve_page())

        threading.Thread(target=show, name="farm-refusal", daemon=True).start()
        while not done.wait(POLL_SECONDS):
            if cancel_fn() or self._stop.is_set():
                gave_up.set()
                break
        return ERR_CANCELED

    def _ask_to_send(self, printer, reasons, warning, cancel_fn):
        """A modal window with a part for each thing to confirm: Studio
        Manager's tech approval reasons, and its build plate warning, each
        with a checkbox of its own. Send stays off until every box shown is
        ticked. Answers the fields to send again ({} when cancelled)."""
        name = html.escape(printer.name)
        parts = ""
        if reasons:
            parts += TECH_PART % {"printer": name,
                                  "reasons": "".join("<li>%s</li>" % html.escape(reason) for reason in reasons)}
        if warning:
            parts += PLATE_PART % {"printer": name, "warning": html.escape(warning)}
        if not parts:
            return {}
        height = 200 + (210 if reasons else 0) + (160 if warning else 0)
        answer = self._window(CHECK_PAGE % {"parts": parts}, CHECK_TITLE if reasons else PLATE_TITLE, height, cancel_fn) or {}
        confirmed = {}
        if reasons and answer.get("tech"):
            confirmed["tech_approved"] = True
        if warning and answer.get("plate"):
            confirmed["plate_acknowledged"] = True
        complete = bool(confirmed) and (not reasons or "tech_approved" in confirmed) and (not warning or "plate_acknowledged" in confirmed)
        return confirmed if complete else {}

    def _window(self, page, title, height, cancel_fn):
        """Show the plugin's modal window and wait for it. Answers what
        the page submitted, as a dict, or None when it was closed, could not be
        shown, or Cancel was pressed. Submit and close are separate events, and
        exactly one of them fires (GUI/WebDialog.cpp:179-193, :198-215).

        Safe on the print thread (the print-thread rules in
        start_local_print): create_window queues the window's
        creation and returns at once (plugin/host/PluginHostUi.cpp:373-438);
        its callbacks take the GIL on the window thread (:90-145) and only set
        flags here; this thread waits with threading.Event.wait. Cancel in the
        print dialog sets cancel_fn before prepare_mode() waits for this job
        (GUI/SelectMachine.cpp:3612-3617), so checking it here ends the wait.
        UNCONFIRMED: how these windows look and behave."""
        answered = threading.Event()
        answer = {"data": None}

        def on_submit(data):
            if isinstance(data, str):
                try:
                    data = json.loads(data)
                except ValueError:
                    data = {}
            answer["data"] = data if isinstance(data, dict) else {}
            answered.set()

        def on_close():
            answered.set()

        try:
            window = orca.host.ui.create_window(page, title=title, width=WINDOW_WIDTH, height=height,
                                                on_close=on_close, on_submit=on_submit, style=orca.host.ui.WINDOW_MODAL)
        except Exception:
            log("ERROR: the window %r could not be shown:\n%s" % (title, traceback.format_exc()))
            return None
        asked = time.monotonic()
        while not answered.wait(POLL_SECONDS):
            if cancel_fn() or self._stop.is_set():
                log("window %r: stopped waiting after %.1f s" % (title, time.monotonic() - asked))
                try:
                    window.close()                      # queued for the window thread (:544-554); never waits
                except Exception:
                    pass
                return None
        log("window %r: %s after %.1f s" % (title, "submitted" if answer["data"] is not None else "closed",
                                             time.monotonic() - asked))
        return answer["data"]

    # Not used for a LAN-type printer. Defined because OrcaSlicer requires it.
    @traced(-1)
    def start_print(self, params, update_fn, cancel_fn, wait_fn):
        return -1

    @traced(-1)
    def start_local_print_with_record(self, params, update_fn, cancel_fn, wait_fn):
        return -1

    @traced(-1)
    def start_sdcard_print(self, params, update_fn, cancel_fn):
        return -1

    # -- projects and presets, told by OrcaSlicer's lifecycle events ---------

    def on_lifecycle_event(self, event, ctx):
        """OrcaSlicer calls this on every enabled capability, on the thread that
        fired the event, normally the window thread (plugin/PluginManager.cpp:2616-2643).
        Method bound at plugin/PythonPluginBridge.cpp:473; a printer agent can
        override it through plugin/PyPluginTrampoline.hpp:218-221, the base of
        plugin/pluginTypes/printerAgent/PrinterAgentPluginCapabilityTrampoline.hpp:60.
        UNCONFIRMED: that it reaches a printer agent in a run.
        Only flags and a thread start here: never a preset change, never a wait."""
        try:
            events = orca.LifecycleEvent
            if event == events.ProjectOpened:
                self._project_opened(ctx)
            elif event == events.PresetSelected and ctx.msg == "printer":
                # Tab::select_preset fires this for a printer (GUI/Tab.cpp:7779-7792),
                # also for this plugin's own begin_update (PluginHostPresets.cpp:389-392).
                self._farm_live = self._edited_printer()[3] == AGENT_ID
            elif event == events.ProjectClosed:
                # Fired before a project is replaced (GUI/Plater.cpp:10839-10845),
                # with the preset in use before the load still edited.
                self._farm_live = self._edited_printer()[3] == AGENT_ID
        except Exception:
            log("ERROR in on_lifecycle_event:\n" + traceback.format_exc())

    @staticmethod
    def _edited_printer():
        """The printer preset being edited: its name, whether it is a system
        preset, whether it has unsaved changes, and its printer_agent
        (plugin/host/PluginHostPresets.cpp:875-877, :809, :811, :819)."""
        current = orca.host.preset_bundle().current_printer_preset()
        return current.name, bool(current.is_system), bool(current.is_dirty), current.config_value("printer_agent")

    def _project_opened(self, ctx):
        """Fired by Plater::load_project once the project's presets are loaded
        (GUI/Plater.cpp:16254-16258), so the project's printer preset is
        already selected and, for a stock Bambu preset, OrcaSlicer has already
        switched to its "bbl" agent (GUI/GUI_App.cpp:4332-4337). No plugin can
        stop that. If the farm agent was in use before the load and the
        project's printer preset is the stock preset of a model the farm has,
        that model's farm preset is selected again, once, from a plugin thread
        (_reselect)."""
        name, system, _dirty, agent = self._edited_printer()
        before, self._farm_live = self._farm_live, agent == AGENT_ID
        with self._lock:
            model = next((m for m in self._farm_models.values() if system and m["parent"] == name), None)
        if agent == AGENT_ID or not before or model is None:
            return
        target = self._full_name(model["preset"])
        log("a project opened on the stock preset %r: selecting %r again" % (name, target))
        threading.Thread(target=self._reselect, args=(target,), name="farm-project", daemon=True).start()

    def _reselect(self, target):
        """On its own thread. Skipped if the preset step is running."""
        if not self._preset_lock.acquire(blocking=False):
            log("presets: not selecting %r: the preset step is running" % target)
            return
        try:
            self._select_preset(target)
        except Exception:
            log("ERROR selecting %r:\n%s" % (target, traceback.format_exc()))
        finally:
            self._preset_lock.release()

    def _wait_until_saved(self, target):
        """Wait, up to DIRTY_WAIT_SECONDS, while the printer preset being edited
        has unsaved changes (Preset.is_dirty, plugin/host/PluginHostPresets.cpp:811
        and :875-877). Selecting another preset then would bring OrcaSlicer's
        unsaved-changes question (Tab::select_preset, through begin_update at
        :389-394), which Bambu's plugin never causes. True when it is clean.
        A project opened with changed settings counts as unsaved changes, and
        stays so until the user saves or discards them."""
        deadline = time.monotonic() + DIRTY_WAIT_SECONDS
        waited = False
        while orca.host.preset_bundle().current_printer_preset().is_dirty:
            if not waited:
                log("presets: the printer preset has unsaved changes, so %r is not selected yet" % target)
                waited = True
            if time.monotonic() > deadline or self._stop.wait(0.5):
                log("presets: the printer preset still has unsaved changes, so %r is NOT selected" % target)
                return False
        return True

    def _select_preset(self, target):
        """Select a printer preset from a plugin thread, once the edited one has
        no unsaved changes (_wait_until_saved).
        orca.host.preset.printer.begin_update(name) runs Tab::select_preset on
        the window thread and blocks this thread until it is done, with the GIL
        let go (plugin/host/PluginHostPresets.cpp:361-416, :724-738;
        plugin/host/PluginHostUi.cpp:259-304). Its own text says to call it
        from a Script worker; nothing in the code checks that. The transaction
        it returns is left unused: nothing is staged or committed."""
        if not self._wait_until_saved(target):
            return False
        try:
            orca.host.preset.printer.begin_update(target)
            log("presets: selected %r" % target)
            return True
        except (RuntimeError, ValueError) as error:
            # A declined unsaved-changes question, OrcaSlicer closing, or a preset not offered.
            log("presets: %r NOT selected: %s: %s" % (target, type(error).__name__, error))
        return False

    # -- the timer thread -------------------------------------------------------

    def _timer_thread(self):
        """Once a second. It must never wait on OrcaSlicer or the network: the
        pushes it sends are what keep the Device tab alive."""
        self._load_filament_ids()
        second = 0
        while not self._stop.wait(1.0):
            second += 1
            if second % ANNOUNCE_SECONDS == 0 and self._discovery_on:
                self._announce_all()
            self._act_on_clicks()
            if second % PUSH_SECONDS == 0:          # Studio Manager's last answer, again; see _push
                for printer in self._printers:
                    self._push(printer)

    def _load_filament_ids(self):
        """OrcaSlicer 2.5.1 knows filaments by its own codes. Only its built-in
        Bambu agent turns a printer's Bambu codes into those, using a list it
        ships in its resources folder (Utils/BBLPrinterAgent.cpp:58). A plugin
        agent has to do the same: filament sync matches a tray by OrcaSlicer's
        code alone (libslic3r/PresetBundle.cpp:4640), so an untranslated tray
        falls back to a Generic preset."""
        try:
            rows = read_json(os.path.join(self._resources, "printers", "bambu_filament_ids.json"))["filaments"]
            found = {row["bambu_id"]: orca_id for orca_id, row in rows.items()}
        except Exception as error:
            log("filament codes: OrcaSlicer's list could not be read, so trays carry Bambu's own codes: %s" % type(error).__name__)
            return
        with self._lock:
            self._tray_ids = found
        log("filament codes: read %d" % len(found))

    # -- the sync thread: Studio Manager's printer list, and the presets made from it

    def _sync_thread(self):
        """Everything that waits on Studio Manager's printer list or selects presets:

          1. wait until OrcaSlicer's presets exist;
          2. apply the list kept from the last good answer (PRINTERS_NAME), so a
             start with no network still shows the printers;
          3. fetch the list: at start, then every SYNC_SECONDS, and at once
             when Reconnect or a 403 asks. Signing in happens here too. With
             no stored sign-in the browser opens at start and when asked, but
             not on the timer, so a member who closed the tab is not shown it
             again every ten minutes. A stored sign-in that Studio Manager
             refuses (403) opens the browser whenever that is found, the timer
             included.

        Like Bambu's network plugin, the user signs in and the printers
        appear; nothing is picked or typed."""
        if not self._wait_for_presets():
            return
        if not address_is_safe(STUDIO_MANAGER):
            log("STOPPED: Studio Manager's address %s is plain http to another computer, so the sign-in would "
                "travel unprotected. Nothing is sent." % STUDIO_MANAGER)
            self._notify("%s cannot reach Studio Manager safely, so it will not sign in. Download it again from "
                         "Studio Manager, or tell the shop's staff." % AGENT_NAME)
            return
        self._apply_cached_list()
        self._preset_step("start, with the list kept from the last good answer")
        why = "start"
        while not self._stop.is_set():
            self._warn_if_newer()
            try:
                self._sync(why, may_sign_in=why != "timer")
            except Exception:
                log("ERROR in the sync:\n" + traceback.format_exc())
            asked = self._sync_wanted.wait(SYNC_SECONDS)
            self._sync_wanted.clear()
            why = "asked" if asked else "timer"

    def _wait_for_presets(self):
        """Both calls raise until the main window exists, and the window is
        built after the presets are loaded (GUI/GUI_App.cpp:3723 and :3754)."""
        for _attempt in range(PRESET_WAIT_TRIES):
            try:
                orca.host.plater()
                orca.host.preset_bundle().printers
                return True
            except Exception:
                pass
            if self._stop.wait(PRESET_WAIT_SECONDS):
                return False
        log("presets: gave up, OrcaSlicer's presets never became available")
        return False

    def _sync(self, why, may_sign_in):
        """One fetch of the printer list. A 403 means the sign-in is no good:
        the token and the kept list are deleted, the printers are no longer
        announced, and the browser sign-in starts again. Anything else that
        is not an answer keeps the list from the last good answer."""
        token = self._token = self._token or self._read_token()
        if not token:
            if not may_sign_in:
                return
            log("sync (%s): not signed in, so the browser sign-in starts" % why)
            token = self._browser_sign_in()
            if not token:
                return
        result = self._fetch(token, why)
        if result == "forbidden":
            if token != self._token:
                return              # the member signed out while this was on its way
            self._signed_out()
            token = self._browser_sign_in()
            if not token:
                return
            result = self._fetch(token, why + ", after signing in again")
        if not isinstance(result, list):
            return
        self._keep_list(result)
        self._apply_list(result)
        self._status_wanted.set()           # their status now, not at the next interval
        self._preset_step("%s, with Studio Manager's answer" % why)

    def _fetch(self, token, why):
        """GET /printers. Answers the list, or "forbidden" on a 403, or None
        when it did not work."""
        status, body, text = call_api("GET", "/printers", token=token, limit=LIST_BYTES)
        if status == 403:
            log("sync (%s): GET /printers answered 403, so the stored sign-in is no good" % why)
            return "forbidden"
        printers = body.get("printers") if (status == 200 and body is not None) else None
        if not isinstance(printers, list):
            log("sync (%s): GET /printers did not work (%s), so the list kept from the last good answer stays: %s" % (
                why, status if status is not None else "no answer", text[:300]))
            message = body.get("message") if body is not None else None
            if isinstance(message, str) and message:
                self._message_once(message, "warning")          # Studio Manager's words, unchanged
            return None
        log("sync (%s): Studio Manager listed %d printers" % (why, len(printers)))
        self._offer_update(body.get("plugin_version"), body.get("plugin_sha256"))
        return printers

    def sign_out(self):
        """For the Sign out action, on a plugin thread. The local copy of the
        token goes first, as on a 403, and then Studio Manager is told to
        revoke it (DELETE /session); a 403 there means it was revoked already.
        A request another thread sent with the token before it went can still
        come back 403 afterwards. Each place that acts on a 403 therefore
        checks that the token it sent is still the plugin's, so signing out
        never opens the browser sign-in. That starts again at the next start
        or Reconnect."""
        token = self._token or self._read_token()
        if not token:
            self._notify(AGENT_NAME + ": not signed in.")
            return
        self._signed_out("signed out")
        status, _body, text = call_api("DELETE", "/session", token=token)
        log("sign-out: DELETE /session answered %r %s" % (status, text[:300]))
        self._notify(AGENT_NAME + ": signed out." if status in (200, 403) else
                     AGENT_NAME + ": signed out on this computer. Studio Manager could not be told, "
                     "so the sign-in stays valid there until it expires.")

    def _signed_out(self, why="Studio Manager no longer accepts the stored sign-in"):
        log("sign-in: %s. The token and the kept list are deleted, and the farm printers are no longer "
            "announced. The presets stay until the next good answer" % why)
        self._forget_token()
        self._remove(PRINTERS_NAME)
        with self._lock:
            self._printers = []

    def _remove(self, name):
        try:
            os.remove(self._path(name))
        except FileNotFoundError:
            pass

    # -- the printer list kept from the last good answer -----------------------

    def _keep_list(self, printers):
        try:
            with open(self._path(PRINTERS_NAME), "w", encoding="utf-8") as stream:
                json.dump({"saved": time.strftime("%Y-%m-%d %H:%M:%S"), "printers": printers}, stream)
        except Exception as error:
            log("printer list: %s could not be written: %s" % (PRINTERS_NAME, type(error).__name__))

    def _apply_cached_list(self):
        try:
            data = read_json(self._path(PRINTERS_NAME))
            printers = data["printers"]
            if not isinstance(printers, list):
                raise ValueError("not a list")
        except FileNotFoundError:
            return
        except Exception as error:
            log("printer list: %s could not be read, so it is not used: %s" % (PRINTERS_NAME, type(error).__name__))
            return
        log("printer list: using the list kept at %s: %d printers" % (data.get("saved"), len(printers)))
        self._apply_list(printers)

    # -- from the list to printers and models ----------------------------------

    def _model_table(self):
        """OrcaSlicer's Bambu model list (read_bambu_models), read once a run."""
        if not self._bambu_models:
            self._bambu_models = read_bambu_models(self._resources)
            log("models: OrcaSlicer knows %d Bambu models" % len(self._bambu_models))
        return self._bambu_models

    @staticmethod
    def _find_parent(full, printers):
        """The built-in 0.4 nozzle preset of a model, by OrcaSlicer's naming
        ("Bambu Lab H2D 0.4 nozzle", resources/profiles/BBL/machine/). Every model of an installed vendor is loaded, visible or not
        (libslic3r/PresetBundle.cpp:3324-3342 loads each vendor whole; :3685-3690
        and libslic3r/Preset.cpp:1004-1009 only set visibility), so adding any
        one Bambu printer in OrcaSlicer loads them all. UNCONFIRMED in a run."""
        preset = printers.find_preset("%s %s nozzle" % (full, NOZZLE_VARIANT))
        return preset.name if preset is not None and preset.is_system else None

    @staticmethod
    def _bambu_presets_loaded(printers):
        for name in printers.preset_names():
            preset = printers.find_preset(name) if name.startswith(BAMBU_PREFIX) else None
            if preset is not None and preset.is_system:
                return True
        return False

    def _model_info(self, code, full, printers):
        """The model dict FarmPrinter describes, or None when OrcaSlicer has no
        built-in preset for the model loaded. The extruder count is the
        parent preset's (its nozzle_diameter has one value per extruder,
        plugin/PluginBindingUtils.hpp:79-84). The newer status format is used
        for a model with more than one extruder, whose extruders OrcaSlicer
        reads only from it (GUI/DeviceManager.cpp:5345, :5558), and for one
        OrcaSlicer's own data puts in its "series_o", the H2 family
        (resources/printers/<code>.json "printer_series"; GUI/DeviceManager.cpp:1215
        is_series_o). UNCONFIRMED that a real H2S reports in that format."""
        parent = self._find_parent(full, printers)
        if parent is None:
            log("models: %s left out: no built-in %s nozzle preset for it is loaded" % (full, NOZZLE_VARIANT))
            return None
        value = printers.find_preset(parent).config_value("nozzle_diameter")
        extruders = len(value.split(",")) if isinstance(value, str) and value.strip() else 1
        new_format = extruders > 1 or printer_info(self._resources, code).get("printer_series") == "series_o"
        product = full[len(BAMBU_PREFIX):] if full.startswith(BAMBU_PREFIX) else full
        log("models: %s is model ID %s, parent preset %r, %d extruder(s), %s status format" % (
            full, code, parent, extruders, "newer" if new_format else "older"))
        return {"id": code, "full": full, "product": product, "parent": parent, "preset": FARM_PRESET % product,
                "extruders": extruders, "new_format": new_format}

    def _apply_list(self, printers_answer):
        """Turn Studio Manager's printer list into printers and models. A printer is left out, with a log line, when its entry is not
        usable, its model is not one OrcaSlicer knows, or OrcaSlicer has no
        built-in preset for that model loaded."""
        printers = orca.host.preset_bundle().printers
        table = self._model_table()
        models = {}             # full name -> model dict, or None when it cannot be used
        entries = {}
        for raw in printers_answer:
            raw = raw if isinstance(raw, dict) else {}
            public_id, given = raw.get("id"), raw.get("name")
            name = safe_name(given)
            if not isinstance(public_id, str) or not public_id or not name or name in entries:
                log("printers: left out an entry with no usable or a repeated id or name: id=%r name=%r" % (public_id, given))
                continue
            match = match_model(raw.get("model"), table, self._resources)
            if match is None:
                log("printers: %s left out: its model %r is not a Bambu model OrcaSlicer knows" % (name, raw.get("model")))
                continue
            code, full = match
            if full not in models:
                models[full] = self._model_info(code, full, printers)
            if models[full] is None:
                continue
            if name == models[full]["preset"]:
                log("printers: %s left out: its name is the name of a model preset" % name)
                continue
            entries[name] = (public_id, models[full])
        if any(m is None for m in models.values()) and not self._bambu_presets_loaded(printers):
            self._message_once(NO_BAMBU_TEXT, "info")
        with self._lock:
            old = {p.name: p for p in self._printers}
            new = []
            for name, (public_id, model) in entries.items():
                printer = old.get(name) or FarmPrinter(name, public_id, model)
                printer.public_id, printer.model = public_id, model
                new.append(printer)
            self._printers = new
            self._farm_models = {full: m for full, m in models.items() if m}
        log("printers: %d listed, %d shown: %s" % (len(printers_answer), len(new), ", ".join(
            "%s (%s, Studio Manager id %s)" % (p.name, p.model["product"], p.public_id) for p in new) or "none"))

    # -- the presets ------------------------------------------------------------

    def _preset_json(self, name, parent, host):
        """One printer preset. It inherits a built-in Bambu preset and sets
        only what differs. An empty access code ("printhost_apikey") makes
        OrcaSlicer use its fixed one (GUI/GUI_App.cpp:4485)."""
        preset = {"type": "machine", "name": name, "from": "User", "instantiation": "true", "version": "1.0.0",
                  "inherits": parent, "printer_settings_id": name, "printer_agent": AGENT_ID}
        if host:
            preset["print_host"] = host
        return preset

    @staticmethod
    def _full_name(name):
        return "_local/%s/%s" % (BUNDLE_ID, name)

    def _printer_file(self, printer):
        """A printer's own preset, used for a moment to unlock it (_unlock_once)."""
        return printer.name, self._preset_json(printer.name, printer.model["parent"], printer.name)

    @staticmethod
    def _preset_path(bundle_dir, name):
        """A preset's file: OrcaSlicer reads printer presets from the bundle's
        "machine" folder, and the file name is the preset's name
        (libslic3r/Preset.hpp:33-35, libslic3r/Preset.cpp:2074-2077)."""
        return os.path.join(bundle_dir, "machine", name + ".json")

    def _ours_loaded(self, machines):
        """Short names of every loaded printer preset in this plugin's bundle."""
        prefix = self._full_name("")
        return {name[len(prefix):] for name in machines.preset_names() if name.startswith(prefix)}

    def _protected(self, machines):
        """The preset of this bundle that is selected and has unsaved changes,
        if there is one, as a set. A reload that would remove it fails
        (libslic3r/PresetBundle.cpp:1718-1731 and :1830-1842), so it stays
        until a later sync finds it saved or no longer selected."""
        prefix = self._full_name("")
        selected = machines.get_selected_preset_name()
        if not selected.startswith(prefix) or not machines.get_edited_preset().is_dirty:
            return set()
        log("preset: kept for now, selected with unsaved changes: machine %r" % selected[len(prefix):])
        return {selected[len(prefix):]}

    def _preset_step(self, why):
        """Write the presets the printer list calls for and unlock new printers. On the
        sync thread, never the window thread, as begin_update() requires.
        While it runs it holds _preset_lock, so a project opened meanwhile is
        left alone (_reselect)."""
        with self._preset_lock:
            try:
                self._preset_step_locked(why)
            except Exception:
                log("ERROR in the preset step:\n" + traceback.format_exc())

    def _preset_step_locked(self, why):
        """  1. load a model preset (FARM_PRESET) for each model, and a preset
                for each printer still locked; remove nothing yet, because the
                selected preset may be one that is about to go;
             2. unlock those printers (_unlock_once);
             3. switch back to the preset selected before, or to a farm preset
                the first time farm printers exist (_switch_target);
             4. remove this plugin's presets no longer wanted.
        A selected preset with unsaved changes is never removed (_protected)."""
        machines = orca.host.preset_bundle().printers
        prefix = self._full_name("")
        with self._lock:
            printers = list(self._printers)
            models = list(self._farm_models.values())
            blocked = self._unlock_blocked
        log("preset step (%s): %d printers of %d models" % (why, len(printers), len(models)))
        model_files = [(m["preset"], self._preset_json(m["preset"], m["parent"], "")) for m in models]
        locked = [] if blocked else [p for p in printers if not self._is_activated(p)]

        if not self._sync_bundle(machines, model_files + [self._printer_file(p) for p in locked], []):
            return
        original = machines.get_selected_preset_name()
        if locked:
            self._unlock_once(locked)
        still_locked = [p for p in locked if not self._is_activated(p)]
        farm_files = model_files + [self._printer_file(p) for p in still_locked]
        keep = {name for name, _content in farm_files}

        target, first = self._switch_target(original, keep, models, printers, machines)
        if target and target != machines.get_selected_preset_name():
            if self._select_preset(target):
                if first:
                    self._record_first_selection("selected %r" % target)
            elif locked:
                log("unlock: switching back to %r FAILED, so nothing is removed" % target)
                return

        protected = self._protected(machines)
        current = machines.get_selected_preset_name()
        if current.startswith(prefix):
            protected.add(current[len(prefix):])        # never remove the selected printer preset
        unwanted = sorted(self._ours_loaded(machines) - keep - protected)
        self._sync_bundle(machines, farm_files, unwanted)
        if len(still_locked) < len(locked) and self._discovery_on:
            self._announce_all()

    def _switch_target(self, original, keep, models, printers, machines):
        """Which printer preset to have selected after the preset step, and
        whether it is the first-start selection. Answers (full name, bool).

        The first time farm models exist and the preset selected is not one
        that uses this agent, a farm preset is selected once: the one for the
        selected preset's model (its printer_model) if the farm has it, else
        the first. FIRST_SELECTION_NAME records that it was done, or that the
        farm agent was already in use, so it never happens again uninvited.
        Otherwise: the preset selected before, unless that is one of this
        plugin's presets that is going, in which case its model's farm preset."""
        prefix = self._full_name("")
        if not models:
            return original, False
        chosen = machines.find_preset(original)
        agent = chosen.config_value("printer_agent") if chosen is not None else None
        model_name = chosen.config_value("printer_model") if chosen is not None else None
        if not os.path.isfile(self._path(FIRST_SELECTION_NAME)):
            if agent == AGENT_ID:
                self._record_first_selection("the farm agent was already in use (%r)" % original)
            else:
                pick = next((m for m in models if m["full"] == model_name), models[0])
                log("presets: first farm printers; %r is selected once" % pick["preset"])
                return self._full_name(pick["preset"]), True
        if original.startswith(prefix) and original[len(prefix):] not in keep:
            printer = next((p for p in printers if p.name == original[len(prefix):]), None)
            return self._full_name((printer.model if printer else models[0])["preset"]), False
        return original, False

    def _record_first_selection(self, what):
        try:
            with open(self._path(FIRST_SELECTION_NAME), "w", encoding="utf-8") as stream:
                json.dump({"done": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what}, stream)
            log("presets: first-start selection recorded as done: %s" % what)
        except Exception as error:
            log("presets: %s could not be written: %s" % (FIRST_SELECTION_NAME, type(error).__name__))

    def _unlock_once(self, locked):
        """Select each locked printer's preset for a moment, so OrcaSlicer
        creates and saves that printer unlocked. _select_preset waits first
        while the selected preset has unsaved changes. The caller switches
        back afterwards."""
        for printer in locked:
            started = time.monotonic()
            if not self._select_preset(self._full_name(printer.name)):
                log("unlock: %s and the rest stay locked until the next sync" % printer.name)
                return
            while not self._is_activated(printer) and time.monotonic() - started < UNLOCK_WAIT_SECONDS and not self._stop.is_set():
                time.sleep(POLL_SECONDS)
            log("unlock: %s %s after %.1f s" % (printer.name, "connected" if self._is_activated(printer) else "NOT connected",
                                                 time.monotonic() - started))

    def _sync_bundle(self, machines, wanted, unwanted):
        """Make sure each printer preset in `wanted` ((name, content)) is
        loaded from a file with exactly that content, and none named in
        `unwanted` is. Writes and reloads only when that is not so already."""
        if not wanted and not unwanted:
            return True
        bundle_dir = self._known_bundle_dir(machines)
        if bundle_dir and self._bundle_matches(machines, bundle_dir, wanted, unwanted):
            return True
        return self._write_bundle(machines, wanted, unwanted, bundle_dir)

    def _bundle_matches(self, machines, bundle_dir, wanted, unwanted):
        for name, content in wanted:
            if machines.find_preset(self._full_name(name)) is None:
                return False
            try:
                if read_json(self._preset_path(bundle_dir, name)) != content:
                    return False
            except Exception:
                return False
        for name in unwanted:
            if machines.find_preset(self._full_name(name)) is not None:
                return False
            if os.path.exists(self._preset_path(bundle_dir, name)):
                return False
        return True

    def _known_bundle_dir(self, machines):
        """Where OrcaSlicer read this plugin's bundle from, if any of its
        presets is loaded: <data>/user/<folder>/_local/<BUNDLE_ID>, where
        <folder> is the active account's folder or "default"
        (libslic3r/PresetBundle.cpp:1609-1617). A plugin cannot ask which, but a
        loaded preset's file names it (Preset.file, plugin/host/PluginHostPresets.cpp:806)."""
        for name in self._ours_loaded(machines):
            preset = machines.find_preset(self._full_name(name))
            if preset is not None and preset.file:
                return os.path.dirname(os.path.dirname(preset.file))     # <bundle>/machine/<name>.json
        return ""

    def _candidate_dirs(self):
        """With nothing of this bundle loaded, every user folder is a candidate,
        checked after the reload."""
        user_root = os.path.join(self._data_dir, "user")
        folders = ["default"]
        if os.path.isdir(user_root):
            folders += sorted(name for name in os.listdir(user_root)
                              if name != "default" and os.path.isdir(os.path.join(user_root, name)))
        return [os.path.join(user_root, folder, "_local", BUNDLE_ID) for folder in folders]

    def _write_bundle(self, machines, wanted, unwanted, known_dir):
        """Write `wanted`, delete `unwanted`, reload this bundle
        (orca.host.preset.bundles.reload_local, plugin/host/PluginHostPresets.cpp:592-621,
        libslic3r/PresetBundle.cpp:1609), and accept the folder only if
        OrcaSlicer's lists then match. On any failure every file this call
        wrote or deleted is put back as it was, and folders it made are
        removed, so the files on disk stay what OrcaSlicer last loaded."""
        metadata = {"id": BUNDLE_ID, "name": AGENT_NAME, "version": VERSION}
        for bundle_dir in ([known_dir] if known_dir else self._candidate_dirs()):
            local_dir = os.path.dirname(bundle_dir)
            machine_dir = os.path.dirname(self._preset_path(bundle_dir, ""))
            created_dirs = [path for path in [machine_dir, bundle_dir, local_dir] if not os.path.isdir(path)]
            before = {}             # path -> bytes it held, or None if it did not exist
            reloaded = False

            def remember(path):
                if path not in before:
                    try:
                        with open(path, "rb") as stream:
                            before[path] = stream.read()
                    except FileNotFoundError:
                        before[path] = None

            try:
                os.makedirs(machine_dir, exist_ok=True)
                files = [(self._preset_path(bundle_dir, name), content) for name, content in wanted]
                files.append((os.path.join(bundle_dir, "bundle_metadata.json"), metadata))
                for path, content in files:
                    remember(path)
                    with open(path, "w", encoding="utf-8") as stream:
                        json.dump(content, stream, indent=2)
                for name in unwanted:
                    path = self._preset_path(bundle_dir, name)
                    if os.path.exists(path):
                        remember(path)
                        os.remove(path)
                if self._bundle_pinned:
                    log("preset: written to %s; OrcaSlicer loads them at its next start" % self._path_for_log(bundle_dir))
                    return False
                orca.host.preset.bundles.reload_local(BUNDLE_ID)
                reloaded = True
                missing = [name for name, _content in wanted if machines.find_preset(self._full_name(name)) is None]
                extra = [name for name in unwanted if machines.find_preset(self._full_name(name)) is not None]
                if missing or extra:
                    raise RuntimeError("reloaded, but OrcaSlicer's list is not as wanted here. Missing: %s. Still there: %s"
                                       % (", ".join(missing) or "none", ", ".join(extra) or "none"))
                log("preset: in %s, loaded %s; removed %s" % (
                    self._path_for_log(bundle_dir), ", ".join(name for name, _content in wanted) or "nothing",
                    ", ".join(unwanted) or "nothing"))
                return True
            except Exception as error:
                # OrcaSlicer's own reasons are its text, for example "Local
                # bundle contains an invalid preset" or "Preset outside this
                # bundle depends on it: <name>" (libslic3r/PresetBundle.cpp:1684-1766).
                log("preset: folder %s did not work: %s: %s" % (self._path_for_log(bundle_dir), type(error).__name__, error))
                if known_dir and not reloaded and BLOCKING_COPY_ERROR in str(error):
                    # A preset of the user's own inherits from this bundle, and
                    # while it exists no reload can succeed (:1734-1766). The
                    # check is only on reload: at start OrcaSlicer loads the
                    # bundle from disk without it (:1446-1459). So the files
                    # are kept, take effect at the next start, and no reload is
                    # tried again this run.
                    self._bundle_pinned = True
                    log("preset: files kept; they take effect when OrcaSlicer next starts")
                    return False
                for path, content in before.items():
                    try:
                        if content is None:
                            if os.path.exists(path):
                                os.remove(path)
                        else:
                            with open(path, "wb") as stream:
                                stream.write(content)
                    except OSError as restore_error:
                        log("preset: %s could not be put back: %s" % (os.path.basename(path), type(restore_error).__name__))
                for path in reversed(created_dirs):                # deepest first
                    try:
                        os.rmdir(path)                             # only if now empty
                    except OSError:
                        pass
                if reloaded:
                    try:
                        orca.host.preset.bundles.reload_local(BUNDLE_ID)
                    except Exception as reload_error:
                        log("preset: reloading the files as they were put back failed: %s" % reload_error)
        log("preset: NOT loaded. No preset folder worked.")
        return False

    # -- updating the plugin in place ---------------------------------------------
    #
    # Studio Manager's printer list names the plugin version it hands out and
    # the SHA-256 of that file. When the version is newer than this one, a notice
    # offers "Update now". If the member clicks it, the plugin fetches the file
    # from Studio Manager (GET /plugin, with the token), checks it, and puts it
    # in place of its own file. OrcaSlicer loads it at its next start. If the
    # member never clicks, nothing happens, and the notice returns next start.
    #
    # Why OrcaSlicer 2.5.1 allows this (read in its source, not yet run):
    #   - a plugin may write under OrcaSlicer's data folder with no permission
    #     of its own, except a few denied names, and the plugin's own file is
    #     not one of them (plugin/PluginAuditManager.cpp:2220-2225, :1876-1884;
    #     the denied names :715-741 and :770-817);
    #   - OrcaSlicer keeps no hash, size or time of the plugin file. At a start
    #     it reads the header from the file on disk, keeps the saved
    #     permissions, and accepts a changed "# version"
    #     (plugin/PluginFsUtils.cpp:782-787, :1064-1078);
    #   - the plugin's folder may hold only one .py file (:1400-1406), so the
    #     new file waits in the storage folder until it replaces the old one.
    # If a later OrcaSlicer forbids it, the write fails with PermissionError,
    # OrcaSlicer's own log gets a line starting "[AUDIT] block path=", and the
    # plugin falls back to a notice with a link to Studio Manager's download
    # page, as after any other failure here. Nothing on disk changes then.
    #
    # A file that cannot be loaded could never update itself again, so the new
    # file is checked first (_fetch_update), and it changes the plugin file in
    # one step, os.replace, never a partly written file (_replace_plugin_file).

    def _offer_update(self, version, sha256):
        """On the sync thread, with each printer list. Remembers what Studio
        Manager offers, and shows the notice once a run when the version is
        newer than this one. An older or unreadable version is never offered,
        so a server set back to an earlier plugin does not downgrade anyone.
        The notice stays until it is closed: warning level
        (GUI/NotificationManager.hpp:223 and :1053). Its wording follows the
        one Bambu's own plug-in shows (GUI/NetworkPluginDialog.cpp:146)."""
        self._update = (version, sha256)
        if self._update_offered or not is_newer(version, VERSION):
            return
        self._update_offered = True
        log("update: Studio Manager offers plugin %s; this is %s" % (version, VERSION))
        self._link_notice("A new version of the %s plug-in is available: %s. This one is %s." % (AGENT_NAME, version, VERSION),
                          "Update now", self._update_clicked)

    def _link_notice(self, text, label, clicked):
        """A notice that stays, with a link. OrcaSlicer calls the link's
        function on its window thread (plugin/host/PluginHostUi.cpp:648-668),
        so it only sets `clicked`; the timer thread acts on it (_act_on_clicks)."""
        log("notice shown: %r, with the link %r" % (text, label))

        def on_click():
            clicked.set()
            return True                             # closes the notice

        try:
            orca.host.ui.push_notification(orca.host.ui.NotificationLevel.WarningNotificationLevel, text, label, on_click)
        except Exception:
            log("ERROR: the notice could not be shown:\n" + traceback.format_exc())

    def _act_on_clicks(self):
        """On the timer thread, once a second: start what a clicked link asked
        for, each on a thread of its own, so the timer never waits."""
        if self._download_clicked.is_set():
            self._download_clicked.clear()
            threading.Thread(target=self._open_browser, args=(set_up_page(),), name="farm-browser", daemon=True).start()
        if self._update_clicked.is_set():
            self._update_clicked.clear()
            if not self._updating:                  # a second click while one update runs does nothing
                self._updating = True
                threading.Thread(target=self._update_now, name="farm-update", daemon=True).start()

    def _update_now(self):
        """On its own thread. Either the new file is in place and a box says
        so, or nothing on disk changed and a notice offers the download page."""
        version, sha256 = self._update
        try:
            self._replace_plugin_file(self._fetch_update(version, sha256))
        except Exception as error:
            log("update: NOT installed, nothing was changed: %s: %s" % (type(error).__name__, error))
            self._link_notice("%s could not install the update on this computer." % AGENT_NAME,
                              "Get it from Studio Manager", self._download_clicked)
            return
        finally:
            self._updating = False
        log("update: plugin %s is in place; OrcaSlicer loads it at its next start" % version)
        self._message("%s %s has been installed successfully. A restart is required to load the new plug-in: "
                      "close OrcaSlicer and open it again." % (AGENT_NAME, version), "info")

    def _fetch_update(self, version, sha256):
        """The offered plugin file's bytes, or ValueError saying which check
        failed. All of these must hold: Studio Manager gave a SHA-256 and the
        file has it; it is Python that compiles; its header carries the
        offered version and this plugin's name; and it names the same Studio
        Manager and sign-in port as this one, each exactly once, so it talks
        to the same server and asks OrcaSlicer for the same permissions."""
        if not isinstance(sha256, str) or not sha256:
            raise ValueError("Studio Manager gave no SHA-256 for the file")
        status, data = send("GET", "/plugin", self._token, headers={"Accept": "text/x-python"}, limit=UPDATE_BYTES_MAX + 1)
        if status != 200:
            raise ValueError("GET /plugin answered %r" % (status if status is not None else data))
        if len(data) > UPDATE_BYTES_MAX:
            raise ValueError("the file is over %d bytes" % UPDATE_BYTES_MAX)
        if hashlib.sha256(data).hexdigest() != sha256.lower():
            raise ValueError("the file's SHA-256 is not the one Studio Manager gave")
        try:
            source = data.decode("utf-8")
            compile(source, "the offered plugin", "exec")
        except (UnicodeDecodeError, SyntaxError, ValueError) as error:
            raise ValueError("the file is not Python that compiles: %s" % error)
        for what, pattern, wanted in (("version", r'#[ \t]*version[ \t]*=[ \t]*"([^"]*)"', version),
                                      ("name", r'#[ \t]*name[ \t]*=[ \t]*"([^"]*)"', AGENT_NAME),
                                      ("STUDIO_MANAGER", r'STUDIO_MANAGER[ \t]*=[ \t]*"([^"]*)"', STUDIO_MANAGER),
                                      ("SIGN_IN_PORT", r"SIGN_IN_PORT[ \t]*=[ \t]*(\d+)", str(SIGN_IN_PORT))):
            found = re.findall("^" + pattern, source, re.MULTILINE)
            if found != [wanted]:
                raise ValueError("its %s is %r, not %r" % (what, found, wanted))
        return data

    def _replace_plugin_file(self, data):
        """Write `data` to a file in the storage folder, then put it in place
        of this plugin's own file in one step. OrcaSlicer names the storage
        folder after the plugin file without ".py", and keeps the file at
        orca_plugins/<file name>/<file name> (plugin/PluginLoader.cpp:79-88)."""
        file_name = os.path.basename(self._storage) + ".py"
        target = os.path.join(os.path.dirname(os.path.dirname(self._storage)), file_name, file_name)
        if not os.path.isfile(target):
            raise OSError("the plugin file is not where it is expected")
        waiting = self._path(UPDATE_NAME)
        try:
            with open(waiting, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            for attempt in range(REPLACE_TRIES):
                try:
                    os.replace(waiting, target)
                    return
                except PermissionError:
                    if attempt == REPLACE_TRIES - 1:
                        raise
                    time.sleep(REPLACE_WAIT_SECONDS)
        finally:
            self._remove(UPDATE_NAME)

    # -- signing in through the browser, on the sync thread -------------------

    def _read_token(self):
        try:
            token = read_json(self._path(TOKEN_NAME)).get("access_token", "")
        except FileNotFoundError:
            return ""
        except Exception as error:
            log("sign-in: the stored token could not be read: %s" % type(error).__name__)
            return ""
        return token if isinstance(token, str) else ""

    def _keep_token(self, token):
        self._token = token
        try:
            # Made new each time, with mode 0600: only this account may read
            # it (the mode means nothing on Windows, where the profile folder
            # is already private). os.open is checked like open(): the "open"
            # event with no mode text counts as a write, which the plugin's
            # data folder allows (plugin/PluginAuditManager.cpp:1202-1208, :2191, :2225).
            self._remove(TOKEN_NAME)
            descriptor = os.open(self._path(TOKEN_NAME), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump({"access_token": token}, stream)
        except Exception as error:
            log("sign-in: the token could not be stored: %s: %s" % (type(error).__name__, error))

    def _forget_token(self):
        self._token = ""
        self._remove(TOKEN_NAME)

    def _browser_sign_in(self):
        """OAuth 2.0 for native apps (RFC 8252) with PKCE (RFC 7636), the flow
        studio-manager-module/routes/sign_in_pages.rb serves.

          1. Listen on 127.0.0.1:SIGN_IN_PORT, this computer only.
          2. Open sign_in_start() in the system browser. It is this listener.
          3. Its /sign-in answers 302 to Studio Manager's sign-in page with
             redirect_uri, a fresh state and the PKCE challenge.
          4. The member signs in in the browser. Studio Manager sends the
             browser to /callback with a one-time code and the state.
          5. /callback checks the state, trades code plus verifier for a token,
             answers a page that says nothing about who signed in, and the
             listener closes.

        Answers the new token, or "" when the sign-in did not finish.
        """
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":
                # No other program may bind the same port while this one listens.
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(("127.0.0.1", SIGN_IN_PORT))
            listener.listen(8)
            listener.settimeout(1.0)
        except OSError as error:
            listener.close()
            log("sign-in: STOPPED. Port %d on 127.0.0.1 could not be used: %s" % (SIGN_IN_PORT, error))
            self._message("%s cannot sign in: port %d on this computer is in use by another "
                          "program. Close that program and restart OrcaSlicer." % (AGENT_NAME, SIGN_IN_PORT), "warning")
            return ""
        self._token = ""
        state = secrets.token_urlsafe(24)                         # 32 characters of [A-Za-z0-9_-]
        verifier, challenge = pkce_pair()
        threading.Thread(target=self._open_browser, args=(sign_in_start(),), name="farm-browser", daemon=True).start()
        finished = False
        deadline = time.monotonic() + SIGN_IN_WAIT_SECONDS
        try:
            while not finished and not self._stop.is_set() and time.monotonic() < deadline:
                try:
                    connection, _address = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    finished = self._sign_in_request(connection, state, verifier, challenge)
                except Exception:
                    log("ERROR answering the browser:\n" + traceback.format_exc())
                finally:
                    connection.close()
        finally:
            listener.close()
        if not finished and not self._stop.is_set():
            log("sign-in: the browser did not come back within %d seconds" % SIGN_IN_WAIT_SECONDS)
            self._notify(AGENT_NAME + ": sign-in was not finished. Restart OrcaSlicer, or run \"%s\" "
                         "in the Plugins window, to try again." % RECONNECT_NAME)
        return self._token

    def _sign_in_request(self, connection, state, verifier, challenge):
        """Answer one request on the listener. True once the sign-in is over."""
        connection.settimeout(5.0)
        data = b""
        while b"\r\n\r\n" not in data and len(data) < REQUEST_BYTES_MAX:
            try:
                block = connection.recv(4096)
            except socket.timeout:
                break
            if not block:
                break
            data += block
        if not data:
            return False                    # a browser's spare connection, never used
        parts = data.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
        if len(parts) < 2 or parts[0] != "GET":
            http_answer(connection, 405)
            return False
        target = urllib.parse.urlsplit(parts[1])
        if target.path == "/sign-in":
            location = studio_manager("/print-farm/sign-in/") + "?" + urllib.parse.urlencode({
                "redirect_uri": sign_in_return(),
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            })
            http_answer(connection, 302, ["Location: " + location])
            return False
        if target.path != "/callback":
            http_answer(connection, 404)
            return False
        query = urllib.parse.parse_qs(target.query)
        code = query.get("code", [""])[0]
        returned_state = query.get("state", [""])[0]
        if not hmac.compare_digest(returned_state.encode("utf-8"), state.encode("utf-8")):
            log("sign-in: /callback came back with a state this sign-in did not send; ignored")
            http_answer(connection, 400, body=NOT_SIGNED_IN_PAGE)
            return False
        status, body, text = call_api("POST", "/token", payload={
            "code": code, "code_verifier": verifier, "redirect_uri": sign_in_return()})
        token = body.get("access_token") if (status == 200 and body is not None) else None
        if not isinstance(token, str) or not token:
            log("sign-in: POST /token answered %r %s" % (status, text[:300]))
            http_answer(connection, 200, body=NOT_SIGNED_IN_PAGE)
            refusal = body.get("message") if body is not None else None
            if isinstance(refusal, str) and refusal:
                self._message(refusal, "warning")                 # Studio Manager's words, unchanged
            else:
                self._notify(AGENT_NAME + ": could not reach Studio Manager at %s." % STUDIO_MANAGER)
            return True                     # the code is spent either way
        log("sign-in: signed in; POST /token answered with the fields %s" % sorted(body))
        self._keep_token(token)
        http_answer(connection, 200, body=SIGNED_IN_PAGE)
        self._notify(AGENT_NAME + ": signed in.")
        return True

    def _open_browser(self, address):
        """Open one of the three addresses in requested_permissions() in the system
        browser, never a window inside OrcaSlicer. On its own thread, so nothing
        waits for it. A matching "process" grant passes on any thread with no
        question (plugin/PluginAuditManager.cpp:1800-1835)."""
        try:
            if sys.platform == "win32":
                os.startfile(address)
            else:
                subprocess.Popen(browser_command(address)).wait(timeout=30)
        except Exception as error:
            log("browser: FAILED: %s: %s" % (type(error).__name__, error))

    # -- messages ---------------------------------------------------------------
    # Called from plugin threads only, once the main window exists
    # (_wait_for_presets): both wait for the window thread.

    def _notify(self, text):
        """A native notification on the plater (plugin/host/PluginHostUi.cpp:638-674,
        :792-806). Never says who is signed in; the plugin is never told."""
        log("notice shown: %r" % text)
        try:
            orca.host.ui.push_notification(orca.host.ui.NotificationLevel.RegularNotificationLevel, text)
        except Exception:
            log("ERROR: the notice could not be shown:\n" + traceback.format_exc())

    def _message(self, text, icon):
        """A native message box (plugin/host/PluginHostUi.cpp:346-353, :696)."""
        log("message box shown: %r" % text)
        try:
            orca.host.ui.message(text, buttons="ok", icon=icon)
        except Exception:
            log("ERROR: the message box could not be shown:\n" + traceback.format_exc())

    def _message_once(self, text, icon):
        """A message box, shown once per run whatever happens."""
        with self._lock:
            if text in self._shown_this_run:
                return
            self._shown_this_run.add(text)
        self._message(text, icon)

    # -- camera ---------------------------------------------------------------

    def _start_camera(self):
        """Listen on this computer only, on a port the system picks."""
        try:
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.bind(("127.0.0.1", 0))
            listener.listen(8)
            listener.settimeout(1.0)
            self._camera_socket = listener
            self._camera_port = listener.getsockname()[1]
            threading.Thread(target=self._camera_loop, args=(listener,), name="farm-camera", daemon=True).start()
        except Exception as error:
            self._camera_port = 0
            log("camera: LEFT OUT. The listener could not start: %s: %s" % (type(error).__name__, error))

    def _camera_loop(self, listener):
        """One picture per request, fetched from Studio Manager with the token
        for the printer last connected. A request whose Host is not exactly
        this listener's address is answered 404, so a web page cannot reach it
        through a name that resolves to 127.0.0.1 (DNS rebinding)."""
        own_host = b"host: 127.0.0.1:%d" % self._camera_port
        while not self._stop.is_set():
            try:
                connection, _address = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break                               # closed by on_unload
            try:
                connection.settimeout(2.0)
                request = connection.recv(4096)
                self._camera_requests += 1
                count = self._camera_requests
                with self._lock:
                    printer = self._printer(self._connected)
                status, picture = 404, b""
                lines = [line.strip().lower() for line in request.split(b"\r\n")[1:]]
                if own_host in lines and printer is not None and self._token:
                    status, picture = send("GET", printer_path(printer, "camera"), self._token,
                                           headers={"Accept": "image/jpeg"}, limit=CAMERA_BYTES_MAX, timeout=CAMERA_TIMEOUT)
                    if status == 404:
                        printer.no_camera_until = time.monotonic() + NO_CAMERA_SECONDS
                if status == 200 and picture:
                    connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n"
                                       b"Cache-Control: no-store\r\nConnection: close\r\n\r\n" % len(picture) + picture)
                else:
                    connection.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                # Five requests arrive a second, so only the first, the fifth, one a
                # minute and every failure are logged.
                if count in (1, 5) or count % 300 == 0 or status not in (200, 404):
                    log("camera: picture request %d for %s: %r" % (count, printer.name if printer else "no printer", status))
            except Exception as error:
                log("camera: a request failed: %s: %s" % (type(error).__name__, error))
            finally:
                connection.close()


# ---------------------------------------------------------------------------
# The Reconnect action. A "script" capability shows in OrcaSlicer's Plugins
# window with a way to run it (GUI/PluginsDialog.cpp:397 and :1413). The way
# back after a printer comes back locked, for example after the user signed out
# of it in the Device tab, which OrcaSlicer does without telling the plugin
# (GUI/SelectMachinePop.cpp:731-747). It also fetches Studio Manager's printer list at
# once, signing in first in the browser if no stored sign-in works.
# ---------------------------------------------------------------------------

_AGENTS = []    # the printer agent OrcaSlicer created from FarmAgent


class ReconnectPrinters(orca.script.ScriptPluginCapabilityBase):

    def get_name(self):
        return RECONNECT_NAME

    def execute(self):
        try:
            _AGENTS[-1].forget_unlocked()
            orca.host.ui.message(RECONNECT_TEXT, title=RECONNECT_NAME, buttons="ok", icon="info")
            return orca.ExecutionResult.success("The print farm printer list is being fetched; locked printers are set up again at the next start.")
        except Exception as error:
            log("ERROR in the Reconnect action:\n" + traceback.format_exc())
            return orca.ExecutionResult.failure(orca.PluginResult.RecoverableError, "Reconnect failed: %s" % error)


class SignOut(orca.script.ScriptPluginCapabilityBase):
    """Sign out, beside Reconnect in the Plugins window. OrcaSlicer's home page
    shows only its own two cloud sign-ins (GUI/GUI_App.cpp:5374-5390 and
    :5603-5625, Utils/NetworkAgentFactory.hpp:148-166), so a plugin cannot
    show its sign-in there. The answer comes as a notification."""

    def get_name(self):
        return SIGN_OUT_NAME

    def execute(self):
        if _AGENTS:
            threading.Thread(target=_AGENTS[-1].sign_out, name="farm-sign-out", daemon=True).start()
        return orca.ExecutionResult.success("Signing out of the print farm.")


# ---------------------------------------------------------------------------
# Registration. OrcaSlicer imports this file, creates the class marked with
# @orca.plugin and calls register_capabilities() (plugin/PythonPluginBridge.cpp:124).
# ---------------------------------------------------------------------------


@orca.plugin
class PrintFarm(orca.base):
    def register_capabilities(self):
        orca.request_permissions(**requested_permissions())      # PythonPluginBridge.cpp:564
        orca.register_capability(FarmAgent)    # PythonPluginBridge.cpp:541
        orca.register_capability(ReconnectPrinters)  # one call per capability class (:136)
        orca.register_capability(SignOut)
