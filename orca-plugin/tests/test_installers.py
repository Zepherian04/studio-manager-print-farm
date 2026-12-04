"""Runs the installers for real against a made-up OrcaSlicer settings folder,
from the repository and as the one downloaded file (bundle.py), and checks
what they leave behind.

The Windows installer runs only on Windows (it needs cmd.exe and PowerShell).
The macOS and Linux one runs only on Linux, with the programs it asks about
faked: `flatpak` and `pgrep`, and `uname` to make it take its macOS branch.
The macOS installer has never been run on a Mac; these tests do not change
that. No real OrcaSlicer folder is read or written.
"""

import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

from support import PLUGIN_DIR, plugin
import bundle

ADDRESS = "https://studio.example.edu"
SETTINGS = {"app": {"use_printer_agents": False, "version": "2.5.1"}, "models": [{"model": "Any", "vendor": "BBL"}]}


class BundleFormatTest(unittest.TestCase):
    """The parts the format's rules depend on (../install/README.md)."""

    def test_each_installer_ends_with_an_exit_before_anything_added(self):
        self.assertTrue(bundle.part("install/install-windows.cmd").rstrip().endswith(b"exit /b"))
        self.assertTrue(bundle.part("install/install-unix.sh").rstrip().endswith(b"exit 0"))

    def test_no_line_of_any_part_is_a_marker(self):
        markers = {b"::==== install-windows.ps1 ====", b"::==== print_farm.py ====", b"#==== print_farm.py ===="}
        for name in ("install/install-windows.cmd", "install/install-windows.ps1", "install/install-unix.sh", bundle.PLUGIN):
            self.assertFalse(markers & set(bundle.part(name).split(b"\n")), name)

    def test_the_windows_parts_are_ascii(self):
        for name in ("install/install-windows.cmd", "install/install-windows.ps1"):
            bundle.part(name).decode("ascii")

    def test_the_windows_file_is_crlf_and_the_linux_file_lf_throughout(self):
        windows, linux = bundle.build("windows")[1], bundle.build("linux")[1]
        self.assertEqual(windows.count(b"\n"), windows.count(b"\r\n"))
        self.assertNotIn(b"\r", linux)
        self.assertTrue(windows.endswith(bundle.plugin_section("windows")))
        self.assertTrue(linux.endswith(bundle.plugin_section("linux")))

    def test_the_macos_file_is_a_zip_of_the_linux_file_marked_executable(self):
        name, data = bundle.build("macos")
        self.assertEqual(name, "print-farm-setup.zip")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            (entry,) = archive.infolist()
            self.assertEqual(entry.filename, "print-farm-setup.command")
            self.assertEqual(stat.S_IMODE(entry.external_attr >> 16), 0o755)
            self.assertEqual(archive.read(entry), bundle.build("linux")[1])

    def test_the_plugin_compiles_with_either_line_ending_and_another_address(self):
        for system in ("windows", "linux"):
            compile(bundle.plugin_section(system, ADDRESS).decode("utf-8"), "plugin", "exec")


