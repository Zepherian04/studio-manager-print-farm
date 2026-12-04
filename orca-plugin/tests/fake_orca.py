"""A stand-in for the `orca` module that OrcaSlicer gives a plugin, so that
print_farm.py can be imported and its own logic tested with plain Python.

It fakes only what the tests in this folder touch: the base classes the plugin
inherits from, the preset lists, the reload of a local preset bundle, selecting
a printer preset, the message box, the notification and the app's version. Each fake does the
simplest thing the plugin's code could work against. It was written from the
plugin's side, not from OrcaSlicer's source.

It proves nothing about the real OrcaSlicer. A test that passes here says the
plugin's own decisions are right if OrcaSlicer behaves as the plugin assumes.
Whether it does is found only by running the plugin in OrcaSlicer (the
checklist in ../../docs/testing-in-orcaslicer.md).
"""

import glob
import json
import os
import sys
import types


class Preset:
    def __init__(self, name, is_system=False, file="", config=None):
        self.name = name
        self.is_system = is_system
        self.is_dirty = False
        self.file = file
        self._config = config or {}

    def config_value(self, key):
        return self._config.get(key)


class PrinterPresets:
    """OrcaSlicer's list of printer presets, holding one built-in preset for
    each (full model name, nozzle diameters) given."""

    def __init__(self, stock_models):
        self.presets = {}
        for full_name, nozzle_diameter in stock_models:
            name = "%s 0.4 nozzle" % full_name
            self.presets[name] = Preset(name, True, config={"nozzle_diameter": nozzle_diameter, "printer_model": full_name})
        self.selected = sorted(self.presets)[0]

    def preset_names(self):
        return list(self.presets)

    def find_preset(self, name):
        return self.presets.get(name)

    def get_selected_preset_name(self):
        return self.selected

    def get_edited_preset(self):
        return self.presets[self.selected]


class FakeHost:
    """What the plugin reaches as `orca.host`. `messages` and `notices` record
    what the plugin showed. `answer` is what the message box returns: a text,
    or a function called with the box's text (to wait, or to raise)."""

    def __init__(self, data_dir, stock_models):
        self.data_dir = data_dir
        self.printers = PrinterPresets(stock_models)
        self.messages = []          # (text, buttons, icon)
        self.notices = []           # the text of every notification
        self.links = []             # (text, link label, the link's function) of each notification with a link
        self.answer = "ok"
        self.version = "2.5.1"      # what app_info() reports; None makes it raise
        self.preset = types.SimpleNamespace(bundles=types.SimpleNamespace(reload_local=self._reload_local),
                                            printer=types.SimpleNamespace(begin_update=self._select))
        self.ui = types.SimpleNamespace(message=self._message, push_notification=self._notify,
                                        NotificationLevel=types.SimpleNamespace(RegularNotificationLevel=0,
                                                                            WarningNotificationLevel=1))

    def plater(self):
        return object()

    def app_info(self):
        if self.version is None:
            raise RuntimeError("app_info() must be called from the UI thread")
        return {"version": self.version}

    def preset_bundle(self):
        return types.SimpleNamespace(printers=self.printers,
                                     current_printer_preset=self.printers.get_edited_preset)

    def _reload_local(self, bundle_id):
        """Drop the bundle's presets and load them again from
        <data>/user/default/_local/<bundle>/machine/*.json."""
        prefix = "_local/%s/" % bundle_id
        for name in [name for name in self.printers.presets if name.startswith(prefix)]:
            del self.printers.presets[name]
        for path in glob.glob(os.path.join(self.data_dir, "user", "default", "_local", bundle_id, "machine", "*.json")):
            with open(path, encoding="utf-8") as stream:
                config = json.load(stream)
            self.printers.presets[prefix + config["name"]] = Preset(prefix + config["name"], False, path, config)

    def _select(self, name):
        if name not in self.printers.presets:
            raise ValueError("no such preset: %s" % name)
        self.printers.selected = name

    def _message(self, text, title="", buttons="ok", icon="info"):
        self.messages.append((text, buttons, icon))
        return self.answer(text) if callable(self.answer) else self.answer

    def _notify(self, level, text, hyper_text="", on_click=None):
        self.notices.append(text)
        if hyper_text:
            self.links.append((text, hyper_text, on_click))


def _plugin(cls):
    return cls


orca = types.ModuleType("orca")
orca.base = type("base", (), {})
orca.plugin = _plugin
orca.printer_agent = types.SimpleNamespace(PrinterAgentBase=type("PrinterAgentBase", (), {"__init__": lambda self: None}),
                                           AgentInfo=types.SimpleNamespace)
orca.script = types.SimpleNamespace(ScriptPluginCapabilityBase=type("ScriptPluginCapabilityBase", (), {}))
sys.modules["orca"] = orca          # so that print_farm.py's "import orca" finds this one


def new_host(data_dir, stock_models):
    """A fresh FakeHost, put where the plugin looks for it."""
    orca.host = FakeHost(data_dir, stock_models)
    return orca.host
