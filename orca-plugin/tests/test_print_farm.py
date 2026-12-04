"""Tests of the plugin's own logic, with OrcaSlicer faked (fake_orca.py) and
Studio Manager's answers given by the test. Run every test in this folder from
the repository root:

    python -m unittest discover -s orca-plugin/tests -v

Standard library only, Python 3.9 or later. Nothing here starts OrcaSlicer,
opens a browser or uses the network. See fake_orca.py for what that means the
tests cannot show.
"""

import json
import os
import re
import stat
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from support import PLUGIN_DIR, PRINTERS, PluginTest, plugin


class SyncTest(PluginTest):

    def test_sync_calls_only_the_printer_list(self):
        self.agent._sync("test", may_sign_in=False)
        self.assertEqual(self.calls, [("GET", "/printers", "token")])
        self.assertEqual(sorted(printer.name for printer in self.agent._printers), ["Elm", "Larch", "Oak"])

    def test_a_403_clears_the_sign_in_and_starts_it_again(self):
        self.agent._sync("test", may_sign_in=False)
        self.answer = (403, {"error": "not_authenticated"}, "")
        sign_ins = []
        self.agent._browser_sign_in = lambda: sign_ins.append(1) or ""
        self.agent._sync("test", may_sign_in=True)
        self.assertEqual(self.agent._token, "")
        self.assertFalse(self.stored(plugin.TOKEN_NAME))
        self.assertFalse(self.stored(plugin.PRINTERS_NAME))
        self.assertEqual(self.agent._printers, [])
        self.assertEqual(sign_ins, [1])

    def test_no_answer_keeps_the_last_good_list(self):
        self.agent._sync("test", may_sign_in=False)
        self.answer = (None, None, "no answer")
        self.agent._sync("test", may_sign_in=False)
        self.assertEqual(len(self.agent._printers), 3)
        self.assertTrue(self.stored(plugin.PRINTERS_NAME))

    def test_the_kept_list_is_read_at_the_next_start(self):
        self.agent._sync("test", may_sign_in=False)
        with open(os.path.join(self.storage, plugin.PRINTERS_NAME), encoding="utf-8") as stream:
            self.assertEqual(json.load(stream)["printers"], PRINTERS)
        restarted = plugin.FarmAgent()
        restarted._storage, restarted._data_dir, restarted._resources = self.storage, self.data_dir, self.agent._resources
        restarted._apply_cached_list()
        self.assertEqual([(printer.name, printer.public_id, printer.model["id"]) for printer in restarted._printers],
                         [("Oak", "p1", "O1D"), ("Elm", "p2", "O1D"), ("Larch", "p3", "C13")])


class PresetTest(PluginTest):

    def test_the_bundle_holds_one_printer_preset_for_each_model(self):
        self.agent._sync("test", may_sign_in=False)
        bundle = os.path.join(self.data_dir, "user", "default", "_local", plugin.BUNDLE_ID)
        self.assertEqual(sorted(os.listdir(bundle)), ["bundle_metadata.json", "machine"])
        names = [plugin.FARM_PRESET % "H2D", plugin.FARM_PRESET % "X1E"]
        self.assertEqual(sorted(os.listdir(os.path.join(bundle, "machine"))), [name + ".json" for name in names])
        with open(os.path.join(bundle, "machine", names[0] + ".json"), encoding="utf-8") as stream:
            preset = json.load(stream)
        self.assertEqual(preset["inherits"], "Bambu Lab H2D 0.4 nozzle")
        self.assertEqual(preset["printer_agent"], plugin.AGENT_ID)
        self.assertNotIn("print_host", preset)

    def test_a_farm_preset_is_selected_the_first_time_only(self):
        self.agent._sync("test", may_sign_in=False)
        first = "_local/%s/%s" % (plugin.BUNDLE_ID, plugin.FARM_PRESET % "H2D")
        self.assertEqual(self.host.printers.selected, first)
        self.host.printers.selected = "Bambu Lab X1E 0.4 nozzle"
        self.agent._sync("test", may_sign_in=False)
        self.assertEqual(self.host.printers.selected, "Bambu Lab X1E 0.4 nozzle")

    def test_a_preset_whose_model_left_the_list_is_removed(self):
        self.agent._sync("test", may_sign_in=False)
        self.answer = (200, {"printers": PRINTERS[:2]}, "")
        self.agent._sync("test", may_sign_in=False)
        machine = os.path.join(self.data_dir, "user", "default", "_local", plugin.BUNDLE_ID, "machine")
        self.assertEqual(os.listdir(machine), [plugin.FARM_PRESET % "H2D" + ".json"])


