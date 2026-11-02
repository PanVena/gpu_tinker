"""Дії над системою: монітори (kscreen-doctor), налаштування KWin для наступного
входу, вихід із сесії, пакетний менеджер, команди з правами root."""
import os
import re
import shutil
import subprocess

from .i18n import _
from .collectors import drm_card_pci, norm_pci, read, run

ENV_FILE = os.path.expanduser("~/.config/plasma-workspace/env/gpu-ai-mode.sh")
ENV_MARKER = "# Створено gpu_tinker.py. Видаліть цей файл, щоб повернути стандартну поведінку."


def set_output(name, enable):
    try:
        r = subprocess.run(["kscreen-doctor", f"output.{name}.{'enable' if enable else 'disable'}"],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return r.returncode == 0, (r.stderr + r.stdout).strip()


# ------------------------------------------------------------ керування KWin
def kwin_env():
    """Значення KWIN_DRM_DEVICES у сесії ('' — не задано, None — не знайдено)."""
    for pid in run(["pidof", "kwin_wayland"]).split():
        try:
            with open(f"/proc/{pid}/environ", "rb") as f:
                for item in f.read().split(b"\0"):
                    if item.startswith(b"KWIN_DRM_DEVICES="):
                        return item.split(b"=", 1)[1].decode()
        except OSError:
            continue
    v = os.environ.get("KWIN_DRM_DEVICES")
    if v:
        return v
    me = os.getuid()
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            if os.stat(f"/proc/{name}").st_uid != me:
                continue
            with open(f"/proc/{name}/environ", "rb") as f:
                for item in f.read().split(b"\0"):
                    if item.startswith(b"KWIN_DRM_DEVICES="):
                        return item.split(b"=", 1)[1].decode()
        except OSError:
            continue
    return None


_KWIN_DRAW = ()  # кеш: змінна оточення KWin не змінюється до кінця сесії


def kwin_draw_pci():
    """PCI-адреса карти, на якій зараз працює KWin (None — не задано або не знайдено)."""
    global _KWIN_DRAW
    if _KWIN_DRAW == ():
        _KWIN_DRAW = _kwin_draw_pci()
    return _KWIN_DRAW


def _kwin_draw_pci():
    env = kwin_env()
    if not env:
        return None
    for part in env.split(":"):
        m = re.fullmatch(r"/dev/dri/card(\d+)", part.strip())
        pci = drm_card_pci(m.group(1)) if m else norm_pci(part)
        if pci:
            return pci
    return None


def configured_ai_pci():
    content = read(ENV_FILE)
    if not content.startswith(ENV_MARKER + "\n"):
        return None
    m = re.search(r"^# ai-gpu=(\S+)$", content, re.M)
    return m.group(1) if m else None


def configured_order():
    """Порядок карт (PCI) для KWin із файлу GPU Tinker; [] — файлу немає."""
    content = read(ENV_FILE)
    if not content.startswith(ENV_MARKER + "\n"):
        return []
    m = re.search(r"^for p in (.+); do$", content, re.M)
    return m.group(1).split() if m else []


def has_managed_env():
    return read(ENV_FILE).startswith(ENV_MARKER + "\n")


def write_env(ai_pci, order):
    os.makedirs(os.path.dirname(ENV_FILE), exist_ok=True)
    with open(ENV_FILE, "w") as f:
        f.write(
            f"{ENV_MARKER}\n"
            f"# ai-gpu={ai_pci}\n"
            f"for p in {' '.join(order)}; do\n"
            '  d=$(readlink -f "/dev/dri/by-path/pci-$p-card")\n'
            '  [ -e "$d" ] && L="${L:+$L:}$d"\n'
            "done\n"
            '[ -n "$L" ] && export KWIN_DRM_DEVICES="$L"\n'
            "unset L p d\n")


def logout():
    r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.Shutdown",
                        "--object-path", "/Shutdown", "--method", "org.kde.Shutdown.logout"],
                       capture_output=True, text=True)
    if r.returncode != 0 and os.environ.get("XDG_SESSION_ID"):
        subprocess.run(["loginctl", "terminate-session", os.environ["XDG_SESSION_ID"]])


