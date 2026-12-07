"""Головне вікно GPU Tinker."""
import json
import os
import shutil
import signal
import sys
import threading
import time
from html import escape
from types import SimpleNamespace

from PySide6.QtCore import QObject, QProcess, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor, QGuiApplication
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QMenu, QMessageBox, QProgressBar,
                               QPushButton, QSlider, QStyle, QSystemTrayIcon,
                               QScrollArea, QToolButton, QTreeWidget, QVBoxLayout, QWidget)

from . import collectors
from .collectors import (engine_utilization, fan_temp_limits, intel_metrics,
                         intel_sample, intel_top_cmd, nvidia_driver_loaded, nvidia_index,
                         nvidia_pci_map, nvidia_process_utilization, parse_intel_json, read,
                         scan, to_int, vram_processes)
from .privileged import RootSession
from .i18n import LANGUAGES, _, detect_language, language, set_language
from .system import (ENV_FILE, FAN_AUTO_SCRIPT, FAN_MANUAL_SCRIPT, configured_ai_pci,
                     configured_order, fan_guard_pidfile, has_managed_env,
                     kwin_draw_pci, logout, missing_deps, set_output, system_python,
                     system_sh, trusted_executable, write_env)
from .widgets import (RT_STATES, SORT_ROLE, THEME, DepsDialog, ProcItem, RootAskDialog,
                      Sparkline,
                      app_icon, apply_kde_accent, build_qss, build_theme, fmt_mb,
                      icon, install_packages,
                      install_qt_translations, label, last_error, repolish, root_button)

REFRESH_MS = 2000
PROCS_MS = 4000
INTEL_MS = 5000
HISTORY_MIN = 3  # хвилин історії на міні-графіках


class Collector(QObject):
    """Виконує функцію збору даних у фоновому потоці й повертає результат сигналом.

    Збір (читання /proc, /sys, запуск kscreen-doctor і nvidia-smi) займає до кількох
    сотень мілісекунд, тож у головному потоці він спричиняв би ривки інтерфейсу."""
    done = Signal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self.busy = False
        self.again = False

    def start(self):
        if self.busy:
            self.again = True  # запит під час збору — повторимо одразу після нього
            return
        self.busy = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            result = self.fn()
        except Exception as e:  # помилка збору не повинна вбивати потік без сліду
            result = e
        self.done.emit(result)

    def finish(self):
        """Викликається обробником результату; перезапускає збір, якщо його просили."""
        self.busy = False
        if self.again:
            self.again = False
            self.start()


def collect_procs():
    procs, engine_times = vram_processes(with_engine_times=True)
    return procs, engine_times, time.monotonic()