class SignOutTest(PluginTest):

    def sign_out(self, status):
        seen = {}

        def answer(method, path, token=None, payload=None, limit=65536):
            seen.update(call=(method, path, token), token_in_memory=self.agent._token,
                        token_on_disk=self.stored(plugin.TOKEN_NAME))
            return status, None, ""

        with mock.patch.object(plugin, "call_api", answer):
            self.agent.sign_out()
        return seen

    def test_the_local_sign_in_goes_before_studio_manager_is_told(self):
        seen = self.sign_out(200)
        self.assertEqual(seen, {"call": ("DELETE", "/session", "token"), "token_in_memory": "", "token_on_disk": False})
        self.assertEqual(self.host.notices, [plugin.AGENT_NAME + ": signed out."])

    def test_a_token_already_revoked_counts_as_signed_out(self):
        self.sign_out(403)
        self.assertEqual(self.host.notices, [plugin.AGENT_NAME + ": signed out."])

    def test_the_notice_says_when_studio_manager_could_not_be_told(self):
        self.sign_out(None)
        self.assertEqual(len(self.host.notices), 1)
        self.assertIn("Studio Manager could not be told", self.host.notices[0])
        self.assertFalse(self.stored(plugin.TOKEN_NAME))

    def test_signing_out_twice_says_not_signed_in(self):
        self.sign_out(200)
        self.sign_out(200)
        self.assertEqual(self.host.notices[-1], plugin.AGENT_NAME + ": not signed in.")


class RefusalTest(PluginTest):
    SENTENCE = "You have no reservation on Oak right now."

    def refuse(self, reserve, cancel_fn=lambda: False):
        result = self.agent._refuse(self.SENTENCE, reserve, cancel_fn)
        self.finish_threads("farm-refusal")
        self.assertEqual(result, plugin.ERR_CANCELED)

    def test_an_ordinary_refusal_is_studio_managers_sentence_with_ok(self):
        self.refuse(False)
        self.assertEqual(self.host.messages, [(self.SENTENCE, "ok", "warning")])
        self.assertEqual(self.opened, [])

    def test_yes_opens_the_reservation_page(self):
        self.host.answer = "yes"
        self.refuse(True)
        self.assertEqual(self.host.messages, [(self.SENTENCE, "yes_no", "question")])
        self.assertEqual(self.opened, [plugin.reserve_page()])

    def test_no_and_a_closed_box_open_nothing(self):
        for answer in ("no", "cancel"):
            self.host.answer = answer
            self.refuse(True)
        self.assertEqual(self.opened, [])

    def test_yes_on_an_ordinary_refusal_opens_nothing(self):
        self.host.answer = "yes"
        self.refuse(False)
        self.assertEqual(self.opened, [])

    def test_a_late_yes_after_cancel_opens_nothing(self):
        release = threading.Event()
        self.host.answer = lambda text: release.wait(5) and "yes"
        result = self.agent._refuse(self.SENTENCE, True, lambda: True)     # Cancel is already pressed
        self.assertEqual(result, plugin.ERR_CANCELED)
        release.set()
        self.finish_threads("farm-refusal")
        self.assertEqual(len(self.host.messages), 1)
        self.assertEqual(self.opened, [])

    def test_a_box_that_cannot_be_shown_becomes_a_notice(self):
        def fail(text):
            raise RuntimeError("no window")
        self.host.answer = fail
        self.refuse(True)
        self.assertEqual(self.host.notices, [self.SENTENCE])
        self.assertEqual(self.opened, [])

    def test_a_refused_print_shows_the_sentence_and_ends_as_cancelled(self):
        self.agent._sync("test", may_sign_in=False)
        body = json.dumps({"error": "refused", "message": self.SENTENCE, "reserve": True}).encode("utf-8")
        self.agent._upload = lambda *arguments: ("answered", 403, body, True)
        self.host.answer = "no"
        result = self.agent.start_local_print(types.SimpleNamespace(dev_id="Oak"), None, None)
        self.finish_threads("farm-refusal")
        self.assertEqual(result, plugin.ERR_CANCELED)
        self.assertEqual(self.host.messages, [(self.SENTENCE, "yes_no", "question")])


