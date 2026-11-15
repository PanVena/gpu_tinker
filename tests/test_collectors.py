"""Тести розбору виводу системних утиліт. Запуск: python3 -m unittest -v"""
import json
import os
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtGui import QColor, QPalette
from gputinker import collectors as c
from gputinker import system
from gputinker import widgets


class KDEAccent(unittest.TestCase):
    def test_reads_configured_accent(self):
        with tempfile.TemporaryDirectory() as config:
            with open(os.path.join(config, "kdeglobals"), "w", encoding="utf-8") as f:
                f.write("[General]\nAccentColor=233, 61, 88\n")
            with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE", "XDG_CONFIG_HOME": config}):
                self.assertEqual(widgets.kde_accent_color(), "#e93d58")

    def test_ignores_kde_config_outside_kde(self):
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}):
            self.assertIsNone(widgets.kde_accent_color())

    def test_applies_accent_to_palette(self):
        with tempfile.TemporaryDirectory() as config:
            with open(os.path.join(config, "kdeglobals"), "w", encoding="utf-8") as f:
                f.write("[General]\nAccentColor=233, 61, 88\n")
            with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE", "XDG_CONFIG_HOME": config}):
                palette = widgets.apply_kde_accent(QPalette())
                for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive,
                              QPalette.ColorGroup.Disabled):
                    self.assertEqual(palette.color(group, QPalette.ColorRole.Highlight).name(), "#e93d58")

    def test_accent_styles_interactive_controls(self):
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Highlight, QColor("#e93d58"))
        theme = widgets.build_theme(palette)
        stylesheet = widgets.build_qss(theme)
        for selector in ("QCheckBox::indicator:checked", "QTreeWidget::item:selected",
                         "QSlider::handle:horizontal", "QPushButton:focus"):
            self.assertIn(selector, stylesheet)
        self.assertIn("#e93d58", stylesheet)


