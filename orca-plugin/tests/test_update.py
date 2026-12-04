"""Tests of the plugin updating itself in place: the notice, the checks on the
offered file, and the one step that changes the plugin file.

OrcaSlicer is faked (fake_orca.py), and so is Studio Manager: the test says
what GET /printers and GET /plugin answer. Whether a real OrcaSlicer lets a
plugin replace its own file is not shown here.
"""

import hashlib
import os
import threading
import unittest
from unittest import mock

from support import PLUGIN_DIR, PRINTERS, PluginTest, plugin

OFFERED = "9.9.9"


def offered_file(version=OFFERED):
    """The plugin file as a server offering `version` would hand it out."""
    with open(os.path.join(PLUGIN_DIR, "print_farm.py"), "rb") as stream:
        source = stream.read().replace(b"\r\n", b"\n")
    header = b'# version = "%s"' % plugin.VERSION.encode("ascii")
    assert source.count(header) == 1
    return source.replace(header, b'# version = "%s"' % version.encode("ascii"))


class UpdateTest(PluginTest):

    def setUp(self):
        super().setUp()
        self.plugin_file = os.path.join(self.data_dir, "orca_plugins", "print_farm.py", "print_farm.py")
        os.makedirs(os.path.dirname(self.plugin_file))
        with open(self.plugin_file, "wb") as stream:
            stream.write(b"the plugin as installed\n")
        self.file = offered_file()
        self.download = (200, self.file)        # what GET /plugin answers
        self.downloads = []
        patcher = mock.patch.object(plugin, "send", self._send)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.offer(OFFERED, hashlib.sha256(self.file).hexdigest())

    def _send(self, method, path, token, data=None, headers=None, limit=65536, timeout=15):
        self.downloads.append((method, path, token))
        status, body = self.download
        return status, body[:limit] if isinstance(body, bytes) else body

    def offer(self, version, sha256):
        answer = {"printers": PRINTERS}
        if version is not None:
            answer["plugin_version"] = version
        if sha256 is not None:
            answer["plugin_sha256"] = sha256
        self.answer = (200, answer, "")

    def installed(self):
        with open(self.plugin_file, "rb") as stream:
            return stream.read()

    def click(self, label):
        """Click the newest notice's link, let the timer thread act on it, and
        wait for what it started."""
        text, found, on_click = self.host.links[-1]
        self.assertEqual(found, label)
        self.assertIs(on_click(), True)
        self.agent._act_on_clicks()
        for name in ("farm-update", "farm-browser"):
            self.finish_threads(name)
        return text

    def update(self):
        self.agent._sync("test", may_sign_in=False)
        return self.click("Update now")

    def assert_nothing_changed_and_the_download_page_is_offered(self):
        self.assertEqual(self.installed(), b"the plugin as installed\n")
        self.assertFalse(self.stored(plugin.UPDATE_NAME))
        self.assertEqual(self.host.messages, [])
        text, label, _on_click = self.host.links[-1]
        self.assertEqual((text, label), (plugin.AGENT_NAME + " could not install the update on this computer.",
                                         "Get it from Studio Manager"))
        self.assertEqual(self.opened, [])
        self.click("Get it from Studio Manager")
        self.assertEqual(self.opened, [plugin.set_up_page()])
        self.assertFalse(self.agent._updating)

    # -- the notice ---------------------------------------------------------

    def test_the_same_version_says_nothing(self):
        self.offer(plugin.VERSION, "0" * 64)
        self.agent._sync("test", may_sign_in=False)
        self.assertEqual(self.host.links, [])

    def test_no_version_from_studio_manager_says_nothing(self):
        self.offer(None, None)
        self.agent._sync("test", may_sign_in=False)
        self.assertEqual(self.host.links, [])

    def test_another_version_gives_one_notice_a_start_not_one_a_poll(self):
        for _poll in range(3):
            self.agent._sync("test", may_sign_in=False)
        self.assertEqual(len(self.host.links), 1)
        text, label, _on_click = self.host.links[0]
        self.assertEqual(label, "Update now")
        self.assertEqual(text, "A new version of the %s plug-in is available: %s. This one is %s."
                         % (plugin.AGENT_NAME, OFFERED, plugin.VERSION))
        self.assertEqual(self.downloads, [])            # nothing is fetched until the member asks

    def test_an_older_or_unreadable_version_is_not_offered(self):
        for version in ("0.0.1", plugin.VERSION, "", "newest", "1.x"):
            self.offer(version, hashlib.sha256(self.file).hexdigest())
            self.agent._sync("test", may_sign_in=False)
        self.assertEqual(self.host.links, [])

    def test_versions_compare_as_numbers(self):
        self.assertTrue(plugin.is_newer("0.10.0", "0.9.9"))
        self.assertTrue(plugin.is_newer("1.0", "0.9.9"))
        self.assertFalse(plugin.is_newer("0.9.9", "0.10.0"))
        self.assertFalse(plugin.is_newer("0.10.0", "0.10.0"))

    def test_the_links_function_only_sets_a_flag(self):
        self.agent._sync("test", may_sign_in=False)
        before = threading.active_count()
        self.assertIs(self.host.links[-1][2](), True)
        self.assertTrue(self.agent._update_clicked.is_set())
        self.assertEqual((self.downloads, self.opened, threading.active_count()), ([], [], before))
        self.assertEqual(self.installed(), b"the plugin as installed\n")

    def test_a_second_click_while_an_update_runs_starts_nothing(self):
        self.agent._sync("test", may_sign_in=False)
        self.agent._updating = True
        self.host.links[-1][2]()
        self.agent._act_on_clicks()
        self.finish_threads("farm-update")
        self.assertEqual(self.downloads, [])
        self.assertEqual(self.installed(), b"the plugin as installed\n")

    # -- a good file ----------------------------------------------------------

    def test_a_good_file_replaces_the_plugin_file_and_a_box_says_to_restart(self):
        self.update()
        self.assertEqual(self.downloads, [("GET", "/plugin", "token")])
        self.assertEqual(self.installed(), self.file)
        self.assertEqual(os.listdir(os.path.dirname(self.plugin_file)), ["print_farm.py"])
        self.assertFalse(self.stored(plugin.UPDATE_NAME))
        self.assertEqual(self.host.messages, [(
            "%s %s has been installed successfully. A restart is required to load the new plug-in: "
            "close OrcaSlicer and open it again." % (plugin.AGENT_NAME, OFFERED), "ok", "info")])
        self.assertEqual(len(self.host.links), 1)           # no second notice
        self.assertFalse(self.agent._updating)

    def test_after_an_update_the_notice_does_not_return_this_run(self):
        self.update()
        self.agent._sync("test", may_sign_in=False)
        self.assertEqual(len(self.host.links), 1)

    def test_the_hash_may_be_given_in_capitals(self):
        self.offer(OFFERED, hashlib.sha256(self.file).hexdigest().upper())
        self.update()
        self.assertEqual(self.installed(), self.file)

    # -- every failed check leaves the plugin file as it was -------------------

    def test_no_hash_from_studio_manager(self):
        self.offer(OFFERED, None)
        self.update()
        self.assertEqual(self.downloads, [])
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def test_a_file_with_another_hash(self):
        self.download = (200, self.file + b"# one more line\n")
        self.update()
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def check_refused(self, changed):
        """`changed` is offered with its own, correct hash."""
        self.download = (200, changed)
        self.offer(OFFERED, hashlib.sha256(changed).hexdigest())
        self.update()
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def test_a_file_that_does_not_compile(self):
        self.check_refused(self.file + b"def broken(:\n")

    def test_a_file_that_is_not_text(self):
        self.check_refused(self.file + b"\xff\xfe\n")

    def test_a_file_whose_header_names_another_version(self):
        self.check_refused(offered_file("9.9.8"))

    def test_a_file_whose_header_names_another_plugin(self):
        self.check_refused(self.file.replace(b'# name = "%s"' % plugin.AGENT_NAME.encode(), b'# name = "Something Else"'))

    def test_a_file_that_talks_to_another_studio_manager(self):
        line = b'STUDIO_MANAGER = "%s"' % plugin.STUDIO_MANAGER.encode()
        self.assertEqual(self.file.count(line), 1)
        self.check_refused(self.file.replace(line, b'STUDIO_MANAGER = "https://elsewhere.example.edu"'))

    def test_a_file_with_a_second_studio_manager_line(self):
        self.check_refused(self.file + b'STUDIO_MANAGER = "https://elsewhere.example.edu"\n')

    def test_a_file_with_another_sign_in_port(self):
        line = b"SIGN_IN_PORT = %d" % plugin.SIGN_IN_PORT
        self.assertEqual(self.file.count(line), 1)
        self.check_refused(self.file.replace(line, b"SIGN_IN_PORT = 47614"))

    def test_studio_manager_has_no_plugin_file(self):
        self.download = (404, b'{"error": "not_found"}')
        self.update()
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def test_the_sign_in_is_refused(self):
        self.download = (403, b'{"error": "not_authenticated"}')
        self.update()
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def test_no_answer(self):
        self.download = (None, "URLError: timed out")
        self.update()
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def test_a_file_over_the_size_limit(self):
        with mock.patch.object(plugin, "UPDATE_BYTES_MAX", 1000):
            self.update()
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def test_the_plugin_file_cannot_be_replaced(self):
        attempts = []

        def refuse(source, target):
            attempts.append(target)
            raise PermissionError(13, "Permission denied")

        with mock.patch.object(os, "replace", refuse), mock.patch.object(plugin, "REPLACE_WAIT_SECONDS", 0):
            self.update()
        self.assertEqual(attempts, [self.plugin_file] * plugin.REPLACE_TRIES)
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def test_the_waiting_file_cannot_be_written(self):
        os.makedirs(os.path.join(self.storage, plugin.UPDATE_NAME))       # a folder in its way
        self.agent._sync("test", may_sign_in=False)
        self.click("Update now")
        os.rmdir(os.path.join(self.storage, plugin.UPDATE_NAME))
        self.assert_nothing_changed_and_the_download_page_is_offered()

    def test_the_plugin_file_is_not_where_it_is_expected(self):
        os.rename(self.plugin_file, self.plugin_file + ".moved")
        self.update()
        self.assertFalse(os.path.exists(self.plugin_file))
        self.assertEqual(self.host.links[-1][1], "Get it from Studio Manager")


if __name__ == "__main__":
    unittest.main()