class VersionTest(PluginTest):

    def notices_for(self, running, tested="2.5.1"):
        self.host.version = running
        self.host.notices.clear()
        self.agent._orca_version, self.agent._version_checked = None, False
        with mock.patch.object(plugin, "TESTED_ORCA_VERSION", tested):
            self.agent.get_agent_info()         # where the version is read
            self.agent._warn_if_newer()
        return self.host.notices

    def test_a_newer_orcaslicer_gets_one_notice_naming_both_versions(self):
        notices = self.notices_for("2.6.0")
        self.assertEqual(len(notices), 1)
        self.assertTrue(notices[0].startswith(plugin.AGENT_NAME + ": this OrcaSlicer (2.6.0) is newer"))
        self.assertIn("(2.5.1)", notices[0])

    def test_the_same_series_and_an_older_orcaslicer_get_none(self):
        for running in ("2.5.1", "2.5.2", "2.5.9-rc", "2.5.1-dev", "2.5.0", "2.4.9", "1.9.0"):
            self.assertEqual(self.notices_for(running), [], running)

    def test_parts_are_compared_as_numbers(self):
        self.assertEqual(len(self.notices_for("2.10.0", tested="2.9.0")), 1)
        self.assertEqual(self.notices_for("2.9.0", tested="2.10.0"), [])
        self.assertEqual(plugin.version_numbers("2.10.0-rc"), (2, 10))
        self.assertEqual(plugin.version_numbers("2.6"), (2, 6))

    def test_a_beta_of_a_newer_series_counts_as_newer(self):
        self.assertEqual(len(self.notices_for("2.6.0-beta")), 1)

    def test_a_version_that_cannot_be_read_or_understood_gets_none(self):
        for running in (None, "", "nightly", "v2", 7):
            self.assertEqual(self.notices_for(running), [], running)

    def test_the_version_is_read_once(self):
        self.notices_for("2.5.1")
        self.host.version = "9.0.0"
        self.agent.get_agent_info()
        self.assertEqual(self.agent._orca_version, "2.5.1")

    def test_a_failed_read_is_tried_again_and_the_notice_still_comes_once(self):
        self.assertEqual(self.notices_for(None), [])
        self.assertIsNone(self.agent._orca_version)
        self.host.version = "2.6.0"
        for _again in range(3):
            self.agent.get_agent_info()
            self.agent._warn_if_newer()
        self.assertEqual(len(self.host.notices), 1)

    def test_start_up_gives_the_notice_once_and_carries_on(self):
        self.host.version = "3.0.0"
        self.agent.get_agent_info()
        sync = self.agent._sync

        def sync_once(why, may_sign_in):        # one pass of the sync thread, then it ends
            sync(why, may_sign_in)
            self.agent._stop.set()
            self.agent._sync_wanted.set()

        self.agent._sync = sync_once
        self.agent._sync_thread()
        self.assertEqual(len([notice for notice in self.host.notices if "newer" in notice]), 1)
        self.assertEqual(len(self.agent._printers), 3)


