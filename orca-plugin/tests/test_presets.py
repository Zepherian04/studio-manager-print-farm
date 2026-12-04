"""The preset folder the plugin writes, compared byte for byte with what is
expected. OrcaSlicer is faked (fake_orca.py); the files are real.

The expected texts are written out here on purpose. They are what OrcaSlicer
2.5.1 was seen to load from version 0.8.3 of the plugin, so a change that
alters a single byte of them is a change to check in a real OrcaSlicer.
"""

import os
import unittest
from unittest import mock

from support import PRINTERS, PluginTest, plugin

MODEL_PRESET = """{
  "type": "machine",
  "name": "%(name)s",
  "from": "User",
  "instantiation": "true",
  "version": "1.0.0",
  "inherits": "%(parent)s",
  "printer_settings_id": "%(name)s",
  "printer_agent": "print_farm"
}"""
PRINTER_PRESET = MODEL_PRESET[:-2] + """,
  "print_host": "%(name)s"
}"""
METADATA = """{
  "id": "print-farm",
  "name": "%s",
  "version": "%s"
}""" % (plugin.AGENT_NAME, plugin.VERSION)
H2D = {"name": plugin.AGENT_NAME + " H2D", "parent": "Bambu Lab H2D 0.4 nozzle"}
X1E = {"name": plugin.AGENT_NAME + " X1E", "parent": "Bambu Lab X1E 0.4 nozzle"}


class PresetFolderTest(PluginTest):

    def folder(self):
        """Every file under the plugin's preset folder: relative path -> text."""
        top = os.path.join(self.data_dir, "user", "default", "_local", plugin.BUNDLE_ID)
        found = {}
        for where, _folders, names in os.walk(top):
            for name in names:
                with open(os.path.join(where, name), "rb") as stream:
                    found[os.path.relpath(os.path.join(where, name), top).replace(os.sep, "/")] = stream.read()
        return found

    def assert_folder(self, expected):
        """`expected` is path -> text. The plugin writes text files the way
        the system does, so on Windows each line ends CRLF."""
        self.assertEqual(self.folder(), {path: os.linesep.join(text.splitlines()).encode("utf-8")
                                         for path, text in expected.items()})

    def test_one_preset_for_each_model_when_every_printer_is_unlocked(self):
        self.agent._sync("test", may_sign_in=False)
        self.assert_folder({
            "bundle_metadata.json": METADATA,
            "machine/%s.json" % H2D["name"]: MODEL_PRESET % H2D,
            "machine/%s.json" % X1E["name"]: MODEL_PRESET % X1E,
        })

    def test_a_printer_still_locked_keeps_a_preset_of_its_own(self):
        self.agent._activated = {"Oak", "Elm"}          # Larch has never connected, and does not now
        with mock.patch.object(plugin, "UNLOCK_WAIT_SECONDS", 0):
            self.agent._sync("test", may_sign_in=False)
        self.assert_folder({
            "bundle_metadata.json": METADATA,
            "machine/%s.json" % H2D["name"]: MODEL_PRESET % H2D,
            "machine/%s.json" % X1E["name"]: MODEL_PRESET % X1E,
            "machine/Larch.json": PRINTER_PRESET % {"name": "Larch", "parent": X1E["parent"]},
        })

    def test_a_printer_that_connects_loses_its_own_preset(self):
        self.agent._activated = {"Oak", "Elm"}
        select = self.host.preset.printer.begin_update

        def select_and_connect(name):               # OrcaSlicer connects the printer whose preset is selected
            select(name)
            if name.endswith("/Larch"):
                self.agent._mark_activated(self.agent._printer("Larch"))

        self.host.preset.printer.begin_update = select_and_connect
        self.agent._sync("test", may_sign_in=False)
        self.assertEqual(sorted(self.folder()), ["bundle_metadata.json", "machine/%s.json" % H2D["name"],
                                                 "machine/%s.json" % X1E["name"]])

    def test_presets_of_models_no_longer_listed_go_and_the_rest_are_untouched(self):
        self.agent._sync("test", may_sign_in=False)
        self.answer = (200, {"printers": PRINTERS[:2]}, "")
        self.agent._sync("test", may_sign_in=False)
        self.assert_folder({
            "bundle_metadata.json": METADATA,
            "machine/%s.json" % H2D["name"]: MODEL_PRESET % H2D,
        })

    def test_a_second_sync_with_the_same_list_writes_nothing(self):
        self.agent._sync("test", may_sign_in=False)
        with mock.patch.object(self.host.preset.bundles, "reload_local", side_effect=AssertionError("reloaded")):
            self.agent._sync("test", may_sign_in=False)

    def test_a_reload_that_fails_puts_the_files_back(self):
        self.agent._sync("test", may_sign_in=False)
        before = self.folder()
        self.answer = (200, {"printers": PRINTERS[:2]}, "")
        reload_local = self.host.preset.bundles.reload_local
        calls = []

        def fail_once(bundle_id):
            calls.append(bundle_id)
            if len(calls) == 1:
                raise RuntimeError("Local bundle contains an invalid preset")
            reload_local(bundle_id)

        self.host.preset.bundles.reload_local = fail_once
        self.agent._sync("test", may_sign_in=False)
        self.assertEqual(self.folder(), before)


if __name__ == "__main__":
    unittest.main()
