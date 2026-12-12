"""Offline regression tests for the OctoPrint 2.x compatibility adapters."""
import copy
import importlib.util
import logging
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest


def load_plugin():
    flask = types.ModuleType("flask")
    flask.make_response = lambda *a: a
    flask.jsonify = lambda **kw: kw
    sys.modules["flask"] = flask

    octoprint = types.ModuleType("octoprint")
    plugin = types.ModuleType("octoprint.plugin")
    for name in (
        "StartupPlugin", "ShutdownPlugin", "AssetPlugin", "SimpleApiPlugin",
        "EventHandlerPlugin", "SettingsPlugin", "TemplatePlugin"
    ):
        setattr(plugin, name, type(name, (), {}))
    octoprint.plugin = plugin
    sys.modules["octoprint"] = octoprint
    sys.modules["octoprint.plugin"] = plugin

    base = Path(__file__).resolve().parents[1]
    src = base / "octoprint_klippervirtualsd" / "__init__.py"
    spec = importlib.util.spec_from_file_location("octoprint_klippervirtualsd", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.KlipperVirtualSDPlugin


class Storage:
    def __init__(self, base):
        self.base = base

    def _storage(self, location):
        return location

    def path_on_disk(self, location, path):
        return str(self.base / path)

    def create_job(self, location, path, *args, **kwargs):
        if not (self.base / path).is_file():
            raise ValueError(f"{location}:{path} is not a file")
        return types.SimpleNamespace(
            storage=location, path=path, display=os.path.basename(path),
            filament_estimate={}, duration_estimate=None
        )


class Printer:
    def __init__(self):
        self.selected = None

    def set_job(self, job, *args, **kwargs):
        self.selected = job


class Settings:
    def get_boolean(self, path):
        return True


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cls = load_plugin()
        self.p = cls()
        self.p._file_manager = Storage(Path(self.tmp.name))
        self.p._printer = Printer()
        self.p._settings = Settings()
        self.p._logger = logging.getLogger("test")
        self.p._staged_files = {}
        self.p._install_storage_alias()
        self.p._install_job_alias()

    def test_octoprint2_printer_job_uses_shared_local_file(self):
        f = Path(self.tmp.name) / "simple.gcode"
        f.write_text("G28\n", encoding="utf-8")
        job = self.p._file_manager.create_job("printer", "simple.gcode")
        self.assertEqual(job.storage, "printer")
        self.assertEqual(job.path, "simple.gcode")

    def test_api_local_job_is_converted_before_print(self):
        f = Path(self.tmp.name) / "api.gcode"
        f.write_text("G28\n", encoding="utf-8")
        local_job = self.p._file_manager.create_job("local", "api.gcode")
        self.p._printer.set_job(local_job)
        self.assertEqual(self.p._printer.selected.storage, "printer")
        self.assertEqual(self.p._printer.selected.path, "api.gcode")
        self.assertEqual(local_job.storage, "local")

    def test_unicode_path_staged_at_ascii_root(self):
        folder = Path(self.tmp.name) / "pièces"
        folder.mkdir()
        (folder / "inférieur.gcode").write_text("G28\n", encoding="utf-8")
        job = self.p._file_manager.create_job("printer", "pièces/inférieur.gcode")
        self.assertTrue(job.path.isascii())
        self.assertEqual(job.storage, "printer")
        self.assertEqual((Path(self.tmp.name) / job.path).read_text(), "G28\n")
        self.p._cleanup_staged_files()
        self.assertFalse((Path(self.tmp.name) / job.path).exists())

    def test_dashboard_marker_filtered_but_user_m117_preserved(self):
        f = Path(self.tmp.name) / "layers.gcode"
        f.write_text(
            "M117 DASHBOARD_LAYER_INDICATOR 1\n"
            "M117 My own message\n"
            "G1 X42\n",
            encoding="utf-8"
        )
        job = self.p._file_manager.create_job("printer", "layers.gcode")
        staged = Path(self.tmp.name) / job.path
        self.assertNotEqual(job.path, "layers.gcode")
        self.assertEqual(staged.read_text(), "M117 My own message\nG1 X42\n")
        self.assertIn("DASHBOARD", f.read_text())

    def test_default_api_security_and_template_escaping(self):
        self.assertTrue(self.p.is_api_protected())
        self.assertTrue(self.p.is_template_autoescaped())


if __name__ == "__main__":
    unittest.main()