class InstallerGrantTest(unittest.TestCase):
    """The installers approve the plugin's permissions in advance by writing
    the same texts the plugin asks for. These tests read the installers and
    fail when the two no longer agree, which would otherwise show only as a
    permission question in OrcaSlicer."""

    TEMP, UID = "/somewhere/tmp", 501

    @staticmethod
    def installer(name):
        with open(os.path.join(PLUGIN_DIR, "install", name), encoding="utf-8") as stream:
            return stream.read()

    def requested(self, platform):
        with mock.patch.object(sys, "platform", platform), \
                mock.patch.object(tempfile, "gettempdir", lambda: self.TEMP), \
                mock.patch.object(os, "getuid", lambda: self.UID, create=True):
            return plugin.requested_permissions()

    def test_the_plugin_asks_for_nothing_the_installers_do_not_know(self):
        requested = self.requested("linux")
        self.assertEqual(sorted(requested), ["fs_read", "network", "network_socket", "process", "threading"])
        self.assertIs(requested["threading"], True)
        self.assertEqual(requested["network"], [plugin.STUDIO_MANAGER])
        self.assertEqual(requested["network_socket"], ["127.0.0.1"])
        for name, socket_line, threading_line in (("install-unix.sh", '"network_socket": ["127.0.0.1"]', '"threading": true'),
                                                  ("install-windows.ps1", "network_socket = @('127.0.0.1')", "threading      = $true")):
            text = self.installer(name)
            self.assertIn(socket_line, text)
            self.assertIn(threading_line, text)

    def unix_grants(self, system):
        text = self.installer("install-unix.sh")
        opener = re.search(r'^  %s\)$.*?^    OPENER="([^"]+)"$' % system, text, re.M | re.S).group(1)
        values = {"$OPENER": opener, "$SIGN_IN_PORT": str(plugin.SIGN_IN_PORT),
                  "${STUDIO_MANAGER%/}": plugin.STUDIO_MANAGER.rstrip("/"),
                  "${TEMP_DIR%/}": self.TEMP, "$(id -u)": str(self.UID)}
        grants = {}
        for variable in ("SIGN_IN_GRANT", "RESERVE_GRANT", "SET_UP_GRANT", "READ_GRANT"):
            grant = re.search(r'^%s="(.*)"$' % variable, text, re.M).group(1)
            for placeholder, value in values.items():
                grant = grant.replace(placeholder, value)
            self.assertNotIn("$", grant, "install-unix.sh builds %s from something this test does not know" % variable)
            grants[variable] = grant
        self.assertIn('"process": [$(json_text "$SIGN_IN_GRANT"), $(json_text "$RESERVE_GRANT"), $(json_text "$SET_UP_GRANT")]', text)
        self.assertIn('"fs_read": [$(json_text "$READ_GRANT")]', text)
        return grants

    def check_unix(self, system, platform):
        grants, requested = self.unix_grants(system), self.requested(platform)
        self.assertEqual([grants["SIGN_IN_GRANT"], grants["RESERVE_GRANT"], grants["SET_UP_GRANT"]], requested["process"])
        self.assertEqual([grants["READ_GRANT"]], requested["fs_read"])

    def test_the_macos_installer_grants_what_the_plugin_asks_for(self):
        self.check_unix("Darwin", "darwin")

    def test_the_linux_installer_grants_what_the_plugin_asks_for(self):
        self.check_unix("Linux", "linux")

    def test_the_windows_installer_grants_what_the_plugin_asks_for(self):
        text = self.installer("install-windows.ps1")
        sign_in, reserve, set_up = re.search(
            r"""^\$ProcessGrants = @\("([^"]+)", \(\$StudioManager\.TrimEnd\('/'\) \+ '([^']+)'\), """
            r"""\(\$StudioManager\.TrimEnd\('/'\) \+ '([^']+)'\)\)$""", text, re.M).groups()
        read = re.search(r"""^\$ReadGrant = \(Get-PythonTempDir\)\.Replace\('\\', '/'\) \+ '([^']+)'$""", text, re.M).group(1)
        self.assertIn("process        = $ProcessGrants", text)
        self.assertIn("fs_read        = @($ReadGrant)", text)
        requested = self.requested("win32")
        self.assertEqual([sign_in.replace("$SignInPort", str(plugin.SIGN_IN_PORT)),
                          plugin.STUDIO_MANAGER.rstrip("/") + reserve,
                          plugin.STUDIO_MANAGER.rstrip("/") + set_up], requested["process"])
        self.assertEqual([self.TEMP + read], requested["fs_read"])

    def test_the_header_and_the_constants_give_one_name_and_version(self):
        with open(os.path.join(PLUGIN_DIR, "print_farm.py"), encoding="utf-8") as stream:
            source = stream.read()
        self.assertEqual(re.search(r'^# name = "([^"]+)"$', source, re.M).group(1), plugin.AGENT_NAME)
        self.assertEqual(re.search(r'^# version = "([^"]+)"$', source, re.M).group(1), plugin.VERSION)


