
"""Спільні елементи інтерфейсу: тема, допоміжні віджети, діалог залежностей."""
import configparser
import os
import subprocess
from collections import deque
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QPointF, Qt, QTranslator
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel,
                               QMessageBox, QPushButton, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .i18n import N_, _
from .system import trusted_executable

ROOT_HINT = N_("Потрібні права адміністратора — з’явиться системний діалог автентифікації.")
RT_STATES = {"active": N_("активна"), "suspended": N_("у режимі сну"),
             "suspending": N_("переходить у сон"), "resuming": N_("виходить зі сну")}
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
THEME = {}
APP_ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "gpu-tinker-icon.png"


def kde_accent_color():
    """Accent color chosen in KDE System Settings, or None if unavailable."""
    if "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"):
        return None
    config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    settings = configparser.ConfigParser(interpolation=None)
    try:
        settings.read(os.path.join(config_home, "kdeglobals"), encoding="utf-8")
        components = [int(value.strip()) for value in settings.get("General", "AccentColor").split(",")]
    except (configparser.Error, OSError, ValueError):
        return None
    if len(components) != 3 or any(not 0 <= value <= 255 for value in components):
        return None
    return "#{:02x}{:02x}{:02x}".format(*components)


def apply_kde_accent(palette):
    accent = kde_accent_color()
    if accent:
        palette.setColor(QPalette.ColorGroup.All, QPalette.ColorRole.Highlight, QColor(accent))
    return palette


def build_theme(pal):
    """Кольори інтерфейсу на основі системної палітри."""
    win = pal.color(QPalette.ColorRole.Window)
    dark = win.lightness() < 128
    panel_bg = win.lighter(115) if dark else win.darker(106)
    return {
        "dark": dark,
        "border": pal.color(QPalette.ColorRole.Mid).name(),
        "panel_bg": panel_bg.name(),
        "muted": pal.color(QPalette.ColorRole.PlaceholderText).name(),
        "text": pal.color(QPalette.ColorRole.Text).name(),
        "highlight": pal.color(QPalette.ColorRole.Highlight).name(),
        "hl_text": pal.color(QPalette.ColorRole.HighlightedText).name(),
        "ok": "#81c995" if dark else "#2e7d32",
        "warn": "#ffab40" if dark else "#b26a00",
        "err": "#ff6e6e" if dark else "#c62828",
    }


def build_qss(t):
    return f"""
    QGroupBox {{
        border: 1px solid {t['border']};
        border-radius: 8px;
        margin-top: 12px;
        padding: 10px 10px 8px 10px;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 12px;
        padding: 0 6px;
        font-weight: bold;
    }}
    QGroupBox#card[selected="true"] {{ border: 2px solid {t['highlight']}; }}
    QGroupBox#card[selected="true"]::title {{ color: {t['highlight']}; }}
    QWidget {{ selection-background-color: {t['highlight']}; selection-color: {t['hl_text']}; }}
    QLabel#desc {{ color: {t['muted']}; }}
    QLabel#section {{ font-weight: bold; padding-top: 4px; }}
    QLabel#badge {{
        color: {t['hl_text']};
        background: {t['highlight']};
        border-radius: 4px;
        padding: 1px 6px;
    }}
    QLabel#mode {{
        background: {t['panel_bg']};
        border-radius: 6px;
        padding: 6px 8px;
    }}
    QTreeWidget {{ alternate-background-color: {t['panel_bg']}; }}
    QTreeWidget::item:selected {{
        background: {t['highlight']};
        color: {t['hl_text']};
    }}
    QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
        background-color: {t['highlight']};
        border-color: {t['highlight']};
    }}
    QSlider::sub-page:horizontal {{ background: {t['highlight']}; }}
    QSlider::handle:horizontal {{
        background: {t['highlight']};
        border: 1px solid {t['highlight']};
    }}
    QPushButton:default {{ border: 1px solid {t['highlight']}; }}
    QPushButton:focus, QComboBox:focus, QLineEdit:focus {{
        border: 1px solid {t['highlight']};
    }}
    QProgressBar {{
        border: 1px solid {t['border']};
        border-radius: 5px;
        text-align: center;
        min-height: 18px;
    }}
    QProgressBar::chunk {{ background: {t['highlight']}; border-radius: 4px; }}
    QProgressBar[level="high"]::chunk {{ background: {t['warn']}; }}
    QProgressBar[level="full"]::chunk {{ background: {t['err']}; }}
    """


