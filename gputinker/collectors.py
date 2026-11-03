"""Збір даних про відеокарти: назви, метрики, монітори, процеси у відеопам’яті.

Модуль використовує лише стандартну бібліотеку Python: його запускає й root-сканування
(`python3 -I collectors.py --procs-json`), тож він не повинен імпортувати PySide6
чи інші модулі пакета.
"""
import fcntl
import glob
import json
import os
import re
import shutil
import struct
import subprocess
import sys

DRM = "/sys/class/drm"
VENDORS = {"0x1002": "AMD", "0x10de": "NVIDIA", "0x8086": "Intel"}
UNITS = {"B": 1 / 2**20, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}


# ---------------------------------------------------------------- утиліти
def read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def run(cmd, timeout=5):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def norm_pci(s):
    """Нормалізувати PCI-адресу до формату DDDD:BB:DD.F, як у /sys/devices.

    Приймає адреси з lspci/nvidia-smi ('00000000:04:00.0'), drm-pdev
    ('0000:03:00.0' або '/dev/dri/by-path/pci-04:00.0-card')."""
    if not s:
        return None
    m = re.search(r"pci-([0-9a-fA-F]{1,8}):([0-9a-fA-F]{2}):([0-9a-fA-F]{2})\.(\d)", s)
    if not m:
        m = re.fullmatch(r"([0-9a-fA-F]{1,8}):([0-9a-fA-F]{2}):([0-9a-fA-F]{2})\.(\d)", s.strip())
    if not m:
        return None
    dom, bus, dev, fn = m.groups()
    try:
        return f"{int(dom, 16):04x}:{bus.lower()}:{dev.lower()}.{fn}"
    except ValueError:
        return None


def drm_card_pci(n):
    """/dev/dri/cardN -> PCI-адреса (останній сегмент realpath /sys/class/drm/cardN/device)."""
    try:
        real = os.path.realpath(f"/sys/class/drm/card{n}/device")
    except OSError:
        return None
    return norm_pci(real.rsplit("/", 1)[-1])


_NAME_CACHE = {}


def gpu_name(pci):
    """Назва GPU з lspci (кешується: назва карти не змінюється)."""
    if pci not in _NAME_CACHE:
        parts = re.findall(r'"([^"]*)"', run(["lspci", "-s", pci, "-mm"]))
        _NAME_CACHE[pci] = parts[2] if len(parts) >= 3 else pci
    return _NAME_CACHE[pci]


def short_name(full):
    """Коротка назва для комбо/заголовків: 'GM107GL [Quadro K620]' -> 'Quadro K620'."""
    m = re.search(r"\[([^\]]+)\]", full)
    if m:
        return m.group(1).split("/")[0].strip()
    return full


def nvidia_stats():
    """{'0000:04:00.0': {name,used,total,util,temp,power,pwr_limit,pwr_min,pwr_max}}"""
    res = {}
    q = ("pci.bus_id,name,memory.used,memory.total,utilization.gpu,temperature.gpu,"
         "power.draw,power.limit,power.min_limit,power.max_limit")
    for line in run(["nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader,nounits"]).splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) == 10:
            pci = norm_pci(p[0])
            if pci:
                res[pci] = {
                    "name": p[1], "used": to_int(p[2]), "total": to_int(p[3]),
                    "util": to_float(p[4]), "temp": to_float(p[5]), "power": to_float(p[6]),
                    "pwr_limit": to_float(p[7]), "pwr_min": to_float(p[8]),
                    "pwr_max": to_float(p[9])}
    return res


def nvidia_index(pci):
    """Індекс GPU для nvidia-smi --id за PCI-адресою."""
    for line in run(["nvidia-smi", "--query-gpu=index,pci.bus_id",
                     "--format=csv,noheader"]).splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) == 2 and norm_pci(p[1]) == pci:
            return p[0]
    return None


def nvidia_pci_map():
    """{індекс nvidia-smi: PCI-адреса}."""
    res = {}
    for line in run(["nvidia-smi", "--query-gpu=index,pci.bus_id",
                     "--format=csv,noheader"]).splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) == 2:
            pci = norm_pci(p[1])
            if pci:
                res[p[0]] = pci
    return res


def kscreen_modes():
    """{назва виходу: активний режим, напр. '2560×1440@60'} через kscreen-doctor."""
    modes = parse_kscreen_json(run(["kscreen-doctor", "-j"], timeout=10))
    if modes is not None:
        return modes
    return parse_kscreen_text(run(["kscreen-doctor", "-o"], timeout=10))