class LogTest(PluginTest):
    """What reaches the log file: no folder that names the account, no file
    names of the member's, and no line repeated at every poll."""

    def written(self, home, lines):
        log = plugin._Log()
        log.hide(home, "<home>")
        path = os.path.join(self.data_dir, "a_log.txt")
        log.open(path)
        for line in lines:
            log.write(line)
        log._file.close()
        with open(path, encoding="utf-8") as stream:
            return stream.read()

    def test_a_windows_home_folder_is_hidden_in_every_spelling(self):
        home = "C:\\Users\\jdoe2"
        text = self.written(home, [
            'Traceback (most recent call last):\n  File "C:\\Users\\jdoe2\\AppData\\Roaming\\OrcaSlicer\\x.py", line 1',
            "OSError: [Errno 13] Permission denied: %r" % (home + "\\AppData\\file.json"),      # repr doubles the slashes
            "FileNotFoundError: C:/Users/jdoe2/AppData/Local/Temp/orcaslicer_model/a.3mf"])
        self.assertNotIn("jdoe2", text)
        self.assertEqual(text.count("<home>"), 3)

    def test_a_unix_home_folder_is_hidden(self):
        text = self.written("/home/jdoe2", ["PermissionError: [Errno 13] Permission denied: '/home/jdoe2/.var/app/x/token'"])
        self.assertNotIn("jdoe2", text)
        self.assertIn("'<home>/.var/app/x/token'", text)

    def test_the_data_folder_is_hidden_before_the_home_folder_it_is_in(self):
        log = plugin._Log()
        log.hide("/home/jdoe2", "<home>")
        log.hide("/home/jdoe2/.config/OrcaSlicer", "<OrcaSlicer folder>")
        self.assertEqual(log._clean("open /home/jdoe2/.config/OrcaSlicer/user and /home/jdoe2/Desktop"),
                         "open <OrcaSlicer folder>/user and <home>/Desktop")

    def test_lines_written_before_the_file_is_open_are_cleaned_too(self):
        log = plugin._Log()
        log.hide("/home/jdoe2", "<home>")
        log.write("early: /home/jdoe2/x")
        path = os.path.join(self.data_dir, "a_log.txt")
        log.open(path)
        log._file.close()
        with open(path, encoding="utf-8") as stream:
            self.assertNotIn("jdoe2", stream.read())

    def test_a_log_over_the_limit_is_kept_as_one_old_copy(self):
        path = os.path.join(self.data_dir, "a_log.txt")
        for round_number, content in enumerate(("first run " * 5, "second run " * 5)):
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(content)
            log = plugin._Log()
            with mock.patch.object(plugin, "LOG_BYTES_MAX", 20):
                log.open(path)
            log.write("a new line")
            log._file.close()
            with open(path + ".old", encoding="utf-8") as stream:
                self.assertEqual(stream.read(), content, round_number)
            with open(path, encoding="utf-8") as stream:
                self.assertTrue(stream.read().endswith("a new line\n"))
        self.assertEqual(sorted(name for name in os.listdir(self.data_dir) if name.startswith("a_log")),
                         ["a_log.txt", "a_log.txt.old"])

    def test_a_small_log_is_carried_on(self):
        path = os.path.join(self.data_dir, "a_log.txt")
        with open(path, "w", encoding="utf-8") as stream:
            stream.write("kept\n")
        log = plugin._Log()
        log.open(path)
        log._file.close()
        self.assertFalse(os.path.exists(path + ".old"))

    def test_sending_a_print_logs_no_file_or_project_name(self):
        self.agent._sync("test", may_sign_in=False)
        sliced = os.path.join(self.data_dir, "Secret Thesis Bracket.gcode.3mf")
        with open(sliced, "wb") as stream:
            stream.write(b"x" * 1000)
        params = types.SimpleNamespace(ams_mapping="[0]", plate_index=1, task_use_ams=True, task_bed_leveling=True,
                                       task_flow_cali=False, task_record_timelapse=False,
                                       project_name="Secret Thesis Bracket", filename=sliced)
        sent = []

        def send(method, path, token, data=None, headers=None, limit=65536, timeout=15):
            sent.append(b"".join(data))
            return 200, b"{}"

        with mock.patch.object(plugin, "send", send):
            outcome = self.agent._upload(self.agent._printers[0], params, {}, lambda *a: None, lambda: False)
        self.assertEqual(outcome[:2], ("answered", 200))
        self.assertIn(b'filename="Secret Thesis Bracket.gcode.3mf"', sent[0])     # Studio Manager is told the name
        self.assertTrue(any("1000 bytes" in line for line in self.log))
        self.assertFalse(any("Secret" in line or "Thesis" in line for line in self.log), self.log)

    def test_a_status_that_keeps_failing_is_logged_once_and_once_when_it_works_again(self):
        self.agent._sync("test", may_sign_in=False)
        answers = [(None, None, "no answer")] * 3 + [(200, {"printers": []}, "")] * 2 + [(None, None, "no answer")]

        def call_api(method, path, token=None, payload=None, limit=65536):
            answer = answers.pop(0)
            if not answers:
                self.agent._stop.set()
            self.agent._status_wanted.set()         # the next poll at once
            return answer

        with mock.patch.object(plugin, "call_api", call_api):
            self.agent._status_thread()
        lines = [line for line in self.log if line.startswith("status: GET /status")]
        self.assertEqual(len(lines), 3, lines)
        self.assertIn("works again", lines[1])

    def test_a_status_entry_that_cannot_be_read_is_logged_once(self):
        self.agent._sync("test", may_sign_in=False)
        printer = self.agent._printers[0]
        printer.report = {"online": True}
        self.agent._callbacks["local_message"] = lambda name, text: None
        with mock.patch.object(plugin.FarmPrinter, "status", side_effect=TypeError("bad entry")):
            for _poll in range(4):
                self.agent._push(printer)
        self.assertEqual(len([line for line in self.log if "ERROR turning the status" in line]), 1)

    def test_the_first_status_logged_in_full_leaves_out_the_jobs_name(self):
        self.agent._sync("test", may_sign_in=False)
        printer = self.agent._printers[0]
        printer.report = {"online": True, "mine": True, "job_name": "Secret Thesis Bracket", "state": "RUNNING"}
        pushed = []
        self.agent._callbacks["local_message"] = lambda name, text: pushed.append(text)
        self.agent._push(printer)
        self.assertIn("Secret Thesis Bracket", pushed[0])           # OrcaSlicer is given it
        self.assertFalse(any("Secret" in line for line in self.log), self.log)


