"""Помічник із правами root на час сеансу GPU Tinker.

pkexec запускає його один раз (один пароль), далі він виконує запити програми,
поки та працює: читає зі stdin рядки JSON {"id": n, "argv": [...]}, відповідає
{"id": n, "returncode": …, "stdout": …, "stderr": …} або {"id": n, "denied": true}.
Коли програма завершується, stdin закривається і помічник теж завершується.

Помічник живе довше за один діалог автентифікації, тож будь-який процес
користувача, що перехопить програму, міг би без пароля просити його про що
завгодно. Тому виконуються лише ті самі команди, які GPU Tinker запускає через
pkexec, і лише з перевіреними аргументами (див. allowed()).

Лише стандартна бібліотека: запускається системним python3 -I як окремий скрипт.
Виклик: root_helper.py шлях_collectors.py sha256_скрипта_вентилятора…
"""
import hashlib
import json
import os
import re
import subprocess
import sys

TIMEOUT = 60


def trusted(path):
    """Файл належить root і ні він, ні його каталог не відкриті для запису іншим."""
    if not path or not os.path.isabs(path) or os.path.realpath(path) != path:
        return False
    try:
        st, dst = os.stat(path), os.stat(os.path.dirname(path))
    except OSError:
        return False
    return (st.st_uid == 0 and not st.st_mode & 0o022
            and dst.st_uid == 0 and not dst.st_mode & 0o022)


def sysfs_hwmon_file(path, names):
    """Файл hwmon відеокарти в /sys/devices/…/hwmon/hwmonN/ з одним із дозволених імен."""
    real = os.path.realpath(path)
    return (real == path and real.startswith("/sys/devices/")
            and re.search(r"/hwmon/hwmon\d+/(" + "|".join(names) + r")$", real) is not None)


def allowed(argv, collectors, scripts):
    if not argv or not all(isinstance(a, str) for a in argv) or not trusted(argv[0]):
        return False
    prog, args = os.path.basename(argv[0]), argv[1:]
    if re.fullmatch(r"python3(\.\d+)?", prog):
        return args == ["-I", collectors, "--procs-json"]
    if prog == "kill":
        return (len(args) == 2 and args[0] in ("-TERM", "-KILL")
                and args[1].isdigit() and int(args[1]) > 1)
    if prog == "nvidia-smi":
        return (len(args) == 2 and re.fullmatch(r"--id=\d+", args[0]) is not None
                and re.fullmatch(r"--power-limit=\d+", args[1]) is not None)
    if prog == "setcap":
        return (len(args) == 2 and args[0] == "cap_perfmon+ep" and trusted(args[1])
                and os.path.basename(args[1]) == "intel_gpu_top")
    if prog == "timeout":
        return (len(args) == 7 and args[0] == "8" and trusted(args[1])
                and os.path.basename(args[1]) == "intel_gpu_top"
                and args[2:4] == ["-J", "-d"]
                and re.fullmatch(r"drm:/dev/dri/card\d+", args[4]) is not None
                and args[5:] == ["-n", "1"])
    if prog in ("sh", "bash", "dash"):  # system_sh() дає справжній шлях (часто bash)
        # sh -c СКРИПТ шлях_sh аргументи… — лише відомі скрипти вентилятора (system.py)
        if len(args) < 3 or args[0] != "-c" or args[2] != argv[0]:
            return False
        if hashlib.sha256(args[1].encode()).hexdigest() not in scripts:
            return False
        rest = args[3:]
        if len(rest) == 1:  # FAN_AUTO_SCRIPT: pwm1_enable
            return sysfs_hwmon_file(rest[0], ["pwm1_enable"])
        # FAN_MANUAL_SCRIPT: pwm1_enable pwm1 значення PID файл_PID датчик:поріг…
        return (len(rest) >= 6
                and sysfs_hwmon_file(rest[0], ["pwm1_enable"])
                and sysfs_hwmon_file(rest[1], ["pwm1"])
                and rest[2].isdigit() and rest[3].isdigit()
                and re.fullmatch(r"/run/gpu-tinker-fan-card\d+\.pid", rest[4]) is not None
                and all(re.fullmatch(r"(.+):(\d+)", p) is not None
                        and sysfs_hwmon_file(p.rsplit(":", 1)[0], [r"temp\d+_input"])
                        for p in rest[5:]))
    return False


def main():
    if os.geteuid() != 0 or len(sys.argv) < 2:
        return 1
    collectors, scripts = sys.argv[1], set(sys.argv[2:])
    # Файл collectors.py може бути доступним користувачу для запису: читаємо його
    # одразу, щоб пізніша підміна не дала виконати чужий код із правами root.
    try:
        with open(collectors, encoding="utf-8") as f:
            collectors_src = f.read()
    except OSError:
        return 1
    os.chdir("/")
    out = sys.stdout
    out.write(json.dumps({"ready": True}) + "\n")
    out.flush()
    for line in sys.stdin:
        try:
            req = json.loads(line)
            rid, argv = req["id"], req["argv"]
        except (ValueError, KeyError, TypeError):
            continue
        if not allowed(argv, collectors, scripts):
            resp = {"id": rid, "denied": True}
        else:
            if os.path.basename(argv[0]).startswith("python3"):
                # код сканування — у тому вигляді, який був на момент автентифікації
                argv = [argv[0], "-I", "-c", collectors_src, "--procs-json"]
            try:
                r = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                                   stdin=subprocess.DEVNULL, timeout=TIMEOUT)
                resp = {"id": rid, "returncode": r.returncode,
                        "stdout": r.stdout, "stderr": r.stderr}
            except (OSError, subprocess.SubprocessError) as e:
                resp = {"id": rid, "returncode": 1, "stdout": "", "stderr": str(e)}
        out.write(json.dumps(resp) + "\n")
        out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