def parse_kscreen_json(out):
    """Режими ввімкнених виходів із `kscreen-doctor -j`; None — вивід не розібрано."""
    try:
        outputs = json.loads(out).get("outputs")
    except (ValueError, AttributeError):
        return None
    if not isinstance(outputs, list):
        return None
    res = {}
    for o in outputs:
        if not isinstance(o, dict) or not o.get("enabled"):
            continue
        mode = next((m for m in o.get("modes") or []
                     if isinstance(m, dict) and m.get("id") == o.get("currentModeId")), None)
        size = (mode or {}).get("size") or {}
        rate = to_float((mode or {}).get("refreshRate"))
        if o.get("name") and size.get("width") and size.get("height") and rate:
            res[o["name"]] = f"{size['width']}×{size['height']}@{round(rate)}"
    return res


def parse_kscreen_text(out):
    """Запасний розбір текстового виводу `kscreen-doctor -o` (старі версії без -j)."""
    if not out:
        return {}
    txt = re.sub(r"\x1b\[[0-9;]*m", "", out)
    res, name, enabled = {}, None, False
    for line in txt.splitlines():
        s = line.strip()
        m = re.match(r"Output:\s*\d+\s+(\S+)", s)
        if m:
            name = m.group(1)
            enabled = False
            continue
        if name and s == "enabled":
            enabled = True
            continue
        if name and enabled and s.startswith("Modes:"):
            mm = re.search(r"(\d+)x(\d+)@([\d.]+)\*", s)
            if mm:
                res[name] = f"{mm.group(1)}×{mm.group(2)}@{int(round(float(mm.group(3))))}"
    return res


def nvidia_driver_loaded():
    """Чи завантажено пропрієтарний драйвер NVIDIA. Без нього (nouveau, драйвер не
    зібрано під поточне ядро) nvidia-smi лише завершується з кодом 9."""
    return os.path.exists("/proc/driver/nvidia/version") and bool(shutil.which("nvidia-smi"))


def nvidia_apps():
    """{pci: {pid: (назва, VRAM_МБ)}} — усі процеси NVIDIA з VRAM:
    обчислювальні (C/C+G) та графічні OpenGL/EGL-контексти (G)."""
    res = {}
    if not nvidia_driver_loaded():
        return res
    idx_to_pci = nvidia_pci_map()
    row_re = re.compile(r"^\|\s*(\d+)\s+N/A\s+N/A\s+(\d+)\s+(?:C\+G|C|G)\s+(.+?)\s+([0-9]+)MiB\s*\|$")
    for line in run(["nvidia-smi"]).splitlines():
        m = row_re.match(line)
        if not m:
            continue
        idx, pid, name, used = m.groups()
        pci = idx_to_pci.get(idx)
        if not pci:
            continue
        mb = float(used)
        short = read(f"/proc/{pid}/comm", "") or name.split("/")[-1] or "?"
        d = res.setdefault(pci, {})
        prev = d.get(pid)
        d[pid] = (prev[0], prev[1] + mb) if prev else (short, mb)
    return res


_AMD_NAMES = None


def amdgpu_names():
    """{pci: точна назва GPU} через amdgpu_top -d -J (якщо встановлено; кешується)."""
    global _AMD_NAMES
    if _AMD_NAMES is None:
        _AMD_NAMES = _amdgpu_names()
    return _AMD_NAMES