def icon(*names):
    for n in names:
        ic = QIcon.fromTheme(n)
        if not ic.isNull():
            return ic
    return QIcon()


def app_icon():
    """Повертає іконку GPU Tinker із каталогу проєкту."""
    ic = QIcon(str(APP_ICON_PATH))
    if not ic.isNull():
        return ic
    return icon("video-display", "computer")


def label(text="", obj=None, wrap=False):
    lbl = QLabel(text)
    if obj:
        lbl.setObjectName(obj)
    lbl.setWordWrap(wrap)
    return lbl


def root_button(text, tip):
    """Кнопка дії, що потребує root (pkexec): значок щита й пояснення в підказці."""
    btn = QPushButton(text)
    btn.setIcon(icon("security-high", "dialog-password"))
    btn.setToolTip(f"{tip}\n{_(ROOT_HINT)}")
    return btn


def repolish(widget, prop, value):
    """Змінити динамічну властивість для QSS і перемалювати лише за потреби."""
    if widget.property(prop) != value:
        widget.setProperty(prop, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def fmt_mb(mb):
    return _("{a0:.1f} ГБ", a0=mb / 1024) if mb >= 1024 else _("{a0:.0f} МБ", a0=mb)


def last_error(r, first=False, limit=120):
    lines = (r.stderr or r.stdout or "").strip().splitlines()
    if not lines:
        return _("код завершення {a0}", a0=r.returncode)
    # повідомлення наших shell-скриптів (system.py) теж перекладаються
    return _((lines[0] if first else lines[-1])[:limit])


class ProcItem(QTreeWidgetItem):
    """Рядок таблиці процесів із числовим сортуванням (ключ у SORT_ROLE)."""

    def __lt__(self, other):
        tree = self.treeWidget()
        col = tree.sortColumn() if tree else 0
        a, b = self.data(col, SORT_ROLE), other.data(col, SORT_ROLE)
        if a is not None and b is not None:
            return a < b
        return self.text(col).lower() < other.text(col).lower()


class DepsDialog(QDialog):
    """Стартовий діалог: вибір відсутніх інструментів для встановлення."""

    def __init__(self, parent, deps):
        super().__init__(parent)
        self.setWindowTitle(_("GPU Tinker — відсутні інструменти"))
        self.setMinimumWidth(480)
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.addWidget(label(
            _("Деякі системні інструменти не встановлено, тому частина функцій (керування "
              "моніторами, метрики GPU, процеси у відеопам’яті) працюватиме обмежено. Позначте, що "
              "встановити:"), wrap=True))
        self.checks = {}
        for pkg, tool, desc in deps:
            chk = QCheckBox(f"{tool} — {desc}")
            chk.setToolTip(_("Пакет: {a0}", a0=pkg))
            chk.setChecked(True)
            chk.toggled.connect(self._update)
            self.checks[pkg] = chk
            root.addWidget(chk)
        root.addWidget(label(_(ROOT_HINT), "desc", wrap=True))
        buttons = QDialogButtonBox()
        self.btn_install = buttons.addButton(_("Встановити"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_install.setIcon(icon("run-install", "download", "system-software-install"))
        self.btn_install.setDefault(True)
        buttons.addButton(_("Пропустити"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _update(self):
        self.btn_install.setEnabled(bool(self.selected()))

    def selected(self):
        return [p for p, c in self.checks.items() if c.isChecked()]


class RootAskDialog(QDialog):
    """Запит на права root для всього сеансу (показується під час запуску)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(_("GPU Tinker — права адміністратора"))
        self.setMinimumWidth(480)
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.addWidget(label(
            _("Надати GPU Tinker права адміністратора на цей сеанс? Пароль знадобиться один "
              "раз, а не для кожної дії окремо. З ними програма:"), wrap=True))
        root.addWidget(label(
            _("• показує процеси всіх користувачів у відеопам’яті й оновлює їх автоматично;\n"
              "• завершує чужі процеси, керує вентилятором і лімітом потужності без повторного "
              "пароля."), wrap=True))
        root.addWidget(label(
            _("Права діють, доки програма відкрита, і лише для цих дій. Надати їх пізніше можна "
              "кнопкою «Надати права root» унизу вікна."), "desc", wrap=True))
        buttons = QDialogButtonBox()
        grant = buttons.addButton(_("Надати"), QDialogButtonBox.ButtonRole.AcceptRole)
        grant.setIcon(icon("security-high", "dialog-password"))
        grant.setDefault(True)
        buttons.addButton(_("Не зараз"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)


def install_packages(pkgs):
    """Встановити пакети через пакетний менеджер (root — діалог KDE). True/False."""
    pm = pm_path = None
    args = []
    for name, a in (("dnf", ["install", "-y"]), ("yum", ["install", "-y"]),
                    ("apt-get", ["install", "-y"]),
                    ("zypper", ["install", "--non-interactive"])):
        pm_path = trusted_executable(name)
        if pm_path:
            pm, args = name, a
            break
    pkexec = trusted_executable("pkexec")
    title = _("Не вдалося встановити")
    if not pkexec:
        QMessageBox.critical(None, title, _("Не знайдено pkexec (пакет polkit)."))
        return False
    if not pm:
        QMessageBox.critical(None, title,
                             _("Не знайдено жодного підтримуваного пакетного менеджера (dnf, yum, "
                               "apt, zypper)."))
        return False
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        r = subprocess.run([pkexec, pm_path] + args + pkgs,
                           capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        QMessageBox.critical(None, title, str(e))
        return False
    finally:
        QGuiApplication.restoreOverrideCursor()
    if r.returncode != 0:
        err = (r.stderr or r.stdout).strip()
        if not err or r.returncode in (126, 127):  # діалог KDE скасовано або доступ заборонено
            QMessageBox.information(None, _("Скасовано"), _("Встановлення скасовано."))
        else:
            tail = "\n".join(err.splitlines()[-5:])
            QMessageBox.critical(None, title, _("{a0} завершився з помилкою:\n\n{a1}",
                                                a0=pm, a1=tail))
        return False
    QMessageBox.information(None, _("Готово"), _("Встановлено: ") + ", ".join(pkgs))
    return True


def install_qt_translations(app, lang):
    """Переклад стандартних кнопок Qt («Так», «Ні», «Скасувати»…) для мови lang."""
    if lang == "en":
        return  # Qt англійською за замовчуванням
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    for name in ("qtbase", "qt"):
        tr = QTranslator(app)
        if tr.load(QLocale(lang), name, "_", path):
            app.installTranslator(tr)
            return




class Sparkline(QWidget):
    """Міні-графік останніх значень навантаження та заповненості відеопам’яті (0–100 %)."""

    def __init__(self, points=90, parent=None):
        super().__init__(parent)
        self.util = deque(maxlen=points)
        self.vram = deque(maxlen=points)
        self.points = points
        self.setMinimumHeight(34)
        self.setMaximumHeight(34)

    def add(self, util, vram):
        self.util.append(util)
        self.vram.append(vram)
        self.update()

    def _line(self, painter, values, color, width):
        if len(values) < 2:
            return
        w, h = self.width() - 2, self.height() - 4
        step = w / (self.points - 1)
        x0 = 1 + w - step * (len(values) - 1)
        pts = [QPointF(x0 + i * step, 2 + h - h * max(0.0, min(100.0, v or 0)) / 100)
               for i, v in enumerate(values)]
        painter.setPen(QPen(QColor(color), width))
        painter.drawPolyline(pts)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(THEME.get("panel_bg", "#808080")))
        p.drawRoundedRect(self.rect(), 4, 4)
        self._line(p, self.vram, THEME.get("muted", "#888888"), 1.2)
        self._line(p, self.util, THEME.get("highlight", "#3daee9"), 1.6)
        p.end()