class NormPci(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(c.norm_pci("00000000:04:00.0"), "0000:04:00.0")
        self.assertEqual(c.norm_pci("0000:03:00.0"), "0000:03:00.0")
        self.assertEqual(c.norm_pci("/dev/dri/by-path/pci-0000:0A:00.0-card"), "0000:0a:00.0")

    def test_invalid(self):
        self.assertIsNone(c.norm_pci(""))
        self.assertIsNone(c.norm_pci("card0"))


class ShortName(unittest.TestCase):
    def test_brackets(self):
        self.assertEqual(c.short_name("GM107GL [Quadro K620]"), "Quadro K620")
        self.assertEqual(c.short_name("Navi 31 [Radeon RX 7900 XT/7900 XTX]"), "Radeon RX 7900 XT")
        self.assertEqual(c.short_name("AMD Radeon RX 7900 GRE"), "AMD Radeon RX 7900 GRE")


class Kscreen(unittest.TestCase):
    JSON = json.dumps({"outputs": [
        {"name": "DP-2", "enabled": True, "currentModeId": "42",
         "modes": [{"id": "42", "refreshRate": 164.99, "size": {"width": 2560, "height": 1440}}]},
        {"name": "DP-4", "enabled": False, "currentModeId": "1",
         "modes": [{"id": "1", "refreshRate": 59.95, "size": {"width": 2560, "height": 1440}}]},
    ]})

    def test_json(self):
        self.assertEqual(c.parse_kscreen_json(self.JSON), {"DP-2": "2560×1440@165"})

    def test_json_invalid(self):
        self.assertIsNone(c.parse_kscreen_json(""))
        self.assertIsNone(c.parse_kscreen_json("not json"))

    def test_text(self):
        out = ("\x1b[01;32mOutput: \x1b[0;0m1 DP-2\n\tenabled\n\tconnected\n"
               "\tModes: 1:1920x1080@60 2:2560x1440@164.99*!\n"
               "Output: 2 HDMI-A-1\n\tdisabled\n\tModes: 3:1920x1080@60*\n")
        self.assertEqual(c.parse_kscreen_text(out), {"DP-2": "2560×1440@165"})


class EngineUtilization(unittest.TestCase):
    def test_first_sample(self):
        self.assertEqual(c.engine_utilization({}, None, {("p", 1): {"gfx": 0}}, 1.0), {})

    def test_delta(self):
        prev = {("p", 1): {"gfx": 0, "compute": 0}, ("p", 2): {"gfx": 10}}
        cur = {("p", 1): {"gfx": 250_000_000, "compute": 250_000_000}, ("p", 2): {"gfx": 5}}
        res = c.engine_utilization(prev, 10.0, cur, 11.0)
        self.assertAlmostEqual(res[("p", 1)], 50.0)
        self.assertNotIn(("p", 2), res)  # лічильник зменшився — новий клієнт, пропускаємо

    def test_capped(self):
        res = c.engine_utilization({("p", 1): {"a": 0, "b": 0}}, 0.0,
                                   {("p", 1): {"a": 10**9, "b": 10**9}}, 1.0)
        self.assertEqual(res[("p", 1)], 100.0)


class NvidiaPmon(unittest.TestCase):
    def test_parse(self):
        out = ("# gpu         pid   type     sm    mem    enc    dec    command\n"
               "# Idx           #    C/G      %      %      %      %    name\n"
               "    0       1234     C     37     10      -      -    python3\n"
               "    0       1234     G     50      1      -      -    python3\n"
               "    0       5678     G      -      -      -      -    Xwayland\n"
               "    1        999     C     12      0      -      -    other\n")
        res = c.nvidia_process_utilization(out, {"0": "0000:04:00.0"})
        self.assertEqual(res, {("0000:04:00.0", 1234): 50.0})


class IntelMetrics(unittest.TestCase):
    SAMPLE = {"frequency": {"requested": 900, "actual": 850},
              "power": {"GPU": 3.5, "Package": 12.0},
              "imc-bandwidth": {"reads": 1200, "writes": 300, "unit": "MiB/s"},
              "engines": {"Render/3D": {"busy": 42.0}, "Video": {"busy": 5.0}}}

    def test_metrics(self):
        m = c.intel_metrics(self.SAMPLE)
        self.assertEqual(m["util"], 42.0)
        self.assertEqual(m["freq"], 850)
        self.assertEqual(m["power"], 3.5)
        self.assertEqual(m["bw"], (1200, 300, "MiB/s"))

    def test_parse_stream(self):
        out = "[\n" + json.dumps(self.SAMPLE) + ",\n{\"frequency\": {"  # обірваний потік
        self.assertEqual(c.parse_intel_json(out), self.SAMPLE)
        self.assertIsNone(c.parse_intel_json(""))


class FanLimits(unittest.TestCase):
    def test_limits(self):
        with tempfile.TemporaryDirectory() as d:
            for name, value in (("temp1_input", "40000"), ("temp1_crit", "100000"),
                                ("temp1_label", "edge"), ("temp2_input", "45000"),
                                ("temp2_label", "junction"), ("temp3_input", "50000")):
                with open(os.path.join(d, name), "w") as f:
                    f.write(value)
            limits = c.fan_temp_limits(d)
            self.assertEqual(limits[f"{d}/temp1_input"], 85000)   # crit − 15 °C
            self.assertEqual(limits[f"{d}/temp2_input"], 100000)  # junction за замовчуванням
            self.assertEqual(limits[f"{d}/temp3_input"], 85000)


class FanGuard(unittest.TestCase):
    """Сторож вентилятора на підставних файлах (без root і без справжнього заліза)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.d = self.dir.name
        for name, value in (("mode", "2"), ("pwm", "0"), ("temp", "50000")):
            self._write(name, value)
        self.gui = subprocess.Popen(["sleep", "60"])

    def tearDown(self):
        self.gui.kill()
        self.gui.wait()
        self._write("mode", "0")  # сторож побачить зміну режиму й завершиться
        time.sleep(2.5)
        self.dir.cleanup()

    def _write(self, name, value):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(value + "\n")

    def _read(self, name):
        with open(os.path.join(self.d, name)) as f:
            return f.read().strip()

    def _start(self):
        sh = system.system_sh() or "/bin/sh"
        p = lambda n: os.path.join(self.d, n)  # noqa: E731
        r = subprocess.run([sh, "-c", system.FAN_MANUAL_SCRIPT, sh, p("mode"), p("pwm"), "128",
                            str(self.gui.pid), p("guard.pid"), f"{p('temp')}:80000"],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self._read("mode"), self._read("pwm")), ("1", "128"))

    def test_overheat(self):
        self._start()
        time.sleep(2.5)
        self.assertEqual(self._read("mode"), "1")
        self._write("temp", "81000")
        time.sleep(3)
        self.assertEqual(self._read("mode"), "2")

    def test_gui_exit(self):
        self._start()
        self.gui.kill()
        self.gui.wait()
        time.sleep(3)
        self.assertEqual(self._read("mode"), "2")
        self.assertFalse(os.path.exists(os.path.join(self.d, "guard.pid")))


class TrustedExecutable(unittest.TestCase):
    def test_user_writable_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "fake")
            with open(path, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(path, 0o755)
            self.assertIsNone(system.trusted_executable("no-such-binary-xyz", path))

    def test_system_sh(self):
        self.assertTrue(system.system_sh())


if __name__ == "__main__":
    unittest.main()