class App(QWidget):
    ROOT_TTL = 300  # с, протягом яких результат root-сканування вважається свіжим

    def __init__(self):
        super().__init__()
        self.setWindowTitle("GPU Tinker")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(600, 400)
        self.settings = QSettings("gpu-tinker", "gpu-tinker")
        self.act_root_prompt = QAction(_("Запитувати права root під час запуску"), self)
        self.act_root_prompt.setCheckable(True)
        self.act_root_prompt.setChecked(self.settings.value(
            "root_prompt", self.settings.value("root_ask", True, type=bool), type=bool))
        self.act_root_prompt.toggled.connect(
            lambda on: self.settings.setValue("root_prompt", on))
        self.act_tray_close = QAction(_("Згортати в лоток під час закриття"), self)
        self.act_tray_close.setCheckable(True)
        self.act_tray_close.setChecked(self.settings.value("close_to_tray", True, type=bool))
        self.act_tray_close.toggled.connect(
            lambda on: self.settings.setValue("close_to_tray", on))
        self.data, self.widgets = [], {}
        self.sig = None
        self.ai_pci = self.settings.value("ai_pci") or None
        self.combo_map = []
        self._actual = None            # фактичний стан для прапорців (див. apply)
        self.root_procs = None
        self.root_ts = 0.0
        self.procs = {}
        self.process_util = {}
        self.nvidia_proc_util = {}
        self._engine_prev, self._engine_prev_at = {}, None
        self._nvidia_pmon_warned = False
        self.intel_cache = {}          # останні метрики intel_gpu_top за картами
        self.intel_procs = {}          # асинхронні процеси intel_gpu_top за картами
        self._intel_hinted = False     # підказку про CAP_PERFMON показуємо один раз
        self.root_proc = None          # поточна дія з правами root (pkexec)
        self.root = RootSession(self)  # права root на весь сеанс (один пароль)
        self.root.started.connect(self.on_root_started)
        self.root.stopped.connect(self.on_root_stopped)
        self._root_scan_busy = False
        self._quitting = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)
        # Keep the controls reachable when the monitor is shorter than the full dashboard.
        self.content = QWidget()
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(2, 2, 2, 2)
        content_layout.setSpacing(8)
        content_layout.addWidget(self._build_free_panel())
        self.container = QHBoxLayout()
        self.container.setSpacing(10)
        content_layout.addLayout(self.container)
        content_layout.addWidget(self._build_procs_panel(), 1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)
        # Мітки головної компоновки — без перенесення рядків: висоту таких міток Qt не
        # враховує в мінімальному розмірі вікна, і картки стискалися б до накладання.
        self.status = label(obj="status")
        self.status.setMinimumWidth(1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        self.btn_root_session = QPushButton()
        self.btn_root_session.clicked.connect(self.toggle_root_session)
        self._update_root_button()
        bottom.addWidget(self.btn_root_session)
        settings_menu = QMenu(self)
        settings_menu.addAction(self.act_root_prompt)
        settings_menu.addAction(self.act_tray_close)
        language_menu = settings_menu.addMenu(_("Мова інтерфейсу"))
        language_group = QActionGroup(self)
        language_group.setExclusive(True)
        for code, name in LANGUAGES.items():
            action = QAction(name, self)
            action.setCheckable(True)
            action.setChecked(code == language())
            action.setData(code)
            language_group.addAction(action)
            language_menu.addAction(action)
        language_group.triggered.connect(lambda action: self.on_language(action.data()))
        self.btn_settings = QToolButton()
        self.btn_settings.setText(_("Налаштування"))
        self.btn_settings.setIcon(icon("configure", "settings-configure"))
        self.btn_settings.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_settings.setToolTip(_("Налаштування програми"))
        self.btn_settings.setMenu(settings_menu)
        self.btn_settings.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        bottom.addWidget(self.btn_settings)
        root.addLayout(bottom)

        self.nvidia_pmon = QProcess(self)
        self.nvidia_pmon.finished.connect(self.on_nvidia_pmon_finished)
        self.nvidia_pmon.errorOccurred.connect(self.on_nvidia_pmon_error)
        self.scanner = Collector(scan, self)
        self.scanner.done.connect(self.on_scan)
        self.proc_scanner = Collector(collect_procs, self)
        self.proc_scanner.done.connect(self.on_procs)

        self._build_tray()
        self._restore_settings()

        if not shutil.which("kscreen-doctor"):
            self.set_status(_("kscreen-doctor не встановлено — керування моніторами недоступне "
                              "(пакет kscreen)."), "warn")

        for ms, slot in ((REFRESH_MS, self.scanner.start),
                         (PROCS_MS, self.proc_scanner.start),
                         (INTEL_MS, self.tick_intel)):
            timer = QTimer(self)
            timer.timeout.connect(slot)
            timer.start(ms)
        self.tick()                    # перший збір синхронно, щоб вікно не було порожнім
        self.proc_scanner.start()
        self.tick_intel()
        QTimer.singleShot(0, self.ask_root)  # після показу вікна

    # ---- побудова панелей
    def _build_free_panel(self):
        box = QGroupBox(_("Звільнення карти для обчислень"))
        lay = QVBoxLayout(box)
        lay.setSpacing(8)

        row = QHBoxLayout()
        lbl = QLabel(_("&Карта:"))
        self.combo = QComboBox()
        self.combo.setToolTip(_("Відеокарта, яку треба звільнити від робочого столу, щоб уся її "
                                "пам’ять була доступна для обчислень."))
        lbl.setBuddy(self.combo)
        row.addWidget(lbl)
        row.addWidget(self.combo, 1)
        lay.addLayout(row)

        self.chk_monitors = QCheckBox(_("Вимкнути монітори цієї карти"))
        lay.addLayout(self._check_row(self.chk_monitors,
                                      _("Діє одразу, виходити із сесії не потрібно.")))
        self.chk_desktop = QCheckBox(_("Перенести робочий стіл (KWin) на іншу карту"))
        lay.addLayout(self._check_row(self.chk_desktop,
                                      _("Набуде чинності після повторного входу в сесію.")))

        btns = QHBoxLayout()
        self.mode_label = label(obj="mode")
        self.mode_label.setMinimumWidth(1)
        btns.addWidget(self.mode_label, 1)
        self.btn_reset = QPushButton(_("Скинути все"))
        self.btn_reset.setIcon(icon("edit-undo", "document-revert"))
        self.btn_reset.setToolTip(_("Увімкнути всі монітори й видалити налаштування GPU Tinker для "
                                    "наступного входу."))
        btns.addWidget(self.btn_reset, 0, Qt.AlignmentFlag.AlignBottom)
        self.btn_apply = QPushButton(_("Застосувати"))
        self.btn_apply.setIcon(icon("dialog-ok-apply", "dialog-ok"))
        self.btn_apply.setToolTip(_("Кнопка активна, коли вибране відрізняється від поточного "
                                    "стану."))
        btns.addWidget(self.btn_apply, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(btns)

        self.combo.currentIndexChanged.connect(self.on_combo)
        for chk in (self.chk_monitors, self.chk_desktop):
            chk.toggled.connect(self.update_apply_state)
            chk.toggled.connect(self.update_mode_label)
        self.btn_apply.clicked.connect(self.apply_changes)
        self.btn_reset.clicked.connect(self.reset_all)
        return box

    @staticmethod
    def _check_row(chk, text):
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(chk)
        row.addWidget(label(text, "desc"))
        row.addStretch(1)
        return row

    def _build_procs_panel(self):
        box = QGroupBox(_("Процеси на відеокартах"))
        lay = QVBoxLayout(box)

        top = QHBoxLayout()
        hint = label(_("NVIDIA показує всі процеси; для AMD та Intel без прав адміністратора видно "
                       "лише ваші."), "desc")
        hint.setMinimumWidth(1)
        top.addWidget(hint, 1)
        self.filter_card = QComboBox()
        self.filter_card.setToolTip(_("Показувати процеси лише вибраної карти."))
        self.filter_card.addItem(_("Усі карти"), None)
        top.addWidget(self.filter_card)
        self.filter_text = QLineEdit()
        self.filter_text.setPlaceholderText(_("Назва або PID"))
        self.filter_text.setClearButtonEnabled(True)
        self.filter_text.setFixedWidth(200)
        top.addWidget(self.filter_text)
        lay.addLayout(top)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([_("Карта"), _("Процес"), "PID", "VRAM", "GPU, %"])
        self.tree.headerItem().setToolTip(3, _("Обсяг відеопам’яті, який займає процес."))
        self.tree.headerItem().setToolTip(
            4, _("AMD/Intel — за часом роботи рушіїв GPU з fdinfo; NVIDIA — SM utilization з "
                 "nvidia-smi pmon.\nЯкщо карта NVIDIA не навантажена, для її процесів показано 0 "
                 "%.\n«—» означає, що драйвер не надає окремого показника для процесу або ще не "
                 "зібрано двох вимірів."))
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setMinimumHeight(120)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(3, Qt.SortOrder.DescendingOrder)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 170), (2, 80), (3, 100), (4, 80)):
            self.tree.setColumnWidth(col, width)
        for col in (2, 3, 4):
            self.tree.headerItem().setTextAlignment(col, Qt.AlignmentFlag.AlignRight)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.on_tree_menu)
        self.tree.itemSelectionChanged.connect(self.update_kill_state)
        lay.addWidget(self.tree)

        row = QHBoxLayout()
        self.btn_root = root_button(
            _("Показати всі процеси"),
            _("Прочитати процеси всіх користувачів. Результат актуальний {a0} хв.",
              a0=self.ROOT_TTL // 60))
        row.addWidget(self.btn_root)
        row.addStretch(1)
        self.btn_kill = QPushButton(_("Завершити процес"))
        self.btn_kill.setIcon(icon("process-stop", "application-exit"))
        self.btn_kill.setToolTip(_("Попросити вибраний процес завершитися (SIGTERM). Якщо він не "
                                   "відповідає, програма запропонує завершити його примусово."))
        self.btn_kill.setEnabled(False)
        row.addWidget(self.btn_kill)
        lay.addLayout(row)

        self.btn_kill.clicked.connect(self.kill_selected)
        self.btn_root.clicked.connect(lambda: self.do_root_scan())
        self.filter_card.currentIndexChanged.connect(self.apply_proc_filter)
        self.filter_text.textChanged.connect(self.apply_proc_filter)
        return box

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.act_tray_close.setEnabled(False)
            return
        ic = self.windowIcon()
        if ic.isNull():
            ic = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.tray = QSystemTrayIcon(ic, self)
        menu = QMenu(self)
        menu.addAction(_("Показати вікно"), self.show_window)
        menu.addAction(self.act_tray_close)
        menu.addSeparator()
        menu.addAction(icon("application-exit"), _("Вийти"), self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.tray.setToolTip("GPU Tinker")
        self.tray.show()

    def _restore_settings(self):
        geometry = self.settings.value("geometry")
        if geometry is None or not self.restoreGeometry(geometry):
            screen = QGuiApplication.primaryScreen()
            available = screen.availableGeometry() if screen else None
            self.resize(min(1100, available.width() - 32) if available else 1100,
                        min(760, available.height() - 48) if available else 760)
        screen = QGuiApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            # Saved geometry may belong to a larger monitor that is no longer connected.
            width = min(self.width(), max(600, available.width() - 16))
            height = min(self.height(), max(400, available.height() - 32))
            self.resize(width, height)
            if not available.intersects(self.frameGeometry()):
                self.move(available.topLeft())
        col = self.settings.value("sort_column", 3, type=int)
        order = self.settings.value("sort_order", int(Qt.SortOrder.DescendingOrder.value),
                                    type=int)
        self.tree.sortByColumn(col, Qt.SortOrder(order))

    def _save_settings(self):
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("sort_column", self.tree.sortColumn())
        self.settings.setValue("sort_order", self.tree.header().sortIndicatorOrder().value)
        if self.ai_pci:
            self.settings.setValue("ai_pci", self.ai_pci)

    def on_language(self, lang):
        if lang == language():
            return
        self.settings.setValue("language", lang)
        self._save_settings()
        self.settings.sync()
        # Перезапуск у тому самому процесі: PID не змінюється, тож сторож вентилятора
        # не вважатиме програму завершеною.
        if self.tray is not None:
            self.tray.hide()
        self.root.stop()
        os.execv(sys.executable, [sys.executable] + sys.argv)

    # ---- лоток і закриття
    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_window()

    def quit_app(self):
        self._quitting = True
        self._save_settings()
        self.root.stop()
        QApplication.quit()

    def closeEvent(self, event):
        self._save_settings()
        if (self.tray is not None and not self._quitting
                and self.act_tray_close.isChecked()):
            event.ignore()
            self.hide()
            if not self.settings.value("tray_hint_shown", False, type=bool):
                self.tray.showMessage(
                    _("GPU Tinker працює далі"),
                    _("Програма згорнута в системний лоток. Вийти можна з його меню; там само "
                      "вимикається згортання під час закриття."),
                    QSystemTrayIcon.MessageIcon.Information, 8000)
                self.settings.setValue("tray_hint_shown", True)
            return
        event.accept()
        self.root.stop()
        QApplication.quit()

    def update_tray(self):
        if self.tray is None:
            return
        lines = ["GPU Tinker"]
        for g in self.data:
            parts = []
            if g["used"] is not None and g["total"]:
                parts.append(f"VRAM {100 * g['used'] / g['total']:.0f} %")
            if g["util"] is not None:
                parts.append(_("навантаження {a0:.0f} %", a0=g['util']))
            if g["temp"] is not None:
                parts.append(f"{g['temp']:.0f} °C")
            lines.append(f"{g['short']}: " + (", ".join(parts) or _("немає даних")))
        self.tray.setToolTip("\n".join(lines))

    # ---- картки
    def _slider_row(self, v, w, prefix, lo, hi, value, unit, buttons):
        """Рядок «повзунок + значення + кнопки»; повзунок зберігається в w[prefix]."""
        row = QHBoxLayout()
        sld = QSlider(Qt.Orientation.Horizontal)
        sld.setRange(lo, hi)
        sld.setValue(value)
        val = QLabel()
        val.setMinimumWidth(52)
        val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sld.valueChanged.connect(lambda x, lbl=val: lbl.setText(f"{x} {unit}"))
        val.setText(f"{value} {unit}")
        row.addWidget(sld, 1)
        row.addWidget(val)
        for b in buttons:
            row.addWidget(b)
        v.addLayout(row)
        w[prefix] = sld

    @staticmethod
    def _section(v, title):
        """Заголовок секції картки зі значенням праворуч; повертає мітку значення."""
        row = QHBoxLayout()
        row.addWidget(label(title, "section"))
        value = label(obj="desc")
        row.addWidget(value, 1)
        v.addLayout(row)
        return value

    def rebuild(self):
        old_history = {pci: w["spark"] for pci, w in
                       ((w["pci"], w) for w in self.widgets.values())}
        while self.container.count():
            item = self.container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.widgets = {}
        for g in self.data:
            card = g["card"]
            box = QGroupBox(f"{g['short']} · {card}")
            box.setObjectName("card")
            v = QVBoxLayout(box)
            v.setSpacing(6)
            w = {"conns": {}, "box": box, "pci": g["pci"]}

            head = QHBoxLayout()
            # Без перенесення рядків: QHBoxLayout не враховує висоту міток із wordWrap,
            # і тоді вміст сусідніх карток накладається.
            w["info"] = label(obj="desc")
            head.addWidget(w["info"], 1)
            w["badge"] = label(_("Для обчислень"), "badge")
            w["badge"].setToolTip(_("Цю карту обрано в панелі «Звільнення карти»."))
            w["badge"].hide()
            head.addWidget(w["badge"], 0, Qt.AlignmentFlag.AlignTop)
            v.addLayout(head)

            grid = QGridLayout()
            grid.setColumnStretch(1, 1)
            grid.setHorizontalSpacing(8)
            for r, (key, title) in enumerate((("vram", _("Відеопам’ять")),
                                              ("util", _("Навантаження")))):
                bar = QProgressBar()
                bar.setRange(0, 100)
                grid.addWidget(QLabel(title), r, 0)
                grid.addWidget(bar, r, 1)
                w[key] = bar
            spark = Sparkline(HISTORY_MIN * 60_000 // REFRESH_MS)
            prev = old_history.get(g["pci"])
            if prev is not None:  # зберегти історію під час перебудови карток
                spark.util.extend(prev.util)
                spark.vram.extend(prev.vram)
            spark.setToolTip(_("Останні {a0} хв: навантаження (колір виділення) і заповненість "
                               "відеопам’яті (сіра лінія).", a0=HISTORY_MIN))
            grid.addWidget(label(_("{a0} хв", a0=HISTORY_MIN), "desc"), 2, 0)
            grid.addWidget(spark, 2, 1)
            w["spark"] = spark
            v.addLayout(grid)
            w["metrics"] = label(obj="desc")
            v.addWidget(w["metrics"])

            if g.get("fan") is not None and g.get("fan_max"):
                w["fan_lbl"] = self._section(v, _("Вентилятор"))
                if g.get("fan_pwm_control"):
                    pwm_pct = (100 * g["fan_pwm"] / g["fan_pwm_max"]
                               if g.get("fan_pwm") is not None and g.get("fan_pwm_max") else 20)
                    fb = root_button(
                        _("Задати"), _("Перевести вентилятор у ручний режим і встановити вибрану швидкість (PWM).\nЗахист: автоматичний режим повернеться сам, якщо карта перегріється або GPU Tinker завершиться."))
                    fb.clicked.connect(lambda _checked=False, c=card: self.apply_fan(c))
                    auto = root_button(_("Авто"), _("Повернути автоматичне керування вентилятором."))
                    auto.clicked.connect(lambda _checked=False, c=card: self.apply_fan_auto(c))
                    self._slider_row(v, w, "fan_slider", 20, 100,
                                     round(max(20, min(100, pwm_pct))), "%", (fb, auto))
                    w["fan_slider"].setToolTip(_("Швидкість вентилятора (PWM), 20–100 %."))
                    w["fan_auto_btn"] = auto
                else:
                    v.addWidget(label(_("Ручне керування недоступне."), "desc"))

            if (g.get("pwr_limit") is not None and g.get("pwr_min") is not None
                    and g.get("pwr_max") is not None):
                w["pwr_lbl"] = self._section(v, _("Ліміт потужності"))
                pb = root_button(_("Задати"), _("Встановити вибраний ліміт потужності (nvidia-smi).\nЛіміт діє до перезавантаження комп’ютера."))
                pb.clicked.connect(lambda _checked=False, c=card: self.apply_power(c))
                self._slider_row(v, w, "pwr_slider", int(g["pwr_min"]), int(g["pwr_max"]),
                                 int(g["pwr_limit"]), _("Вт"), (pb,))

            if g["vendor"] == "Intel":
                w["intel_lbl"] = self._section(v, _("Метрики Intel"))
                w["intel_lbl"].setText(_("ще не отримано"))
                ir = QHBoxLayout()
                ir.addStretch(1)
                ib = root_button(_("Оновити"), _("Прочитати метрики через intel_gpu_top. За потреби програма разово надасть йому дозвіл CAP_PERFMON, після чого метрики оновлюватимуться автоматично."))
                ib.clicked.connect(lambda _checked=False, c=card: self.refresh_intel_metrics(c))
                ir.addWidget(ib)
                v.addLayout(ir)

            v.addWidget(label(_("Монітори"), "section"))
            if not g["conns"]:
                v.addWidget(label(_("Монітори не підключено."), "desc"))
            for cname, _enabled in g["conns"]:
                row = QHBoxLayout()
                dot = QLabel("●")
                lbl = label()
                btn = QPushButton()
                btn.clicked.connect(lambda _checked=False, n=cname: self.toggle_one(n))
                row.addWidget(dot)
                row.addWidget(lbl, 1)
                row.addWidget(btn)
                v.addLayout(row)
                w["conns"][cname] = {"dot": dot, "lbl": lbl, "btn": btn}
            if len(g["conns"]) > 1:
                bar = QHBoxLayout()
                bar.addStretch(1)
                b1 = QPushButton(_("Вимкнути всі"))
                b1.clicked.connect(lambda _checked=False, c=card: self.toggle_card(c, False))
                b2 = QPushButton(_("Увімкнути всі"))
                b2.clicked.connect(lambda _checked=False, c=card: self.toggle_card(c, True))
                bar.addWidget(b1)
                bar.addWidget(b2)
                v.addLayout(bar)
            v.addStretch(1)
            self.widgets[card] = w
            self.container.addWidget(box, 1)

    # ---- статус
    def set_status(self, text, kind=None):
        color = {"ok": THEME["ok"], "warn": THEME["warn"], "err": THEME["err"]}.get(
            kind, THEME["muted"])
        self.status.setText(f"{time.strftime('%H:%M:%S')} · {text}")
        self.status.setToolTip(text)
        self.status.setStyleSheet(f"color: {color};")

    # ---- оновлення
    def tick(self):
        """Синхронне оновлення — після дій користувача, коли результат потрібен одразу."""
        self.apply(scan())

    def on_scan(self, result):
        self.scanner.finish()
        if isinstance(result, Exception):
            self.set_status(_("Помилка збору даних: {a0}", a0=result), "err")
            return
        self.apply(result)

    def ai_gpu(self):
        return next((g for g in self.data if g["pci"] == self.ai_pci), None)

    def gpu_short(self, pci):
        return next((g["short"] for g in self.data if g["pci"] == pci), pci)

    def actual_state(self):
        """(монітори обраної карти вимкнено, робочий стіл налаштовано перенести)."""
        ai = self.ai_gpu()
        if not ai:
            return (False, False)
        mon_off = bool(ai["conns"]) and not any(e for _, e in ai["conns"])
        return (mon_off, configured_ai_pci() == ai["pci"])

    def apply(self, data):
        self.data = data
        sig = tuple((g["card"], g["pci"], tuple(c[0] for c in g["conns"])) for g in data)
        if sig != self.sig:
            self.rebuild()
            self.sig = sig
            self.fill_combo()
        for g in data:
            self._update_card(g, self.widgets[g["card"]])
        # Прапорці слідують за фактичним станом, лише коли той змінився (зокрема ззовні),
        # тож незастосований вибір користувача не скидається на кожному оновленні.
        actual = (self.ai_pci, self.actual_state())
        if actual != self._actual:
            self._actual = actual
            self.sync_checks()
        self.update_selection()
        self.update_mode_label()
        self.update_apply_state()
        self.update_tray()

    def _update_card(self, g, w):
        w["info"].setText(_("{a0} · драйвер {a1} · PCI {a2}",
                            a0=g['vendor'], a1=g['driver'], a2=g['pci']))
        w["info"].setToolTip(g["name"])

        bar = w["vram"]
        vram_pct = None
        if g["used"] is not None and g["total"]:
            vram_pct = 100 * g["used"] / g["total"]
            bar.setValue(round(vram_pct))
            bar.setFormat(f"{fmt_mb(g['used'])} / {fmt_mb(g['total'])} ({vram_pct:.0f} %)")
            repolish(bar, "level",
                     "full" if vram_pct >= 95 else "high" if vram_pct >= 80 else "")
        else:
            bar.setValue(0)
            bar.setFormat(_("спільна з оперативною пам’яттю") if g["vendor"] == "Intel"
                          else _("немає даних"))

        util = g["util"]
        if util is None and g["vendor"] == "Intel":
            util = (self.intel_cache.get(g["card"]) or {}).get("util")
        w["util"].setValue(int(max(0.0, min(100.0, util))) if util is not None else 0)
        w["util"].setFormat(f"{util:.0f} %" if util is not None else _("немає даних"))
        w["spark"].add(util, vram_pct)

        parts = []
        if g["temp"] is not None:
            parts.append(_("Температура {a0:.0f} °C", a0=g['temp']))
        if g["power"] is not None:
            parts.append(_("споживання {a0:.0f} Вт", a0=g['power']))
        if g["rt"] in RT_STATES:
            parts.append(_("стан: {a0}", a0=_(RT_STATES[g['rt']])))
        text = " · ".join(parts)
        w["metrics"].setText(text[:1].upper() + text[1:] if text
                             else _("Температура й споживання недоступні."))

        if w.get("fan_lbl") is not None and g.get("fan") is not None:
            self._update_fan_label(g, w["fan_lbl"])
        if w.get("pwr_lbl") is not None and g.get("pwr_limit") is not None:
            w["pwr_lbl"].setText(_("зараз {a0:.0f} Вт (допустимо {a1:.0f}–{a2:.0f} Вт)",
                                   a0=g['pwr_limit'], a1=g['pwr_min'], a2=g['pwr_max']))

        for cname, enabled in g["conns"]:
            cw = w["conns"][cname]
            mode = (g.get("modes") or {}).get(cname)
            monitor = (g.get("monitor_names") or {}).get(cname)
            cw["lbl"].setText(" · ".join(p for p in (cname, monitor, mode) if p))
            cw["dot"].setStyleSheet(f"color: {THEME['ok'] if enabled else THEME['muted']};")
            cw["dot"].setToolTip(_("Увімкнено") if enabled else _("Вимкнено"))
            cw["btn"].setText(_("Вимкнути") if enabled else _("Увімкнути"))

    def _update_fan_label(self, g, lbl):
        tgt = g.get("fan_target")
        rpm = _("{a0:.0f} об/хв", a0=g['fan'])
        if not g.get("fan_manual"):
            text = _("{a0} (ціль {a1:.0f} об/хв)", a0=rpm, a1=tgt) if tgt and not g.get(
                "fan_pwm_control") else _("{a0} (авто)", a0=rpm)
            lbl.setText(text)
            lbl.setToolTip("")
            lbl.setStyleSheet("")
            return
        guarded = self.fan_guard_running(g["card"])
        lbl.setText(_("{a0} (ручний, захист увімкнено)", a0=rpm) if guarded
                    else _("{a0} (ручний, БЕЗ ЗАХИСТУ)", a0=rpm))
        lbl.setToolTip(
            _("Автоматичний режим повернеться сам, якщо карта перегріється або GPU Tinker "
              "завершиться.") if guarded else
            _("Ручний режим задано не цією програмою або її захист не працює: за перегріву "
              "вентилятор не прискориться сам. Натисніть «Авто» або «Задати»."))
        lbl.setStyleSheet("" if guarded else f"color: {THEME['warn']};")

    @staticmethod
    def fan_guard_running(card):
        pid = to_int(read(fan_guard_pidfile(card)))
        return bool(pid) and "gpu-tinker-fan-guard" in read(f"/proc/{pid}/cmdline").replace(
            "\0", " ")

    def update_selection(self):
        for g in self.data:
            w = self.widgets.get(g["card"])
            if w:
                selected = g["pci"] == self.ai_pci
                repolish(w["box"], "selected", selected)
                w["badge"].setVisible(selected)

    def fill_combo(self):
        def item(g):
            vram = _(" · {a0} ГБ", a0=round(g['total'] / 1024)) if g["total"] else ""
            return f"{g['short']}{vram} ({g['card']})"

        self.combo_map = [(g["pci"], item(g)) for g in self.data]
        pcis = [p for p, _text in self.combo_map]
        if self.ai_pci not in pcis:
            saved = configured_ai_pci()
            if saved in pcis:
                self.ai_pci = saved
            elif self.data:
                self.ai_pci = max(self.data, key=lambda g: g["total"] or 0)["pci"]
        self.combo.blockSignals(True)
        self.combo.clear()
        for _pci, text in self.combo_map:
            self.combo.addItem(text)
        if self.ai_pci in pcis:
            self.combo.setCurrentIndex(pcis.index(self.ai_pci))
        self.combo.blockSignals(False)

        current = self.filter_card.currentData()
        self.filter_card.blockSignals(True)
        self.filter_card.clear()
        self.filter_card.addItem(_("Усі карти"), None)
        for g in self.data:
            self.filter_card.addItem(g["short"], g["pci"])
        idx = self.filter_card.findData(current)
        self.filter_card.setCurrentIndex(max(0, idx))
        self.filter_card.blockSignals(False)

    def on_combo(self, idx):
        if 0 <= idx < len(self.combo_map):
            self.ai_pci = self.combo_map[idx][0]
            self.settings.setValue("ai_pci", self.ai_pci)
            self._actual = (self.ai_pci, self.actual_state())
            self.sync_checks()
            self.update_selection()
            self.update_mode_label()

    def sync_checks(self):
        """Встановити прапорці відповідно до фактичного стану обраної карти."""
        ai = self.ai_gpu()
        mon_off, desk = self.actual_state()
        for chk, value in ((self.chk_monitors, mon_off), (self.chk_desktop, desk)):
            chk.blockSignals(True)
            chk.setChecked(value)
            chk.blockSignals(False)
        has_conns = bool(ai and ai["conns"])
        self.chk_monitors.setEnabled(has_conns)
        self.chk_monitors.setToolTip("" if has_conns else _("До цієї карти не підключено моніторів."))
        self.update_apply_state()

    def update_apply_state(self):
        ai = self.ai_gpu()
        mon_off, desk = self.actual_state()
        pending = bool(ai) and (
            (bool(ai["conns"]) and self.chk_monitors.isChecked() != mon_off)
            or self.chk_desktop.isChecked() != desk)
        self.btn_apply.setEnabled(pending)

    def desktop_order(self, ai):
        """Порядок карт для KWin, щоб звільнити ai: спершу інші (менша пам’ять — раніше)."""
        others = [g for g in self.data if g is not ai]
        return [g["pci"] for g in sorted(others, key=lambda g: g["total"] or 0)] + [ai["pci"]]

    def next_draw_pci(self, order=None):
        """Карта, на якій KWin працюватиме після наступного входу (None — обере система).

        order — порядок карт, який буде записано (для попереднього перегляду);
        за замовчуванням — збережений у файлі GPU Tinker."""
        present = {g["pci"] for g in self.data}
        if order is not None:
            return next((p for p in order if p in present), None)
        if has_managed_env():
            return next((p for p in configured_order() if p in present), None)
        if os.path.exists(ENV_FILE):
            return kwin_draw_pci()  # сторонній файл: вважаємо, що він дає те саме, що й зараз
        return None

    def update_mode_label(self):
        """Пояснення: де робочий стіл зараз і де працюватиме після наступного входу.

        Якщо вибір у прапорцях ще не застосовано, рядок про наступний вхід описує
        результат «Застосувати» (а не збережений стан), щоб текст не суперечив вибору."""
        ai = self.ai_gpu()
        draw = kwin_draw_pci()
        foreign = os.path.exists(ENV_FILE) and not has_managed_env()
        mon_off, desk = self.actual_state()

        def card(pci):
            return _("карті {a0}", a0=self.gpu_short(pci)) if pci else _("карті, яку обере система")

        def accent(text):
            return (f'<span style="color:{THEME["highlight"]}; font-weight:bold;">'
                    f"{escape(text)}</span>")

        now = card(draw) if draw else _("карті, яку система обрала за замовчуванням")
        lines = [escape(_("Зараз робочий стіл працює на {a0}.", a0=now))]

        if ai and self.chk_desktop.isChecked() != desk and not foreign:
            nxt = (self.next_draw_pci(self.desktop_order(ai))
                   if self.chk_desktop.isChecked() else None)
            lines.append(accent(_("Після «Застосувати» й повторного входу робочий стіл працюватиме "
                                  "на {a0}.", a0=card(nxt))))
        else:
            nxt = self.next_draw_pci()
            if nxt and nxt == draw:
                lines.append(escape(_("Після наступного входу робочий стіл і далі працюватиме на "
                                      "{a0}.", a0=card(nxt))))
            else:
                lines.append(escape(_("Після наступного входу робочий стіл працюватиме на {a0}.",
                                      a0=card(nxt))))
        if foreign:
            lines.append(escape(_("Файл {a0} створено не GPU Tinker, тому програма його не "
                                  "змінюватиме.", a0=ENV_FILE)))
        if ai and ai["conns"] and self.chk_monitors.isChecked() != mon_off:
            if self.chk_monitors.isChecked():
                text = _("Після «Застосувати» монітори карти {a0} буде одразу вимкнено.",
                         a0=ai["short"])
            else:
                text = _("Після «Застосувати» монітори карти {a0} буде одразу ввімкнено.",
                         a0=ai["short"])
            lines.append(accent(text))
        self.mode_label.setText("<br>".join(lines))

    # ---- сеанс прав root
    def ask_root(self):
        """Спитати під час запуску, якщо це ввімкнено в меню налаштувань."""
        if not self.settings.value(
                "root_prompt", self.settings.value("root_ask", True, type=bool), type=bool):
            return
        dlg = RootAskDialog(self)
        grant = dlg.exec() == QDialog.DialogCode.Accepted
        if grant:
            self.start_root_session()

    def toggle_root_session(self):
        if self.root.active:
            self.root.stop()
        else:
            self.start_root_session()

    def start_root_session(self):
        if self.root.proc is not None:
            return
        err = self.root.start()
        if err == "no-pkexec":
            self.set_status(_("Не знайдено pkexec (пакет polkit)."), "err")
        elif err == "no-python":
            self.set_status(_("Не знайдено системний python3, якому можна довірити запуск із "
                              "правами root."), "err")
        else:
            self.set_status(_("Очікуємо підтвердження в діалозі KDE…"))
        self._update_root_button()

    def on_root_started(self):
        self.set_status(_("Права root надано до закриття програми."), "ok")
        self._update_root_button()
        self.refresh_procs()

    def on_root_stopped(self, reason):
        self.root_procs = None
        self._root_scan_busy = False
        if reason == "cancelled":
            self.set_status(_("Дію скасовано: права адміністратора не надано."), "warn")
        elif reason:
            self.set_status(_("Сеанс прав root завершився несподівано."), "warn")
        elif not self._quitting:
            self.set_status(_("Права root відкликано."), "ok")
        self._update_root_button()
        self.refresh_procs()

    def _update_root_button(self):
        b = self.btn_root_session
        if self.root.active:
            b.setText(_("Відкликати права root"))
            b.setIcon(icon("security-low", "object-unlocked"))
            b.setToolTip(_("Завершити сеанс прав адміністратора. Далі кожна дія з правами "
                           "root знову питатиме пароль."))
        else:
            b.setText(_("Надати права root"))
            b.setIcon(icon("security-high", "dialog-password"))
            b.setToolTip(_("Один раз надати права адміністратора до закриття програми: повний "
                           "список процесів оновлюватиметься автоматично, а дії з правами root "
                           "не питатимуть пароль щоразу."))
        b.setEnabled(not self.root.starting)
        if hasattr(self, "btn_root"):
            self.btn_root.setVisible(not self.root.active)

    # ---- дії з правами root (неблокувальні)
    def run_root(self, args, on_done, wait_text=_("Очікуємо підтвердження в діалозі KDE…")):
        """Запустити команду через pkexec, не блокуючи інтерфейс.

        args[0] має бути перевіреним шляхом (trusted_executable). on_done отримує
        об’єкт із returncode/stdout/stderr; при скасуванні діалогу не викликається.
        Якщо права root надано на сеанс, команда йде через помічника без діалогу."""
        if self.root.active and args and args[0]:
            def via_helper(r):
                if r.denied:
                    self.set_status(_("Помічник root відхилив цю команду."), "err")
                    return
                on_done(r)
            self.root.request(args, via_helper)
            return
        pkexec = trusted_executable("pkexec")
        if not pkexec:
            self.set_status(_("Не знайдено pkexec (пакет polkit)."), "err")
            return
        if not args or not args[0]:
            self.set_status(_("Не знайдено системну програму для цієї дії."), "err")
            return
        if self.root_proc is not None:
            self.set_status(_("Спершу завершіть попередню дію в діалозі KDE."), "warn")
            return
        proc = QProcess(self)
        self.root_proc = proc

        def finished(code, _status):
            self.root_proc = None
            result = SimpleNamespace(
                returncode=code,
                stdout=bytes(proc.readAllStandardOutput()).decode("utf-8", "replace"),
                stderr=bytes(proc.readAllStandardError()).decode("utf-8", "replace"))
            proc.deleteLater()
            if code in (126, 127) and not result.stderr.strip():
                self.set_status(_("Дію скасовано: права адміністратора не надано."), "warn")
                return
            on_done(result)

        def failed(error):
            if error == QProcess.ProcessError.FailedToStart:
                self.root_proc = None
                self.set_status(_("Не вдалося запустити pkexec: {a0}",
                                  a0=proc.errorString()), "err")
                proc.deleteLater()

        proc.finished.connect(finished)
        proc.errorOccurred.connect(failed)
        self.set_status(wait_text)
        proc.start(pkexec, args)

    # ---- процеси
    def do_root_scan(self, quiet=False):
        py = system_python()
        if not py:
            self.set_status(_("Не знайдено системний python3, якому можна довірити запуск із "
                              "правами root."), "err")
            return
        script = os.path.abspath(collectors.__file__)

        def done(r):
            self._root_scan_busy = False
            if r.returncode != 0:
                self.set_status(_("Сканування з правами root не виконано ({a0}).",
                                  a0=last_error(r, True)), "warn")
                return
            try:
                data = {pci: [tuple(x) for x in lst] for pci, lst in json.loads(r.stdout).items()}
            except (ValueError, TypeError, AttributeError):
                self.set_status(_("Не вдалося прочитати результат сканування з правами root."),
                                "warn")
                return
            self.root_procs, self.root_ts = data, time.monotonic()
            if quiet:
                return
            self.set_status(_("Отримано повний список процесів; він актуальний {a0} хв.",
                              a0=self.ROOT_TTL // 60), "ok")
            self.proc_scanner.start()

        # -I: ізольований режим — без змінних PYTHON*, користувацьких site-packages
        # і каталогу скрипта в sys.path.
        self._root_scan_busy = quiet
        self.run_root([py, "-I", script, "--procs-json"], done)

    def root_fresh(self):
        return self.root_procs is not None and time.monotonic() - self.root_ts < self.ROOT_TTL

    def idle_nvidia_pcis(self):
        return {g["pci"] for g in self.data if g["driver"] == "nvidia" and g.get("util") == 0}

    @staticmethod
    def _set_util_cell(item, utilization):
        item.setText(4, f"{utilization:.0f}" if utilization is not None else "—")
        item.setData(4, SORT_ROLE, utilization if utilization is not None else -1.0)

    def refresh_procs(self):
        """Негайне оновлення таблиці (у фоні)."""
        self.proc_scanner.start()

    def on_procs(self, result):
        self.proc_scanner.finish()
        if isinstance(result, Exception):
            self.set_status(_("Помилка читання процесів: {a0}", a0=result), "err")
            return
        procs, engine_times, now = result
        if self.root.active and not self._root_scan_busy:
            self.do_root_scan(quiet=True)  # результат потрапить у наступне оновлення
        root_on = self.root_fresh()
        if root_on:
            procs = self.root_procs
        self.procs = procs
        self.process_util = engine_utilization(self._engine_prev, self._engine_prev_at,
                                               engine_times, now)
        self._engine_prev, self._engine_prev_at = engine_times, now
        self.process_util.update(self.nvidia_proc_util)
        for pci in self.idle_nvidia_pcis():
            for pid, _name, _mb in procs.get(pci, []):
                self.process_util[(pci, pid)] = 0.0
        self.fill_tree(procs, root_on)
        self.start_nvidia_pmon()

    def fill_tree(self, procs, root_on):
        names = {g["pci"]: g["short"] for g in self.data}
        sel = self.tree.currentItem()
        sel_key = (sel.data(0, Qt.ItemDataRole.UserRole), sel.text(2)) if sel else None
        scroll = self.tree.verticalScrollBar().value()
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        restore = None
        for pci, lst in procs.items():
            for pid, name, mb in lst:
                if mb < 1:  # шум: fd відкрито, але відеопам’ять фактично не використовується
                    continue
                item = ProcItem([names.get(pci, pci), name, str(pid), fmt_mb(mb), ""])
                item.setData(0, Qt.ItemDataRole.UserRole, pci)
                item.setData(2, SORT_ROLE, int(pid))
                item.setData(3, SORT_ROLE, float(mb))
                self._set_util_cell(item, self.process_util.get((pci, pid)))
                for column in (2, 3, 4):
                    item.setTextAlignment(column, align)
                self.tree.addTopLevelItem(item)
                if sel_key == (pci, str(pid)):
                    restore = item
        # Відеопам’ять, яку не вдається пов’язати з видимими процесами
        muted = QBrush(QColor(THEME["muted"]))
        for g in self.data:
            if g["used"] is None:
                continue
            diff = g["used"] - sum(mb for _, _, mb in procs.get(g["pci"], []))
            if diff <= 8:
                continue
            if not root_on and g["driver"] != "nvidia":
                note = _("інші процеси (видно лише з правами root)")
            else:
                note = _("без процесу (ядро, драйвер)")
            item = ProcItem([names.get(g["pci"], g["pci"]), note, "—", fmt_mb(diff), "—"])
            item.setData(0, Qt.ItemDataRole.UserRole, g["pci"])
            item.setData(3, SORT_ROLE, float(diff))
            item.setData(4, SORT_ROLE, -1.0)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            for column in range(5):
                item.setForeground(column, muted)
            font = item.font(1)
            font.setItalic(True)
            item.setFont(1, font)
            for column in (2, 3, 4):
                item.setTextAlignment(column, align)
            self.tree.addTopLevelItem(item)
        self.tree.setSortingEnabled(True)
        if restore is not None:
            self.tree.setCurrentItem(restore)
        self.tree.verticalScrollBar().setValue(scroll)
        self.btn_root.setText(_("Оновити повний список") if root_on else _("Показати всі процеси"))
        self.apply_proc_filter()
        self.update_kill_state()

    def apply_proc_filter(self):
        pci = self.filter_card.currentData()
        needle = self.filter_text.text().strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            hide = bool(pci) and item.data(0, Qt.ItemDataRole.UserRole) != pci
            if needle and not hide:
                hide = needle not in item.text(1).lower() and needle != item.text(2)
            item.setHidden(hide)

    def selected_pid(self):
        item = self.tree.currentItem()
        if not item or not item.isSelected() or item.isHidden():
            return None, None
        pid = to_int(item.text(2))
        return (pid, item.text(1)) if pid and pid > 0 else (None, None)

    def update_kill_state(self):
        self.btn_kill.setEnabled(self.selected_pid()[0] is not None)

    def on_tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None:
            return
        self.tree.setCurrentItem(item)
        pid, _name = self.selected_pid()
        if pid is None:
            return
        menu = QMenu(self)
        kill = menu.addAction(icon("process-stop"), _("Завершити процес"))
        copy = menu.addAction(icon("edit-copy"), _("Копіювати PID"))
        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if chosen is kill:
            self.kill_selected()
        elif chosen is copy:
            QGuiApplication.clipboard().setText(str(pid))

    def start_nvidia_pmon(self):
        if (not any(g["driver"] == "nvidia" for g in self.data)
                or not nvidia_driver_loaded()
                or self.nvidia_pmon.state() != QProcess.ProcessState.NotRunning):
            return
        self.nvidia_pmon.start("nvidia-smi", ["pmon", "-c", "1", "-s", "u"])

    def on_nvidia_pmon_finished(self, exit_code, _exit_status):
        if exit_code == 0:
            output = bytes(self.nvidia_pmon.readAllStandardOutput()).decode(
                "utf-8", errors="replace")
            self.nvidia_proc_util = nvidia_process_utilization(output, nvidia_pci_map())
        else:
            # nvidia-smi пише пояснення помилки в stdout, а не в stderr
            error = (bytes(self.nvidia_pmon.readAllStandardError())
                     + bytes(self.nvidia_pmon.readAllStandardOutput())).decode(
                "utf-8", errors="replace").strip()
            self.nvidia_proc_util = {}
            if not self._nvidia_pmon_warned:
                message = error.splitlines()[-1] if error else _("код завершення {a0}",
                                                                 a0=exit_code)
                self.set_status(_("Не вдалося прочитати завантаження процесів NVIDIA: {a0}",
                                  a0=message),
                                "warn")
                self._nvidia_pmon_warned = True
        nvidia_pcis = {g["pci"] for g in self.data if g["driver"] == "nvidia"}
        self.process_util = {key: value for key, value in self.process_util.items()
                             if key[0] not in nvidia_pcis}
        self.process_util.update(self.nvidia_proc_util)
        self.update_process_utilization_cells()

    def on_nvidia_pmon_error(self, _error):
        if not self._nvidia_pmon_warned:
            self.set_status(
                _("Не вдалося запустити nvidia-smi pmon: {a0}", a0=self.nvidia_pmon.errorString()),
                "warn")
            self._nvidia_pmon_warned = True

    def update_process_utilization_cells(self):
        idle = self.idle_nvidia_pcis()
        self.tree.setSortingEnabled(False)
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            pci = item.data(0, Qt.ItemDataRole.UserRole)
            pid = to_int(item.text(2))
            if not pci or pid is None:
                continue
            utilization = 0.0 if pci in idle else self.process_util.get((pci, pid))
            self._set_util_cell(item, utilization)
        self.tree.setSortingEnabled(True)

    # ---- завершення процесів
    @staticmethod
    def _proc_start(pid):
        """Час запуску процесу з /proc/PID/stat — щоб не сплутати з новим процесом
        із тим самим PID."""
        stat = read(f"/proc/{pid}/stat")
        fields = stat.rsplit(")", 1)[-1].split()
        return fields[19] if len(fields) > 19 else None

    def kill_selected(self):
        pid, name = self.selected_pid()
        if pid is None:
            self.set_status(_("Вибраний рядок не відповідає процесу, який можна завершити."), "warn")
            return
        if QMessageBox.question(self, _("Завершити процес"),
                                _("Завершити процес {a0} (PID {a1})?\n\nНезбережені дані цієї "
                                  "програми буде втрачено.", a0=name, a1=pid)) \
                != QMessageBox.StandardButton.Yes:
            return
        started = self._proc_start(pid)
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            self.set_status(_("Процес {a0} (PID {a1}) уже завершився.", a0=name, a1=pid), "ok")
            self.refresh_procs()
            return
        except PermissionError:
            self._kill_as_root(pid, name, "TERM")
            return
        except OSError as e:
            self.set_status(_("Не вдалося завершити {a0}: {a1}",
                              a0=name, a1=e.strerror or e), "err")
            return
        self.set_status(_("Процесу {a0} (PID {a1}) надіслано сигнал завершення.",
                          a0=name, a1=pid), "ok")
        QTimer.singleShot(3000, lambda: self._check_killed(pid, name, started))
        QTimer.singleShot(1500, self.refresh_procs)

    def _check_killed(self, pid, name, started):
        if started is None or self._proc_start(pid) != started:
            return  # завершився (або PID уже належить іншому процесу)
        if QMessageBox.question(
                self, _("Процес не відповідає"),
                _("Процес {a0} (PID {a1}) досі працює.\n\nЗавершити його примусово? Програма не "
                  "матиме змоги нічого зберегти.",
                  a0=name, a1=pid)) != QMessageBox.StandardButton.Yes:
            return
        try:
            os.kill(pid, signal.SIGKILL)
            self.set_status(_("Процес {a0} (PID {a1}) завершено примусово.", a0=name, a1=pid), "ok")
        except ProcessLookupError:
            self.set_status(_("Процес {a0} (PID {a1}) уже завершився.", a0=name, a1=pid), "ok")
        except PermissionError:
            self._kill_as_root(pid, name, "KILL")
            return
        except OSError as e:
            self.set_status(_("Не вдалося завершити {a0}: {a1}",
                              a0=name, a1=e.strerror or e), "err")
        QTimer.singleShot(1000, self.refresh_procs)

    def _kill_as_root(self, pid, name, sig):
        if QMessageBox.question(
                self, _("Недостатньо прав"),
                _("Процес {a0} (PID {a1}) належить іншому користувачу або системі.\n\nЗавершити "
                  "його з правами адміністратора?",
                  a0=name, a1=pid)) != QMessageBox.StandardButton.Yes:
            return

        def done(r):
            if r.returncode == 0:
                self.set_status(_("Процес {a0} (PID {a1}) завершено з правами root.",
                                  a0=name, a1=pid), "ok")
            else:
                self.set_status(_("Не вдалося завершити {a0}: {a1}",
                                  a0=name, a1=last_error(r)), "err")
            QTimer.singleShot(1500, self.refresh_procs)

        self.run_root([trusted_executable("kill", "/usr/bin/kill", "/bin/kill"),
                       f"-{sig}", str(pid)], done)

    # ---- вентилятор (AMD) і ліміт потужності (NVIDIA)
    def apply_fan(self, card):
        g = next((x for x in self.data if x["card"] == card), None)
        w = self.widgets.get(card, {})
        if not g or "fan_slider" not in w:
            return
        hw = g.get("hwmon")
        pwm_path, mode_path = f"{hw}/pwm1", f"{hw}/pwm1_enable"
        if not hw or not os.path.exists(pwm_path) or not os.path.exists(mode_path):
            self.set_status(_("Не знайдено pwm1 або pwm1_enable для керування вентилятором."),
                            "warn")
            return
        pwm_max = to_int(read(f"{hw}/pwm1_max"))
        if not pwm_max or pwm_max < 1:
            self.set_status(_("Не вдалося визначити максимальне значення PWM вентилятора."), "warn")
            return
        limits = fan_temp_limits(hw)
        if not limits:
            self.set_status(_("Не знайдено датчиків температури карти — без них захист вентилятора "
                              "неможливий, тому ручний режим не ввімкнено."), "err")
            return
        sh = system_sh()
        percent = w["fan_slider"].value()
        pwm_value = max(1, round(pwm_max * percent / 100))
        pairs = [f"{path}:{limit}" for path, limit in limits.items()]

        def done(r):
            if r.returncode == 0:
                lowest = min(limits.values()) // 1000
                self.set_status(_("Швидкість вентилятора: {a0} % (PWM {a1}/{a2}). Захист поверне "
                                  "авторежим за перегріву (від {a3} °C) або після завершення GPU "
                                  "Tinker.", a0=percent, a1=pwm_value, a2=pwm_max, a3=lowest), "ok")
                QTimer.singleShot(1200, self.scanner.start)
            else:
                self.set_status(_("Не вдалося встановити швидкість вентилятора: {a0}",
                                  a0=last_error(r)),
                                "warn")

        self.run_root([sh, "-c", FAN_MANUAL_SCRIPT, sh, mode_path, pwm_path, str(pwm_value),
                       str(os.getpid()), fan_guard_pidfile(card)] + pairs, done)

    def apply_fan_auto(self, card):
        g = next((x for x in self.data if x["card"] == card), None)
        hw = g.get("hwmon") if g else None
        if not hw or not os.path.exists(f"{hw}/pwm1_enable"):
            self.set_status(_("Не знайдено pwm1_enable, щоб повернути автоматичний режим."), "warn")
            return
        sh = system_sh()

        def done(r):
            if r.returncode == 0:
                self.set_status(_("Увімкнено автоматичне керування вентилятором."), "ok")
                QTimer.singleShot(1200, self.scanner.start)
            else:
                self.set_status(_("Не вдалося повернути автоматичний режим вентилятора: {a0}",
                                  a0=last_error(r)), "warn")

        self.run_root([sh, "-c", FAN_AUTO_SCRIPT, sh, f"{hw}/pwm1_enable"], done)

    def apply_power(self, card):
        g = next((x for x in self.data if x["card"] == card), None)
        w = self.widgets.get(card, {})
        if not g or "pwr_slider" not in w:
            return
        smi = trusted_executable("nvidia-smi")
        idx = nvidia_index(g["pci"])
        if not smi or idx is None:
            self.set_status(_("Не знайдено системний nvidia-smi або індекс GPU."), "warn")
            return
        val = w["pwr_slider"].value()

        def done(r):
            if r.returncode == 0:
                self.set_status(_("Встановлено ліміт потужності {a0} Вт. Він діятиме до "
                                  "перезавантаження комп’ютера.", a0=val), "ok")
                QTimer.singleShot(1200, self.scanner.start)
            else:
                self.set_status(_("Не вдалося встановити ліміт потужності ({a0}).",
                                  a0=last_error(r, True, 80)), "warn")

        self.run_root([smi, f"--id={idx}", f"--power-limit={val}"], done)

    # ---- метрики Intel (intel_gpu_top)
    def refresh_intel_metrics(self, card):
        g = next((x for x in self.data if x["card"] == card), None)
        w = self.widgets.get(card, {})
        if not g or "intel_lbl" not in w:
            return
        if not shutil.which("intel_gpu_top"):
            self.set_status(_("intel_gpu_top не встановлено, тому метрики Intel недоступні. "
                              "Встановіть пакет intel-gpu-tools."), "warn")
            return
        self.set_status(_("Читаємо метрики {a0} (intel_gpu_top)…", a0=g['short']))
        QApplication.processEvents()
        sample = intel_sample(intel_top_cmd(card))
        if sample is None:  # старі версії без -n: timeout обриває потік, беремо перший зразок
            sample = intel_sample(intel_top_cmd(card, n=False, secs=5))
        if sample is not None:
            self._intel_done(g, w, sample)
            return
        top = trusted_executable("intel_gpu_top")
        if not top:
            self.set_status(_("intel_gpu_top розташовано поза системними каталогами, тому "
                              "запускати його з правами root небезпечно."), "err")
            return
        setcap = trusted_executable("setcap")

        def run_as_root():
            timeout = trusted_executable("timeout", "/usr/bin/timeout")

            def done(r):
                sample = parse_intel_json(r.stdout)
                if sample is None:
                    self.set_status(_("intel_gpu_top не повернув даних ({a0}).",
                                      a0=last_error(r, True, 80)), "warn")
                    return
                self._intel_done(g, w, sample)

            self.run_root([timeout, "8", top, "-J", "-d", f"drm:/dev/dri/{card}", "-n", "1"],
                          done)

        if not setcap:
            run_as_root()
            return

        # Без root зазвичай заважає perf_event_paranoid/CAP_PERFMON: разово надаємо
        # CAP_PERFMON виконуваному файлу, далі метрики читаються без root.
        def setcap_done(r):
            if r.returncode == 0:
                sample = intel_sample(intel_top_cmd(card))
                if sample is not None:
                    self._intel_done(g, w, sample)
                    self.set_status(_("Дозвіл CAP_PERFMON надано — надалі метрики читатимуться без "
                                      "прав root."), "ok")
                    return
            run_as_root()

        self.run_root([setcap, "cap_perfmon+ep", top], setcap_done)

    def _intel_done(self, g, w, sample):
        if self._store_intel(g, w, sample):
            self.set_status(_("Метрики {a0}: {a1}", a0=g['short'], a1=w['intel_lbl'].text()), "ok")
        else:
            self.set_status(_("intel_gpu_top не повернув жодної метрики."), "warn")

    def _store_intel(self, g, w, sample):
        m = intel_metrics(sample)
        if not m:
            return False
        self.intel_cache[g["card"]] = m
        parts = []
        if m.get("util") is not None:
            parts.append(_("навантаження {a0:.0f} %", a0=m['util']))
        if m.get("freq") is not None:
            parts.append(_("частота {a0:.0f} МГц", a0=m['freq']))
        if m.get("power") is not None:
            parts.append(_("споживання {a0:.1f} Вт", a0=m['power']))
        if m.get("bw"):
            rd, wr, unit = m["bw"]
            parts.append(_("пам’ять: читання {a0:.0f}, запис {a1:.0f} {a2}", a0=rd, a1=wr, a2=unit))
        w["intel_lbl"].setText(" · ".join(parts) or _("немає даних"))
        if m.get("util") is not None:
            w["util"].setValue(int(max(0.0, min(100.0, m["util"]))))
            w["util"].setFormat(f"{m['util']:.0f} %")
        return True

    def tick_intel(self):
        """Асинхронне читання метрик Intel кожні INTEL_MS без root (потрібен CAP_PERFMON)."""
        if not shutil.which("intel_gpu_top"):
            return
        for g in self.data:
            card = g["card"]
            if g["vendor"] != "Intel" or "intel_lbl" not in self.widgets.get(card, {}):
                continue
            proc = self.intel_procs.get(card)
            if proc is None:
                proc = QProcess(self)
                proc.finished.connect(lambda *_, c=card: self.on_intel_finished(c))
                self.intel_procs[card] = proc
            elif proc.state() != QProcess.ProcessState.NotRunning:
                continue
            cmd = intel_top_cmd(card)
            proc.start(cmd[0], cmd[1:])

    def on_intel_finished(self, card):
        proc = self.intel_procs.get(card)
        g = next((x for x in self.data if x["card"] == card), None)
        w = self.widgets.get(card, {})
        if proc is None or g is None or "intel_lbl" not in w:
            return
        sample = parse_intel_json(bytes(proc.readAllStandardOutput()).decode(
            "utf-8", errors="replace"))
        if sample is None:
            # без CAP_PERFMON не читаємо; діалогами не засипаємо — підказка лише раз
            if not self._intel_hinted:
                self.set_status(_("Метрики Intel не читаються без прав root — натисніть «Оновити» "
                                  "в картці Intel (діалог KDE разово надасть дозвіл CAP_PERFMON)."), "warn")
                self._intel_hinted = True
            return
        self._store_intel(g, w, sample)

    # ---- дії над моніторами
    def enabled_outputs(self):
        return [n for g in self.data for n, e in g["conns"] if e]

    def toggle_one(self, name):
        for g in self.data:
            for n, e in g["conns"]:
                if n == name:
                    self.change([name], not e)
                    return

    def toggle_card(self, card, enable):
        for g in self.data:
            if g["card"] == card:
                self.change([n for n, e in g["conns"] if e != enable], enable)

    def change(self, names, enable):
        if not names:
            return True
        if not enable and not [n for n in self.enabled_outputs() if n not in names]:
            QMessageBox.warning(self, _("Неможливо вимкнути"),
                                _("Це вимкнуло б усі монітори. Залиште ввімкненим хоча б один."))
            self.set_status(_("Останній активний монітор вимкнути не можна."), "warn")
            return False
        errors = []
        for n in names:
            ok, msg = set_output(n, enable)
            if not ok:
                errors.append(f"{n}: {msg or _('невідома помилка')}")
        if errors:
            self.set_status(_("Помилка: ") + "; ".join(errors), "err")
        else:
            self.set_status(_("Увімкнено: {a0}.", a0=", ".join(names)) if enable
                            else _("Вимкнено: {a0}.", a0=", ".join(names)), "ok")
        QTimer.singleShot(800, self.scanner.start)
        return not errors

    def ask_logout(self, reason):
        box = QMessageBox(QMessageBox.Icon.Question, _("Потрібен повторний вхід"),
                          _("{a0} потрібно вийти із сесії та ввійти знову.\n\nПеред виходом "
                            "збережіть роботу у відкритих програмах.", a0=reason), parent=self)
        now = box.addButton(_("Вийти зараз"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(_("Пізніше"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is now:
            logout()

    # ---- застосування прапорців
    def apply_changes(self):
        ai = self.ai_gpu()
        if not ai:
            return
        want_mon_off = self.chk_monitors.isChecked()
        want_desktop = self.chk_desktop.isChecked()
        cfg = configured_ai_pci() == ai["pci"]
        others = [g for g in self.data if g is not ai]

        # Спершу перевіряємо, чи можна перенести робочий стіл, і лише потім щось змінюємо.
        if want_desktop and not cfg:
            if os.path.exists(ENV_FILE) and not has_managed_env():
                QMessageBox.warning(
                    self, _("Неможливо перенести робочий стіл"),
                    _("Файл {a0} уже існує, але створений не GPU Tinker, тому його не "
                      "змінено.\n\nПерейменуйте або видаліть його, якщо хочете, щоб цим "
                      "налаштуванням керувала GPU Tinker.", a0=ENV_FILE))
                return
            if not any(e for g in others for _, e in g["conns"]):
                QMessageBox.warning(
                    self, _("Неможливо перенести робочий стіл"),
                    _("До інших карт не підключено жодного ввімкненого монітора, тож робочому "
                      "столу нема де працювати."))
                return

        monitor_ok, monitor_msg = True, ""
        cur_all_off = not any(e for _, e in ai["conns"])
        if ai["conns"] and want_mon_off != cur_all_off:
            names = [n for n, e in ai["conns"] if e == want_mon_off]
            monitor_ok = self.change(names, not want_mon_off)
            monitor_msg = self.status.text().split(" · ", 1)[-1]

        env_changed = False
        if want_desktop and not cfg:
            try:
                write_env(ai["pci"], self.desktop_order(ai))
            except OSError as e:
                QMessageBox.critical(self, _("Не вдалося зберегти налаштування"), str(e))
                return
            env_changed = True
        elif not want_desktop and cfg:
            try:
                os.remove(ENV_FILE)
                env_changed = True
            except FileNotFoundError:
                pass
            except OSError as e:
                QMessageBox.critical(self, _("Не вдалося видалити налаштування"), str(e))
                return

        self.tick()
        self._actual = (self.ai_pci, self.actual_state())
        self.sync_checks()
        if not monitor_ok:
            self.set_status(_("Стан моніторів не змінено: {a0}", a0=monitor_msg), "warn")
        elif env_changed:
            self.set_status(_("Налаштування для наступного входу збережено.") if want_desktop
                            else _("Налаштування для наступного входу видалено."), "ok")
            self.ask_logout(_("Щоб перенести робочий стіл на іншу карту,") if want_desktop
                            else _("Щоб повернути робочий стіл на основну карту,"))

    def reset_all(self):
        if QMessageBox.question(
                self, _("Скинути все"),
                _("Увімкнути всі монітори й видалити налаштування GPU Tinker для наступного входу?")) != QMessageBox.StandardButton.Yes:
            return
        env_changed = False
        env_error = None
        if has_managed_env():
            try:
                os.remove(ENV_FILE)
                env_changed = True
            except FileNotFoundError:
                pass
            except OSError as e:
                env_error = str(e)
        disabled = [n for g in self.data for n, e in g["conns"] if not e]
        monitors_ok = self.change(disabled, True)
        self.tick()
        self._actual = (self.ai_pci, self.actual_state())
        self.sync_checks()
        if env_error:
            self.set_status(_("Не вдалося видалити налаштування: {a0}", a0=env_error), "err")
        elif not monitors_ok:
            pass  # change() уже показав помилку
        elif os.path.exists(ENV_FILE):
            self.set_status(_("Сторонній файл налаштувань залишено без змін."), "warn")
        else:
            self.set_status(_("Усе скинуто до стандартного стану."), "ok")
        if env_changed:
            self.ask_logout(_("Щоб повернути робочий стіл на основну карту,"))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("GPU Tinker")
    app.setDesktopFileName("gpu-tinker")
    app.setWindowIcon(app_icon())
    lang = None
    if "--lang" in sys.argv[1:-1]:
        lang = sys.argv[sys.argv.index("--lang") + 1]
    settings = QSettings("gpu-tinker", "gpu-tinker")
    set_language(detect_language(lang or settings.value("language")))
    install_qt_translations(app, language())
    app.setPalette(apply_kde_accent(app.palette()))
    THEME.update(build_theme(app.palette()))
    app.setStyleSheet(build_qss(THEME))
    deps = missing_deps(scan())
    if deps:
        dlg = DepsDialog(None, deps)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected():
            install_packages(dlg.selected())
    w = App()
    w.show()
    return app.exec()
