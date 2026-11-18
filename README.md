# gpu_tinker

**English** · [Українська](README.uk.md)

A GUI app for KDE Plasma on Wayland: it shows your graphics cards, video memory usage, processes and monitors, and helps free a chosen card for compute.

Features:

- load, video memory, temperature and power draw for each card, with a sparkline of the last 3 min;
- turning off the monitors of the chosen card and moving the desktop (KWin) to another card after the next login;
- processes in video memory with search and per-card filtering, ending processes (including force-killing);
- AMD: manual fan control with protection — automatic mode returns by itself if the card overheats (the sensor's critical temperature minus 15 °C) or the app exits;
- NVIDIA: power limit (lasts until reboot);
- Intel: metrics via `intel_gpu_top`;
- a system tray icon with a short summary.

Requires Python 3 and PySide6 (`requirements.txt`). System tools: `kscreen`, `pciutils`; for NVIDIA/Intel — `nvidia-smi`/`intel_gpu_top`. `amdgpu_top` is optional: it is only used for a more precise AMD card name. Missing tools can be installed at startup through the package manager.

```bash
python3 gpu_tinker.py
```

The interface is available in English and Ukrainian. By default it follows the system language (`LANG`): Ukrainian for `uk_*`, English for everything else. You can change it from the **Settings** menu (the app restarts and remembers the choice) or with `--lang en` / `--lang uk`. The same menu controls the startup root prompt and whether closing the window sends the app to the system tray.

Actions that need root run through `pkexec` (the KDE system dialog). The app only runs root-owned system files as root — for example, `/usr/bin/python3`, not a pyenv `python3` in your home directory.

On launch, the app can ask whether to grant root rights for the whole session: you enter the password once, the full process list updates automatically, and root actions stop asking for the password each time. Turn this startup question on or off in the Settings menu in the app window. With it off, root actions ask for permission only when used. Grant or revoke session rights with the button at the bottom of the window. The root helper (`gputinker/root_helper.py`) runs only GPU Tinker's own commands with checked arguments and exits together with the app.

## Layout

- `gpu_tinker.py` — entry point;
- `gputinker/collectors.py` — data collection (standard library only; the root scan runs it too);
- `gputinker/system.py` — monitors, KWin settings, root commands, fan protection;
- `gputinker/privileged.py`, `gputinker/root_helper.py` — root session (one password) and the helper with a command allowlist;
- `gputinker/widgets.py` — theme and shared widgets;
- `gputinker/i18n.py` — interface translation: strings in the code are Ukrainian, English ones live in the `EN` dictionary;
- `gputinker/app.py` — main window.

## Tests

```bash
python3 -m unittest -v
```

`tests/test_i18n.py` checks that every string in `_()`/`N_()` has an English translation with the same placeholders and that the dictionary has no stale entries.
