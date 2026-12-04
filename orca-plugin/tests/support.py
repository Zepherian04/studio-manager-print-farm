"""What the tests in this folder share: where the plugin is, the fake `orca`
module (fake_orca.py), and PluginTest, an agent set up in a temporary folder.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = os.path.dirname(HERE)
sys.path[:0] = [HERE, PLUGIN_DIR]
sys.dont_write_bytecode = True

import fake_orca                    # must come first: it provides the "orca" module
import print_farm as plugin

PRINTERS = [{"id": "p1", "name": "Oak", "model": "H2D"},
            {"id": "p2", "name": "Elm", "model": "Bambu Lab H2D"},
            {"id": "p3", "name": "Larch", "model": "C13"}]
MODEL_FILES = {"O1D": "Bambu Lab H2D", "C13": "Bambu Lab X1E"}
STOCK_MODELS = [("Bambu Lab H2D", "0.4,0.4"), ("Bambu Lab X1E", "0.4")]


class PluginTest(unittest.TestCase):
    """An agent in a temporary OrcaSlicer data folder, signed in with the
    token "token", with every listed printer already unlocked. `self.answer`
    is what Studio Manager answers next; `self.calls` is what it was asked."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data_dir = folder.name
        self.storage = os.path.join(self.data_dir, "orca_plugins", "plugin_data", "print_farm")
        os.makedirs(self.storage)
        resources = os.path.join(self.data_dir, "resources")
        os.makedirs(os.path.join(resources, "printers"))
        for code, name in MODEL_FILES.items():
            with open(os.path.join(resources, "printers", code + ".json"), "w", encoding="utf-8") as stream:
                json.dump({plugin.MODEL_FILE_KEY: {"display_name": name, "model_id": code}}, stream)
        self.host = fake_orca.new_host(self.data_dir, STOCK_MODELS)

        self.agent = plugin.FarmAgent()
        self.agent._storage, self.agent._data_dir, self.agent._resources = self.storage, self.data_dir, resources
        self.agent._activated = {entry["name"] for entry in PRINTERS}
        self.agent._keep_token("token")

        self.calls = []
        self.answer = (200, {"printers": PRINTERS}, "")
        patcher = mock.patch.object(plugin, "call_api", self._call_api)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.opened = []
        self.agent._open_browser = self.opened.append
        self.log = []                   # what the plugin logged, instead of a file
        patcher = mock.patch.object(plugin, "log", self.log.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _call_api(self, method, path, token=None, payload=None, limit=65536):
        self.calls.append((method, path, token))
        return self.answer

    def stored(self, name):
        return os.path.exists(os.path.join(self.storage, name))

    def finish_threads(self, name):
        for thread in threading.enumerate():
            if thread.name == name:
                thread.join(5)
