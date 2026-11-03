"""Сеанс прав root: один діалог автентифікації на весь час роботи програми.

RootSession запускає root_helper.py через pkexec і передає йому команди, які
інакше йшли б через окремий pkexec (а отже й окремий пароль) кожна."""
import hashlib
import json
import os
from types import SimpleNamespace

from PySide6.QtCore import QObject, QProcess, Signal

from . import collectors
from .system import FAN_AUTO_SCRIPT, FAN_MANUAL_SCRIPT, system_python, trusted_executable

HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "root_helper.py")


class RootSession(QObject):
    started = Signal()          # автентифікація пройшла, помічник готовий
    stopped = Signal(str)       # помічник завершився; рядок — причина ('' — штатно)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = None
        self.active = False
        self._buf = b""
        self._next_id = 0
        self._pending = {}       # id → callback

    @property
    def starting(self):
        return self.proc is not None and not self.active

    def start(self):
        """Повертає текст помилки або None, якщо запуск розпочато."""
        if self.proc is not None:
            return None
        pkexec, py = trusted_executable("pkexec"), system_python()
        if not pkexec:
            return "no-pkexec"
        if not py:
            return "no-python"
        scripts = [hashlib.sha256(s.encode()).hexdigest()
                   for s in (FAN_MANUAL_SCRIPT, FAN_AUTO_SCRIPT)]
        proc = QProcess(self)
        proc.readyReadStandardOutput.connect(self._read)
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._error)
        self.proc = proc
        # -I: ізольований режим — без PYTHON*, користувацьких site-packages і каталогу
        # скрипта в sys.path.
        proc.start(pkexec, [py, "-I", HELPER, os.path.abspath(collectors.__file__)] + scripts)
        return None

    def stop(self):
        if self.proc is not None:
            self.proc.closeWriteChannel()  # помічник побачить кінець stdin і завершиться
            self.proc.waitForFinished(2000)

    def request(self, argv, on_done):
        """Виконати команду в помічнику; on_done отримає returncode/stdout/stderr/denied."""
        self._next_id += 1
        self._pending[self._next_id] = on_done
        self.proc.write((json.dumps({"id": self._next_id, "argv": argv}) + "\n").encode())

    def _read(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("ready"):
                self.active = True
                self.started.emit()
                continue
            cb = self._pending.pop(msg.get("id"), None)
            if cb is not None:
                cb(SimpleNamespace(returncode=msg.get("returncode", 1),
                                   stdout=msg.get("stdout", ""), stderr=msg.get("stderr", ""),
                                   denied=bool(msg.get("denied"))))

    def _reset(self, reason):
        was = self.active or self.proc is not None
        self.active = False
        self._buf = b""
        pending, self._pending = self._pending, {}
        if self.proc is not None:
            self.proc.deleteLater()
            self.proc = None
        for cb in pending.values():
            cb(SimpleNamespace(returncode=1, stdout="", stderr=reason or "", denied=False))
        if was:
            self.stopped.emit(reason)

    def _finished(self, code, _status):
        if self.active:
            reason = "" if code == 0 else "exit"
        else:
            reason = "cancelled" if code in (126, 127) else "exit"
        self._reset(reason)

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._reset("failed")