class InstallerRun:
    """Shared by the two systems' tests: one settings folder, and the checks
    of what an install and an uninstall leave. Subclasses say how to run the
    installer (`run`) and what the plugin asks for there (`requested`)."""

    plugin_bytes_system = "linux"

    def make_folders(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = os.path.join(folder.name, "a folder with spaces")
        os.makedirs(self.work)
        return folder.name

    def write_settings(self, data_dir, checksum):
        os.makedirs(data_dir)
        text = json.dumps(SETTINGS, indent="\t")
        if checksum:
            text = (text + "\n# MD5 checksum " + hashlib.md5(text.encode("utf-8")).hexdigest().upper() + "\n").replace("\n", "\r\n")
        with open(os.path.join(data_dir, "OrcaSlicer.conf"), "w", encoding="utf-8", newline="") as stream:
            stream.write(text)

    def path(self, *parts):
        return os.path.join(self.data_dir, *parts)

    @staticmethod
    def as_checked_out():
        """The plugin file's bytes in this checkout, whatever its line endings."""
        with open(os.path.join(PLUGIN_DIR, "print_farm.py"), "rb") as stream:
            return stream.read()

    def read(self, *parts):
        with open(self.path(*parts), "rb") as stream:
            return stream.read()

    def settings(self):
        text = self.read("OrcaSlicer.conf").decode("utf-8").replace("\r\n", "\n")
        return text[:text.rindex("}") + 1], text[text.rindex("}") + 1:]

    def check_installed(self, address, plugin_bytes):
        self.assertEqual(self.read("orca_plugins", "print_farm.py", "print_farm.py"), plugin_bytes)
        state = json.loads(self.read("orca_plugins", "print_farm.py", ".install_state.json"))
        self.assertEqual((state["plugin_name"], state["installed_version"], state["enabled"]), (plugin.AGENT_NAME, plugin.VERSION, True))
        requested = self.requested(address)
        granted = state["permissions"]
        self.assertEqual(granted["process"], requested["process"])
        self.assertEqual(granted["fs_read"], requested["fs_read"])
        self.assertEqual(granted["network_socket"], requested["network_socket"])
        scheme, rest = address.split("://")
        self.assertEqual(granted["network_http"], [scheme + "://" + rest.split(":")[0].split("/")[0]])
        self.assertIs(granted["threading"], True)
        self.assertEqual((granted["fs_readwrite"], granted["events"], granted["full_access"]), ([], [], False))
        body, _tail = self.settings()
        self.assertIs(json.loads(body)["app"]["use_printer_agents"], True)
        backup = json.loads(self.read("OrcaSlicer.conf.before-print-farm").decode("utf-8").split("# MD5")[0])
        self.assertIs(backup["app"]["use_printer_agents"], False)

    def install_twice_then_uninstall(self, started_from, address, plugin_bytes):
        result = self.run_installer(started_from, [self.yes])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Install %s %s into OrcaSlicer" % (plugin.AGENT_NAME, plugin.VERSION), result.stdout)
        self.assertIn(address.split("://")[1].split(":")[0], result.stdout)
        self.check_installed(address, plugin_bytes)

        token = self.path("orca_plugins", "plugin_data", "print_farm", "sign_in_token.txt")
        os.makedirs(os.path.dirname(token))
        with open(token, "w", encoding="utf-8") as stream:
            stream.write('{"access_token": "kept"}')
        result = self.run_installer(started_from, [self.yes])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.check_installed(address, plugin_bytes)
        with open(token, encoding="utf-8") as stream:
            self.assertIn("kept", stream.read())            # an update keeps the sign-in

        result = self.run_installer(started_from, [self.uninstall])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(sorted(os.listdir(self.path("orca_plugins"))), ["plugin_data"])
        self.assertEqual(os.listdir(self.path("orca_plugins", "plugin_data")), [])
        self.assertEqual(sorted(os.listdir(self.data_dir)), ["OrcaSlicer.conf", "orca_plugins"])     # the backup is gone
        self.assertEqual(os.listdir(self.work if started_from != self.repository else self.work), self.left_in_work)

    def write_download(self, system, address):
        name, data = bundle.build(system, address)
        target = os.path.join(self.work, name)
        with open(target, "wb") as stream:
            stream.write(data)
        self.left_in_work = [name]
        return target


@unittest.skipUnless(os.name == "nt", "the Windows installer needs Windows")
class WindowsInstallerTest(InstallerRun, unittest.TestCase):
    yes, uninstall = "-Yes", "-Uninstall"
    repository = os.path.join(PLUGIN_DIR, "install", "install-windows.cmd")

    def setUp(self):
        self.data_dir = os.path.join(self.make_folders(), "data folder")
        self.write_settings(self.data_dir, checksum=True)
        self.left_in_work = []

    def run_installer(self, started_from, options):
        before = set(os.listdir(tempfile.gettempdir()))
        # Started by its own path, as a double-click does. (Through "cmd /c", the
        # spaces in the two paths would need cmd's own quoting rules.)
        result = subprocess.run([started_from] + options + ["-DataDir", self.data_dir],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)
        if "Close OrcaSlicer first" in result.stdout:
            self.skipTest("OrcaSlicer is open on this computer, and the installer rightly refuses")
        left = [name for name in set(os.listdir(tempfile.gettempdir())) - before if name.startswith("print-farm-setup-")]
        self.assertEqual(left, [], "the temporary copy of the script was not deleted")
        return result

    def requested(self, address):
        with mock.patch.object(plugin, "STUDIO_MANAGER", address):
            return plugin.requested_permissions()

    def check_installed(self, address, plugin_bytes):
        super().check_installed(address, plugin_bytes)
        body, tail = self.settings()
        self.assertEqual(tail.strip(), "# MD5 checksum " + hashlib.md5(body.encode("utf-8")).hexdigest().upper())

    def test_from_the_repository(self):
        self.install_twice_then_uninstall(self.repository, plugin.STUDIO_MANAGER, self.as_checked_out())

    def test_as_the_downloaded_file(self):
        download = self.write_download("windows", None)
        self.install_twice_then_uninstall(download, plugin.STUDIO_MANAGER, bundle.plugin_section("windows"))

    def test_the_downloaded_file_carries_its_sites_address_into_the_grants(self):
        download = self.write_download("windows", ADDRESS)
        self.install_twice_then_uninstall(download, ADDRESS, bundle.plugin_section("windows", ADDRESS))


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("bash"), "the macOS and Linux installer is run on Linux")
class UnixInstallerTest(InstallerRun, unittest.TestCase):
    yes, uninstall = "--yes", "--uninstall"
    repository = os.path.join(PLUGIN_DIR, "install", "install-unix.sh")
    macos_wrapper = os.path.join(PLUGIN_DIR, "install", "install-macos.command")

    def set_up(self, macos):
        """A home folder, and a folder of stand-ins put first on PATH."""
        self.macos = macos
        top = self.make_folders()
        self.home = os.path.join(top, "home of a member")
        self.temp = os.path.join(top, "T")
        os.makedirs(self.temp)
        self.data_dir = os.path.join(self.home, *(("Library", "Application Support", "OrcaSlicer") if macos else
                                                  (".var", "app", "com.orcaslicer.OrcaSlicer", "config", "OrcaSlicer")))
        self.write_settings(self.data_dir, checksum=False)
        os.chmod(self.path("OrcaSlicer.conf"), 0o600)
        self.fakes = os.path.join(top, "fakes")
        os.makedirs(self.fakes)
        stand_ins = {"pgrep": "exit 1\n",                                       # OrcaSlicer is not running
                     "flatpak": 'case "$1" in info) exit 0 ;; run) shift 3; exec python3 "$@" ;; esac\n'}
        if macos:
            stand_ins["uname"] = "echo Darwin\n"
        for name, body in stand_ins.items():
            with open(os.path.join(self.fakes, name), "w", encoding="utf-8") as stream:
                stream.write("#!/bin/bash\n" + body)
            os.chmod(os.path.join(self.fakes, name), 0o755)
        self.left_in_work = []

    def run_installer(self, started_from, options):
        command = [started_from] if os.access(started_from, os.X_OK) and self.macos else ["bash", started_from]
        environment = dict(os.environ, HOME=self.home, PATH=self.fakes + os.pathsep + os.environ["PATH"], TMPDIR=self.temp + "/")
        return subprocess.run(command + options, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=120, env=environment)

    def requested(self, address):
        with mock.patch.object(plugin, "STUDIO_MANAGER", address), \
                mock.patch.object(sys, "platform", "darwin" if self.macos else "linux"), \
                mock.patch.object(tempfile, "gettempdir", lambda: self.temp):
            return plugin.requested_permissions()

    def check_installed(self, address, plugin_bytes):
        super().check_installed(address, plugin_bytes)
        self.assertEqual(stat.S_IMODE(os.stat(self.path("OrcaSlicer.conf")).st_mode), 0o600)     # its mode is kept
        self.assertEqual(os.listdir(self.temp), [], "the temporary copy of the plugin was not deleted")

    def test_linux_from_the_repository(self):
        self.set_up(macos=False)
        self.install_twice_then_uninstall(self.repository, plugin.STUDIO_MANAGER, self.as_checked_out())

    def test_linux_as_the_downloaded_file(self):
        self.set_up(macos=False)
        download = self.write_download("linux", None)
        self.install_twice_then_uninstall(download, plugin.STUDIO_MANAGER, bundle.plugin_section("linux"))

    def test_linux_download_carries_its_sites_address_into_the_grants(self):
        self.set_up(macos=False)
        download = self.write_download("linux", ADDRESS)
        self.install_twice_then_uninstall(download, ADDRESS, bundle.plugin_section("linux", ADDRESS))

    def test_macos_from_the_repository(self):
        self.set_up(macos=True)
        self.install_twice_then_uninstall(self.macos_wrapper if os.access(self.macos_wrapper, os.X_OK) else self.repository,
                                          plugin.STUDIO_MANAGER, self.as_checked_out())

    def test_macos_as_the_downloaded_command_file(self):
        """Unpacked from the ZIP and started by its own path, as Terminal does."""
        self.set_up(macos=True)
        archive_path = self.write_download("macos", ADDRESS)
        with zipfile.ZipFile(archive_path) as archive:
            (entry,) = archive.infolist()
            download = archive.extract(entry, self.work)
            os.chmod(download, stat.S_IMODE(entry.external_attr >> 16))
        os.remove(archive_path)
        self.left_in_work = [entry.filename]
        self.install_twice_then_uninstall(download, ADDRESS, bundle.plugin_section("linux", ADDRESS))

    def test_it_refuses_while_orcaslicer_is_open(self):
        self.set_up(macos=False)
        with open(os.path.join(self.fakes, "pgrep"), "w", encoding="utf-8") as stream:
            stream.write("#!/bin/bash\nexit 0\n")
        result = self.run_installer(self.write_download("linux", None), [self.yes])
        self.assertEqual(result.returncode, 1)
        self.assertIn("Close OrcaSlicer first", result.stdout)
        self.assertFalse(os.path.exists(self.path("orca_plugins")))


if __name__ == "__main__":
    unittest.main()
