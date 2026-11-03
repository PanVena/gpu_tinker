"""Перевірка білого списку команд помічника root."""
import hashlib
import shutil
import unittest

from gputinker import root_helper as h
from gputinker.system import FAN_AUTO_SCRIPT, FAN_MANUAL_SCRIPT, system_python, system_sh, trusted_executable

COLLECTORS = "/opt/gpu_tinker/gputinker/collectors.py"
SCRIPTS = {hashlib.sha256(s.encode()).hexdigest() for s in (FAN_MANUAL_SCRIPT, FAN_AUTO_SCRIPT)}
HW = "/sys/devices/pci0000:00/0000:00:01.0/0000:03:00.0/hwmon/hwmon5"


def ok(argv):
    return h.allowed(argv, COLLECTORS, SCRIPTS)


class Allowed(unittest.TestCase):
    def setUp(self):
        self.sh, self.py = system_sh(), system_python()
        self.kill = trusted_executable("kill", "/usr/bin/kill", "/bin/kill")
        if not (self.sh and self.py and self.kill):
            self.skipTest("немає системних sh/python3/kill")
        # у тестах шляхи hwmon вигадані — вважаємо їх справжніми
        self._real = h.os.path.realpath
        h.os.path.realpath = lambda p: p if p.startswith("/sys/") else self._real(p)

    def tearDown(self):
        h.os.path.realpath = self._real

    def test_procs_scan(self):
        self.assertTrue(ok([self.py, "-I", COLLECTORS, "--procs-json"]))
        self.assertFalse(ok([self.py, "-I", "/tmp/evil.py", "--procs-json"]))
        self.assertFalse(ok([self.py, "-c", "import os"]))

    def test_kill(self):
        self.assertTrue(ok([self.kill, "-TERM", "1234"]))
        self.assertFalse(ok([self.kill, "-TERM", "1"]))
        self.assertFalse(ok([self.kill, "-9", "-1"]))

    def test_untrusted_or_unknown(self):
        self.assertFalse(ok(["/home/user/bin/kill", "-TERM", "1234"]))
        if shutil.which("cat"):
            self.assertFalse(ok([trusted_executable("cat"), "/etc/shadow"]))
        self.assertFalse(ok([]))

    def test_fan_scripts(self):
        sh = self.sh
        self.assertTrue(ok([sh, "-c", FAN_AUTO_SCRIPT, sh, f"{HW}/pwm1_enable"]))
        self.assertFalse(ok([sh, "-c", FAN_AUTO_SCRIPT, sh, "/etc/passwd"]))
        self.assertFalse(ok([sh, "-c", "id", sh, f"{HW}/pwm1_enable"]))
        good = [sh, "-c", FAN_MANUAL_SCRIPT, sh, f"{HW}/pwm1_enable", f"{HW}/pwm1", "128",
                "4242", "/run/gpu-tinker-fan-card1.pid", f"{HW}/temp1_input:95000"]
        self.assertTrue(ok(good))
        bad = list(good)
        bad[8] = "/etc/shadow"
        self.assertFalse(ok(bad))