class TokenTest(PluginTest):

    def test_the_token_file_is_for_this_account_only(self):
        path = os.path.join(self.storage, plugin.TOKEN_NAME)
        self.assertEqual(self.agent._read_token(), "token")
        if os.name == "posix":                      # the mode means nothing on Windows
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_a_token_file_left_readable_by_others_is_made_private_when_rewritten(self):
        path = os.path.join(self.storage, plugin.TOKEN_NAME)
        os.chmod(path, 0o644)
        self.agent._keep_token("another")
        self.assertEqual(self.agent._read_token(), "another")
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


class PlainHttpTest(PluginTest):
    """The token is never sent over plain http to another computer."""

    def test_which_addresses_are_safe(self):
        for address in ("https://studio.example.edu", "http://localhost:9393", "http://127.0.0.1:9393", "http://[::1]:9393"):
            self.assertTrue(plugin.address_is_safe(address), address)
        for address in ("http://studio.example.edu", "http://10.0.0.5:9393", "ftp://localhost", "studio.example.edu"):
            self.assertFalse(plugin.address_is_safe(address), address)

    def test_nothing_is_sent_and_one_notice_says_so(self):
        opened = []
        with mock.patch.object(plugin, "STUDIO_MANAGER", "http://studio.example.edu"), \
                mock.patch.object(plugin._OPENER, "open", lambda *a, **k: opened.append(a)):
            status, reason = plugin.send("GET", "/printers", "token")
            sign_ins = []
            self.agent._browser_sign_in = lambda: sign_ins.append(1) or ""
            self.agent._sync_thread()
        self.assertIsNone(status)
        self.assertIn("plain http", reason)
        self.assertEqual((opened, sign_ins, self.calls), ([], [], []))
        self.assertEqual(len(self.host.notices), 1)
        self.assertIn("cannot reach Studio Manager safely", self.host.notices[0])
        self.assertEqual(len([line for line in self.log if line.startswith("STOPPED")]), 1)


