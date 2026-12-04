"""Builds the one file a member downloads, for the tests.

The format is described in one place, ../install/README.md ("One file to
download"). Studio Manager builds the real files the same way, in Ruby:
studio-manager-module/lib/plugin_bundle.rb. This is a third, small copy of
that joining, so that the installers can be tested without Studio Manager. If
the format changes, all three change.
"""

import io
import os
import re
import zipfile

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = "print_farm.py"
SYSTEMS = {
    "windows": ("print-farm-setup.cmd", ["install/install-windows.cmd", "install/install-windows.ps1", PLUGIN], "::==== %s ===="),
    "linux": ("print-farm-setup.sh", ["install/install-unix.sh", PLUGIN], "#==== %s ===="),
}
MACOS_FILE, MACOS_ENTRY = "print-farm-setup.zip", "print-farm-setup.command"


def part(name):
    """One file of the plugin folder with LF line endings and a final newline."""
    with open(os.path.join(PLUGIN_DIR, name), "rb") as stream:
        text = re.sub(b"\r\n?", b"\n", stream.read())
    return text if text.endswith(b"\n") else text + b"\n"


def addressed(plugin, address):
    """The plugin with `address` as its Studio Manager."""
    lines = re.findall(rb"^STUDIO_MANAGER[ \t]*=.*$", plugin, re.M)
    assert len(lines) == 1, "the plugin file has %d STUDIO_MANAGER lines, not one" % len(lines)
    return plugin.replace(lines[0], b'STUDIO_MANAGER = "%s"' % address.encode("ascii"))


def plugin_section(system, address=None):
    """The plugin's bytes exactly as they sit in the file for `system`."""
    plugin = part(PLUGIN) if address is None else addressed(part(PLUGIN), address)
    return plugin.replace(b"\n", b"\r\n") if system == "windows" else plugin


def joined(system, address=None):
    """The installer and its sections as one file's bytes."""
    _file_name, names, marker = SYSTEMS[system]
    text = part(names[0])
    for name in names[1:]:
        text += (marker % os.path.basename(name)).encode("ascii") + b"\n"
        text += part(name) if name != PLUGIN else plugin_section("linux", address)
    return text.replace(b"\n", b"\r\n") if system == "windows" else text


def build(system, address=None):
    """(file name, bytes) of the download for "windows", "linux" or "macos"."""
    if system != "macos":
        return SYSTEMS[system][0], joined(system, address)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as bundle:
        entry = zipfile.ZipInfo(MACOS_ENTRY)
        entry.create_system = 3                     # Unix, so that the mode below is read
        entry.external_attr = 0o100755 << 16        # a regular file, mode 0755
        bundle.writestr(entry, joined("linux", address))
    return MACOS_FILE, archive.getvalue()
