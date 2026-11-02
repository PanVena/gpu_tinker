#!/usr/bin/env python3
"""GPU Tinker — стан відеокарт, монітори, процеси у відеопам’яті та звільнення
обраної карти від робочого столу (KDE Plasma, Wayland).

Запуск: python3 gpu_tinker.py [--lang uk|en]. Код програми — у пакеті gputinker/.
"""
import sys

from gputinker.app import main

if __name__ == "__main__":
    sys.exit(main())