def missing_deps(gpus):
    """[(пакет, інструмент, опис)] — не встановлені інструменти, без яких
    функції програми обмежені (залежно від виявлених карт)."""
    deps = []
    if not shutil.which("kscreen-doctor"):
        deps.append(("kscreen", "kscreen-doctor", _("увімкнення й вимкнення моніторів")))
    if not shutil.which("lspci"):
        deps.append(("pciutils", "lspci", _("назви відеокарт")))
    if any(g["driver"] == "nvidia" for g in gpus) and not shutil.which("nvidia-smi"):
        deps.append(("nvidia", "nvidia-smi", _("метрики й процеси NVIDIA (пропрієтарний драйвер)")))
    if any(g["vendor"] == "Intel" for g in gpus) and not shutil.which("intel_gpu_top"):
        deps.append(("intel-gpu-tools", "intel_gpu_top", _("метрики Intel")))
    return deps


# ------------------------------------------------- команди з правами root
def trusted_executable(name, *fallbacks):
    """Шлях до виконуваного файлу, який безпечно запускати з правами root.

    Підходить лише файл, що належить root і в який не можуть писати інші (так само —
    його каталог). Інакше будь-яка програма користувача могла б підмінити файл і
    отримати права root після введення пароля. Наприклад, `python3` з pyenv у
    домашній теці не підходить — тоді береться системний /usr/bin/python3."""
    candidates = [shutil.which(name)] + list(fallbacks)
    for path in candidates:
        if not path:
            continue
        real = os.path.realpath(path)
        try:
            st, dst = os.stat(real), os.stat(os.path.dirname(real))
        except OSError:
            continue
        if (st.st_uid == 0 and not st.st_mode & 0o022
                and dst.st_uid == 0 and not dst.st_mode & 0o022
                and os.access(real, os.X_OK)):
            return real
    return None


def system_python():
    return trusted_executable("python3", "/usr/bin/python3", "/bin/python3")


def system_sh():
    return trusted_executable("sh", "/usr/bin/sh", "/bin/sh")


# Ручний режим вентилятора. Скрипт виконується через pkexec: вмикає ручний режим,
# записує PWM і запускає у фоні сторожа, який повертає автоматичний режим, щойно
# 1) будь-який датчик карти досягне порогу (критична температура мінус 15 °C) або
# 2) GPU Tinker завершиться (зокрема аварійно).
# Сторож сам завершується, якщо режим змінили ззовні; новий сторож замінює старий.
# Виклик: sh -c FAN_MANUAL_SCRIPT <шлях до sh> pwm1_enable pwm1 значення_PWM
# PID_GPU_Tinker файл_PID_сторожа «датчик:поріг_м°C»…  ($0 — шлях до sh: ним
# запускається сторож).
FAN_MANUAL_SCRIPT = r'''
mode_path=$1; pwm_path=$2; value=$3; gui_pid=$4; pidfile=$5
shift 5
old=$(cat "$mode_path") || exit 1
printf '1\n' > "$mode_path" || exit 1
[ "$(cat "$mode_path")" = 1 ] || {
    printf 'Драйвер не ввімкнув ручний режим вентилятора\n' >&2
    printf '%s\n' "$old" > "$mode_path"; exit 1; }
if ! printf '%s\n' "$value" > "$pwm_path"; then
    printf '%s\n' "$old" > "$mode_path" ||
        printf 'Не вдалося відновити попередній режим вентилятора\n' >&2
    exit 1
fi
old_guard=$(cat "$pidfile" 2>/dev/null) &&
    grep -qa gpu-tinker-fan-guard "/proc/$old_guard/cmdline" 2>/dev/null &&
    kill "$old_guard"
setsid "$0" -c '
    mode_path=$1; gui_pid=$2; pidfile=$3; shift 3
    echo $$ > "$pidfile"
    while sleep 2; do
        [ "$(cat "$mode_path" 2>/dev/null)" = 1 ] || break
        hot=
        for pair in "$@"; do
            t=$(cat "${pair%:*}" 2>/dev/null) && [ "$t" -ge "${pair##*:}" ] 2>/dev/null && hot=1
        done
        if [ -n "$hot" ] || ! kill -0 "$gui_pid" 2>/dev/null; then
            printf "2\n" > "$mode_path"
            break
        fi
    done
    rm -f "$pidfile"
' gpu-tinker-fan-guard "$mode_path" "$gui_pid" "$pidfile" "$@" \
    </dev/null >/dev/null 2>&1 &
exit 0
'''

# Повернення автоматичного режиму; сторож завершиться сам, побачивши зміну режиму.
FAN_AUTO_SCRIPT = r'''
printf '2\n' > "$1" || exit 1
[ "$(cat "$1")" = 2 ] || {
    printf 'Драйвер не повернув автоматичний режим вентилятора\n' >&2; exit 1; }
'''


def fan_guard_pidfile(card):
    return f"/run/gpu-tinker-fan-{card}.pid"
