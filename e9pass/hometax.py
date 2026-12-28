"""Выгрузка 근로소득지급명세서 с Хомтакса: отдельный Chrome, который печатает сразу в PDF.

Кнопки на сайте нажимает расширение E9pay (extension/hometax*.js). Окно печати расширение
подтвердить не может, поэтому Chrome запускается с --kiosk-printing и своим профилем: печать
в нем без вопросов сохраняется в PDF в общую папку документов. Обычный Chrome не меняется.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from . import config
from .browser_bridge import EXTENSION_ID

START_URL = "https://hometax.go.kr/"
NAME = re.compile(r"\d{2}(-\d{1,2})?")                       # 25, 25-1
_OURS = re.compile(r"\d{2}(-\d{1,2})?( \(\d+\))?\.pdf", re.I)  # «25 (1).pdf» — Chrome при совпадении имен


def find_chrome() -> Optional[Path]:
    candidates = []
    if sys.platform == "win32":
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
                candidates.append(winreg.QueryValue(root, key))
            except OSError:
                pass
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if os.environ.get(env):
                candidates.append(Path(os.environ[env]) / "Google/Chrome/Application/chrome.exe")
    return next((Path(c) for c in candidates if c and Path(c).is_file()), None)


def profile_dir() -> Path:
    return config.data_dir() / "chrome-hometax"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def is_running(profile: Optional[Path] = None) -> bool:
    """Открыт ли уже Chrome с этим профилем (Windows держит файл lockfile занятым)."""
    lock = (profile or profile_dir()) / "lockfile"
    if not lock.exists():
        return False
    try:
        lock.unlink()  # остался после сбоя — удалится; занят работающим Chrome — ошибка доступа
        return False
    except OSError:
        return True


def extension_installed(profile: Optional[Path] = None) -> bool:
    """Расширение E9pay уже загружено в профиль для Хомтакса (это делается вручную один раз)."""
    base = (profile or profile_dir()) / "Default"
    return any(EXTENSION_ID in _read(base / f).get("extensions", {}).get("settings", {})
               for f in ("Secure Preferences", "Preferences"))


def write_preferences(folder: Path, profile: Optional[Path] = None):
    """Настройки профиля: принтер «Сохранить как PDF», папка, всплывающие окна Хомтакса разрешены."""
    path = (profile or profile_dir()) / "Default" / "Preferences"
    prefs = _read(path)
    pdf = {"id": "Save as PDF", "origin": "local", "account": ""}
    prefs.setdefault("printing", {})["print_preview_sticky_settings"] = {"appState": json.dumps({
        "version": 2, "recentDestinations": [pdf], "selectedDestinationId": "Save as PDF",
        "isHeaderFooterEnabled": False, "isCssBackgroundEnabled": True})}
    prefs.setdefault("savefile", {})["default_directory"] = str(folder)
    exceptions = prefs.setdefault("profile", {}).setdefault("content_settings", {}).setdefault("exceptions", {})
    exceptions.setdefault("popups", {})["https://[*.]hometax.go.kr:443,*"] = {"setting": 1}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(prefs, ensure_ascii=False), encoding="utf-8")


def saving_folder(profile: Optional[Path] = None) -> str:
    """Куда сохраняет PDF этот Chrome сейчас (папка задается при запуске)."""
    return _read((profile or profile_dir()) / "Default" / "Preferences").get("savefile", {}).get("default_directory", "")


def launch(folder: Path, chrome: Optional[Path] = None):
    """Открыть Хомтакс в отдельном Chrome. Уже открыт — просто новая вкладка в нем же."""
    chrome = chrome or find_chrome()
    if not chrome:
        raise FileNotFoundError("Google Chrome не найден на этом компьютере.")
    if not is_running():
        write_preferences(folder)  # работающий Chrome перезаписал бы файл своими настройками
    subprocess.Popen([str(chrome), f"--user-data-dir={profile_dir()}", "--kiosk-printing",
                      "--no-first-run", "--no-default-browser-check", START_URL])


# ------------------------------------------------------------ проверка сохраненных файлов

def leftovers(folder: str) -> List[str]:
    """Файлы прежней выгрузки в папке (25.pdf, 24-1.pdf): их сначала надо забрать, иначе смешаются клиенты."""
    try:
        return sorted(f.name for f in Path(folder).iterdir() if f.is_file() and _OURS.fullmatch(f.name))
    except OSError:
        return []


def is_saved(folder: str, name: str) -> bool:
    """Файл «25.pdf» появился в папке и записан до конца."""
    if not folder or not NAME.fullmatch(name):
        return False
    try:
        with open(Path(folder) / f"{name}.pdf", "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 1024))
            return b"%%EOF" in f.read()
    except OSError:
        return False