class SignOutRaceTest(PluginTest):
    """A request sent with the token just before sign-out can come back 403
    just after. That must not open the browser sign-in."""

    def poll_status_once(self, sign_out_meanwhile):
        self.agent._sync("test", may_sign_in=False)
        self.agent._sync_wanted.clear()

        def call_api(method, path, token=None, payload=None, limit=65536):
            if sign_out_meanwhile:
                self.agent._signed_out("signed out")
            self.agent._stop.set()
            self.agent._status_wanted.set()
            return 403, {"error": "not_authenticated"}, ""

        with mock.patch.object(plugin, "call_api", call_api):
            self.agent._status_thread()
        return self.agent._sync_wanted.is_set()

    def test_a_late_403_for_status_after_sign_out_asks_for_no_sign_in(self):
        self.assertFalse(self.poll_status_once(sign_out_meanwhile=True))

    def test_a_403_for_status_while_signed_in_asks_for_the_sign_in(self):
        self.assertTrue(self.poll_status_once(sign_out_meanwhile=False))

    def test_a_late_403_for_a_control_after_sign_out_asks_for_no_sign_in(self):
        self.agent._sync("test", may_sign_in=False)
        self.agent._sync_wanted.clear()
        printer = self.agent._printers[0]

        def call_api(method, path, token=None, payload=None, limit=65536):
            self.agent._signed_out("signed out")
            return 403, {"error": "not_authenticated"}, ""

        with mock.patch.object(plugin, "call_api", call_api):
            self.agent._control(printer, "pause")
        self.assertFalse(self.agent._sync_wanted.is_set())

    def test_a_late_403_for_the_printer_list_after_sign_out_opens_no_browser(self):
        sign_ins = []
        self.agent._browser_sign_in = lambda: sign_ins.append(1) or ""

        def call_api(method, path, token=None, payload=None, limit=65536):
            self.agent._signed_out("signed out")
            return 403, {"error": "not_authenticated"}, ""

        with mock.patch.object(plugin, "call_api", call_api):
            self.agent._sync("test", may_sign_in=True)
        self.assertEqual(sign_ins, [])

    def test_a_late_403_for_a_print_after_sign_out_asks_for_no_sign_in(self):
        self.agent._sync("test", may_sign_in=False)
        self.agent._sync_wanted.clear()
        body = json.dumps({"error": "not_authenticated"}).encode("utf-8")

        def upload(*arguments):
            self.agent._signed_out("signed out")
            return "answered", 403, body, True

        self.agent._upload = upload
        result = self.agent.start_local_print(types.SimpleNamespace(dev_id="Oak"), None, None)
        self.assertEqual(result, plugin.ERR_CANCELED)
        self.assertFalse(self.agent._sync_wanted.is_set())


if __name__ == "__main__":
    unittest.main()
