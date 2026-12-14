"""Запуск программы целиком (main): окно создается без ошибок — как при двойном щелчке по ярлыку."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = """
from PySide6.QtWidgets import QApplication
QApplication.exec = lambda self: 0          # окно создано — цикл событий не нужен
from e9pass.ui import main_window
raise SystemExit(main_window.main())
"""


def test_main_starts(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", E9PASS_HOME=str(tmp_path / "home"),
               HOME=str(tmp_path), XDG_RUNTIME_DIR=str(tmp_path))
    r = subprocess.run([sys.executable, "-c", SCRIPT], cwd=Path(__file__).resolve().parents[1], env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