def _amdgpu_names():
    res = {}
    if not shutil.which("amdgpu_top"):
        return res
    try:
        r = subprocess.run(["amdgpu_top", "-d", "-J"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return res
    if r.returncode != 0:
        return res
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return res
    for dev in data if isinstance(data, list) else [data]:
        if not isinstance(dev, dict):
            continue
        pci = norm_pci(str(dev.get("PCI", "")))
        name = dev.get("DeviceName")
        if pci and name:
            res[pci] = str(name)
    return res


def intel_top_cmd(card, n=True, secs=8):
    """Команда для одного зразка `intel_gpu_top -J` карти card.

    -n 1 — чистий вихід після одного зразка (коректний JSON); старі версії
    не мають -n, тоді timeout обриває потік і розбирається перший повний об’єкт."""
    top = shutil.which("intel_gpu_top")
    t = shutil.which("timeout") or "/usr/bin/timeout"
    cmd = [t, str(secs), top, "-J", "-d", f"drm:/dev/dri/{card}"]
    if n:
        cmd += ["-n", "1"]
    return cmd


def intel_sample(cmd):
    """Перший JSON-зразок `intel_gpu_top -J` як dict; None — не вдалося."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_intel_json(r.stdout)


def parse_intel_json(out):
    """Перший повний JSON-об’єкт із виводу intel_gpu_top; None — не вдалося."""
    out = out or ""
    i = out.find("{")
    if i < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(out[i:])
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def intel_metrics(sample):
    """{'util': %, 'freq': МГц, 'power': Вт, 'bw': (read, write, unit)} з JSON-зразка."""
    m = {}
    busy = [to_float(e.get("busy")) for e in (sample.get("engines") or {}).values()
            if isinstance(e, dict)]
    busy = [b for b in busy if b is not None]
    if busy:
        m["util"] = max(busy)
    f = sample.get("frequency") or {}
    freq = to_float(f.get("actual"))
    if freq is None:
        freq = to_float(f.get("requested"))
    if freq is not None:
        m["freq"] = freq
    p = sample.get("power") or {}
    pw = to_float(p.get("GPU"))
    if pw is None:
        pw = to_float(p.get("Package"))
    if pw is not None:
        m["power"] = pw
    imc = sample.get("imc-bandwidth") or {}
    rd, wr = to_float(imc.get("reads")), to_float(imc.get("writes"))
    unit = str(imc.get("unit") or "").strip()
    if rd is not None and wr is not None:
        m["bw"] = (rd, wr, unit)
    return m


def hwmon_dir(dev):
    """Перший каталог hwmon пристрою (None — немає)."""
    return next(iter(sorted(glob.glob(f"{dev}/hwmon/hwmon*"))), None)


def fan_temp_limits(hwdir):
    """{temp*_input: поріг у м°C}, після якого захист вентилятора вмикає авторежим.

    Поріг — критична температура датчика (temp*_crit) мінус 15 °C; якщо її немає —
    85 °C (edge), 100 °C (junction), 95 °C (mem)."""
    defaults = {"junction": 100000, "mem": 95000}
    limits = {}
    for path in sorted(glob.glob(f"{hwdir}/temp*_input")):
        base = path[:-len("_input")]
        crit = to_int(read(f"{base}_crit"))
        if crit and crit > 30000:
            limits[path] = crit - 15000
        else:
            limits[path] = defaults.get(read(f"{base}_label"), 85000)
    return limits


def hwmon_value(dev, names, scale):
    for n in names:
        for path in glob.glob(f"{dev}/hwmon/hwmon*/{n}"):
            v = to_int(read(path))
            if v is not None:
                return v / scale
    return None


# struct drm_nouveau_getparam { u64 param; u64 value; }; DRM_IOWR(DRM_COMMAND_BASE + 0x00, …)
NOUVEAU_GETPARAM_IOCTL = 0xC0106440
NOUVEAU_GETPARAM_FB_SIZE = 8
NOUVEAU_GETPARAM_VRAM_USED = 19  # ядро 6.8+


def _nouveau_getparam(fd, param):
    buf = bytearray(struct.pack("QQ", param, 0))
    fcntl.ioctl(fd, NOUVEAU_GETPARAM_IOCTL, buf)
    return struct.unpack("QQ", buf)[1]


def nouveau_vram(dev):
    """(зайнято, усього) VRAM у МіБ для nouveau через ioctl на render-вузлі.

    nouveau не має mem_info_* у sysfs і не пише drm-memory-vram у fdinfo, але
    NOUVEAU_GETPARAM доступний без root. Приспану карту не чіпаємо — відкриття
    вузла її розбудило б. Якщо ядро не знає VRAM_USED, повертає (None, усього)."""
    if read(f"{dev}/power/runtime_status") == "suspended":
        return None, None
    nodes = sorted(glob.glob(f"{dev}/drm/renderD*"))
    if not nodes:
        return None, None
    try:
        fd = os.open(f"/dev/dri/{os.path.basename(nodes[0])}", os.O_RDWR | os.O_CLOEXEC)
    except OSError:
        return None, None
    try:
        try:
            total = _nouveau_getparam(fd, NOUVEAU_GETPARAM_FB_SIZE) // 2**20
        except OSError:
            return None, None
        try:
            used = _nouveau_getparam(fd, NOUVEAU_GETPARAM_VRAM_USED) // 2**20
        except OSError:
            used = None
        return used, total
    finally:
        os.close(fd)


def edid_monitor_name(connector):
    try:
        with open(f"{connector}/edid", "rb") as f:
            edid = f.read(128)
    except OSError:
        return None
    if len(edid) < 128 or edid[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    for offset in range(54, 126, 18):
        descriptor = edid[offset:offset + 18]
        if descriptor[:5] == b"\x00\x00\x00\xfc\x00":
            name = descriptor[5:].decode("ascii", errors="ignore").replace("\n", "").strip()
            return name or None
    return None


def scan():
    gpus, nv, modes = [], None, kscreen_modes()
    amd_names = None
    for card_path in sorted(glob.glob(f"{DRM}/card[0-9]*")):
        card = os.path.basename(card_path)
        if "-" in card:
            continue
        dev = os.path.realpath(f"{card_path}/device")
        pci = norm_pci(os.path.basename(dev)) or os.path.basename(dev)
        vendor_id = read(f"{dev}/vendor")
        vendor = VENDORS.get(vendor_id, vendor_id)
        driver = (os.path.basename(os.path.realpath(f"{dev}/driver"))
                  if os.path.exists(f"{dev}/driver") else "—")
        name = gpu_name(pci)
        if vendor == "AMD":  # lspci дає неоднозначну назву (XT/XTX/GRE), беремо точну
            if amd_names is None:
                amd_names = amdgpu_names()
            name = amd_names.get(pci, name)
        g = {"card": card, "pci": pci, "vendor": vendor, "driver": driver,
             "name": name, "short": short_name(name),
             "used": None, "total": None, "util": None,
             "temp": None, "power": None,
             "rt": read(f"{dev}/power/runtime_status")}

        if os.path.exists(f"{dev}/mem_info_vram_total"):  # amdgpu
            u, t = to_int(read(f"{dev}/mem_info_vram_used")), to_int(read(f"{dev}/mem_info_vram_total"))
            if u is not None and t is not None:
                g["used"], g["total"] = u // 2**20, t // 2**20
            g["util"] = to_float(read(f"{dev}/gpu_busy_percent"))
            g["temp"] = hwmon_value(dev, ["temp1_input"], 1000)
            g["power"] = hwmon_value(dev, ["power1_average", "power1_input"], 1e6)
            g["hwmon"] = hwmon_dir(dev)
            g["fan"] = hwmon_value(dev, ["fan1_input"], 1)
            g["fan_max"] = hwmon_value(dev, ["fan1_max"], 1)
            g["fan_target"] = hwmon_value(dev, ["fan1_target"], 1)
            g["fan_pwm"] = hwmon_value(dev, ["pwm1"], 1)
            g["fan_pwm_max"] = hwmon_value(dev, ["pwm1_max"], 1)
            g["fan_pwm_mode"] = hwmon_value(dev, ["pwm1_enable"], 1)
            g["fan_pwm_control"] = (g["fan_pwm_mode"] is not None
                                    and g["fan_pwm_max"] is not None
                                    and g["fan_pwm_max"] > 0)
            g["fan_manual"] = g["fan_pwm_mode"] == 1
        elif driver == "nouveau":
            g["used"], g["total"] = nouveau_vram(dev)
            # навантаження nouveau не публікує ні в sysfs, ні у fdinfo — лишається None
            g["temp"] = hwmon_value(dev, ["temp1_input"], 1000)
            g["power"] = hwmon_value(dev, ["power1_input"], 1e6)
        elif driver == "nvidia" and nvidia_driver_loaded():
            if nv is None:
                nv = nvidia_stats()
            st = nv.get(pci, {})
            g.update(st)
            if st.get("name"):  # точна назва від nvidia-smi
                g["short"] = short_name(st["name"])

        conns = []
        monitor_names = {}
        for c in sorted(glob.glob(f"{DRM}/{card}-*")):
            if read(f"{c}/status") == "connected":
                connector = os.path.basename(c)[len(card) + 1:]
                conns.append((connector, read(f"{c}/enabled") == "enabled"))
                monitor_name = edid_monitor_name(c)
                if monitor_name:
                    monitor_names[connector] = monitor_name
        g["conns"] = conns
        g["monitor_names"] = monitor_names
        g["modes"] = modes
        gpus.append(g)
    return gpus


def vram_processes(with_engine_times=False):
    """Процеси у VRAM; за потреби повертає також накопичені часи GPU-движків.

    amdgpu/nouveau — з /proc/*/fdinfo (drm-memory-vram); i915 — резидентна пам’ять
    за регіонами (system/stolen/local); без root видно лише власні процеси;
    NVIDIA — через nvidia-smi (усі: обчислювальні та OpenGL/EGL-контексти)."""
    per_pci = {}
    process_engine_times = {}
    for pdir in glob.glob("/proc/[0-9]*"):
        pid = int(os.path.basename(pdir))
        try:
            fds = os.listdir(f"{pdir}/fdinfo")
        except OSError:
            continue
        seen = {}
        for fd in fds:
            try:
                with open(f"{pdir}/fdinfo/{fd}") as f:
                    txt = f.read()
            except OSError:
                continue
            if "drm-driver" not in txt:
                continue
            m_pdev = re.search(r"^drm-pdev:\s*(\S+)", txt, re.M)
            pci = norm_pci(m_pdev.group(1)) if m_pdev else None
            if not pci:
                continue
            m_id = re.search(r"^drm-client-id:\s*(\d+)", txt, re.M)
            m_v = re.search(r"^drm-memory-vram:\s*(\d+)\s*(\w+)?", txt, re.M)
            mb = 0.0
            if m_v:
                mb = int(m_v.group(1)) * UNITS.get(m_v.group(2) or "KiB", 1 / 1024)
            else:
                # i915: drm-memory-vram немає — пам’ять рахується за регіонами (system/stolen/local)
                for m_r in re.finditer(r"^drm-resident-\S+:\s*(\d+)\s*(\w+)?", txt, re.M):
                    mb += int(m_r.group(1)) * UNITS.get(m_r.group(2) or "KiB", 1 / 1024)
            engine_times = {}
            for m_engine in re.finditer(
                    r"^drm-engine-([^\s:]+):\s*(\d+)(?:\s*(\w+))?", txt, re.M):
                unit = m_engine.group(3) or "ns"
                if unit in ("ns", "nsec"):
                    engine_times[m_engine.group(1)] = int(m_engine.group(2))
            seen[(pci, m_id.group(1) if m_id else fd)] = (mb, engine_times)
        for (pci, _), (mb, engine_times) in seen.items():
            d = per_pci.setdefault(pci, {})
            d[pid] = d.get(pid, 0) + mb
            engines = process_engine_times.setdefault((pci, pid), {})
            for engine, elapsed_ns in engine_times.items():
                engines[engine] = engines.get(engine, 0) + elapsed_ns

    for pci, apps in nvidia_apps().items():
        d = per_pci.setdefault(pci, {})
        for pid, (name, mb) in apps.items():
            pid = int(pid)
            d[pid] = max(d.get(pid, 0), mb)

    out = {}
    for pci, d in per_pci.items():
        out[pci] = sorted(((int(pid), read(f"/proc/{pid}/comm", "?"), mb) for pid, mb in d.items()),
                          key=lambda x: -x[2])
    return (out, process_engine_times) if with_engine_times else out


def engine_utilization(previous, previous_at, engine_times, now):
    """Відсоток GPU для кожного процесу за приростом часу рушіїв DRM між двома зразками.

    previous/engine_times — {(pci, pid): {рушій: нс}}; previous_at/now — моменти зразків
    (time.monotonic). Повертає {(pci, pid): %}."""
    if previous_at is None:
        return {}
    interval_ns = (now - previous_at) * 1_000_000_000
    if interval_ns <= 0:
        return {}

    utilization = {}
    for key, engines in engine_times.items():
        old_engines = previous.get(key)
        if old_engines is None:
            continue
        deltas = [value - old_engines[engine] for engine, value in engines.items()
                  if engine in old_engines]
        if not deltas or any(delta < 0 for delta in deltas):
            continue
        utilization[key] = min(100.0, sum(deltas) * 100 / interval_ns)
    return utilization


def nvidia_process_utilization(output, idx_to_pci):
    """{(pci, pid): SM utilization %} з одного зразка `nvidia-smi pmon`."""
    utilization = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 4 or not fields[0].isdigit() or not fields[1].isdigit():
            continue
        pci = idx_to_pci.get(fields[0])
        sm = to_float(fields[3])
        if pci and sm is not None:
            key = (pci, int(fields[1]))
            utilization[key] = max(utilization.get(key, 0.0), min(100.0, sm))
    return utilization


if __name__ == "__main__" and "--procs-json" in sys.argv:
    # Режим для сканування з правами root (pkexec): виводить JSON процесів і завершується.
    print(json.dumps(vram_processes()))
