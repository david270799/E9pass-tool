"""Выгрузка документов клиента с Хомтакса: отдельный Chrome, который печатает сразу в PDF.

Кнопки на сайте нажимает расширение E9pay (extension/hometax*.js). Окно печати расширение
подтвердить не может, поэтому Chrome запускается с --kiosk-printing и своим профилем: печать
в нем без вопросов сохраняется в PDF в служебную папку, откуда E9pay перекладывает файл в общую
папку документов с нужным именем (как назовет файл сам Chrome — неважно). Обычный Chrome не меняется.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from . import config
from .browser_bridge import EXTENSION_ID

START_URLS = ("https://e9pay.signra.com:4433/web-signra/main.sg",
              "https://webra.signgate.com/certmng/certmng/usrsch/usrSchList.sg",
              "https://hometax.go.kr/", "https://www.nhis.or.kr/nhis/index.do")
NAME = re.compile(r"\d{1,2}(-\d{1,2})?")                     # 25, 25-1; 1, 2; 01, 02
_OURS = re.compile(r"\d{1,2}(-\d{1,2})?\.pdf|Screenshot \d\.png", re.I)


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


def staging_dir() -> Path:
    """Сюда печатает Chrome; здесь бывает только один файл — текущий документ."""
    path = config.data_dir() / "hometax-pdf"
    path.mkdir(parents=True, exist_ok=True)
    return path


def route_dir(client_id: int) -> Path:
    """Личная папка клиента на время маршрута: общая папка одна на офис, туда в это же время кладут другие."""
    path = config.data_dir() / "route" / str(int(client_id))
    path.mkdir(parents=True, exist_ok=True)
    return path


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
    """Настройки профиля: принтер «Сохранить как PDF», папка, всплывающие окна рабочих сайтов разрешены."""
    path = (profile or profile_dir()) / "Default" / "Preferences"
    prefs = _read(path)
    pdf = {"id": "Save as PDF", "origin": "local", "account": ""}
    prefs.setdefault("printing", {})["print_preview_sticky_settings"] = {"appState": json.dumps({
        "version": 2, "recentDestinations": [pdf], "selectedDestinationId": "Save as PDF",
        "isHeaderFooterEnabled": False, "isCssBackgroundEnabled": True})}
    prefs.setdefault("savefile", {})["default_directory"] = str(folder)
    exceptions = prefs.setdefault("profile", {}).setdefault("content_settings", {}).setdefault("exceptions", {})
    for site in ("[*.]hometax.go.kr:443", "[*.]signra.com:4433", "webra.signgate.com:443",
                 "www.signgate.com:443"):
        exceptions.setdefault("popups", {})[f"https://{site},*"] = {"setting": 1}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(prefs, ensure_ascii=False), encoding="utf-8")


def launch(chrome: Optional[Path] = None):
    """Открыть отдельный Chrome с вкладками KICA, RA, Хомтакс и nhis. Уже открыт — только вкладка KICA."""
    chrome = chrome or find_chrome()
    if not chrome:
        raise FileNotFoundError("Google Chrome не найден на этом компьютере.")
    running = is_running()
    if not running:
        write_preferences(staging_dir())  # работающий Chrome перезаписал бы файл своими настройками
    subprocess.Popen([str(chrome), f"--user-data-dir={profile_dir()}", "--kiosk-printing",
                      "--no-first-run", "--no-default-browser-check",
                      "--disable-backgrounding-occluded-windows", *(START_URLS[:1] if running else START_URLS)])


# ------------------------------------------------------------ проверка сохраненных файлов

def leftovers(folder: str) -> List[str]:
    """Файлы прежней выгрузки в папке (25.pdf, 24-1.pdf): их сначала надо забрать, иначе смешаются клиенты."""
    try:
        return sorted(f.name for f in Path(folder).iterdir() if f.is_file() and _OURS.fullmatch(f.name))
    except OSError:
        return []


def begin(first: bool = False):
    """Перед новым документом: убрать то, что осталось от неудачного прошлого.

    first — начало выгрузки: файлы здесь напечатал сам человек (заявление KICA), их — в «Загрузки».
    """
    for f in staging_dir().glob("*.pdf"):
        if first:
            down = Path.home() / "Downloads"
            down.mkdir(exist_ok=True)
            target, n = down / f.name, 1
            while target.exists():
                target, n = down / f"{f.stem} ({n}){f.suffix}", n + 1
            shutil.move(str(f), target)
        else:
            f.unlink(missing_ok=True)


def _complete(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 1024))
            return b"%%EOF" in f.read()
    except OSError:
        return False


def collect_contract(client_id: int, full_name: str) -> bool:
    """Договор (заявление KICA), напечатанный отдельным Chrome, — в личную папку клиента как «ФИО.pdf»:
    по такому имени программа узнает тип «Договор»."""
    done = [f for f in staging_dir().glob("*.pdf") if _complete(f)]
    name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", full_name).split())
    if not done or not name:
        return False
    if len(name.split()) < 2:                   # одно слово за ФИО не считается — узнается по слову «договор»
        name += " договор"
    target = route_dir(client_id) / f"{name}.pdf"
    try:
        shutil.move(str(max(done, key=lambda f: f.stat().st_mtime)), str(target))
    except OSError:
        return False
    from .panel_clean import strip_in_place
    strip_in_place(target)                      # расширение до 0.9.1 печатало поверх договора свою полоску
    return True


def save_screenshot(folder: str, n: str, data: bytes, replace: bool = False) -> bool:
    """Скриншот списка с сайта — «Screenshot 1.png» в общей папке."""
    if not folder or not re.fullmatch(r"[1-9]", n) or not data.startswith(b"\x89PNG"):
        return False
    target = Path(folder) / f"Screenshot {n}.png"
    if target.exists() and not replace:
        return False
    part = target.with_name(f"~${target.stem}.part")
    try:
        part.write_bytes(data)
        os.replace(part, target)
    except OSError:
        return False
    return True


def collect(folder: str, name: str, replace: bool = False) -> bool:
    """Напечатанный PDF записан до конца — переложить его в папку как «25.pdf».
    replace — папка личная (маршрут): повтор заменяет прошлую попытку. В общей чужой файл не затирается."""
    if not folder or not NAME.fullmatch(name):
        return False
    target = Path(folder) / f"{name}.pdf"
    done = [f for f in staging_dir().glob("*.pdf") if _complete(f)]
    if len(done) != 1 or (target.exists() and not replace):
        return False
    part = target.with_name(f"~${name}.part")   # папка может быть сетевой: готовое имя появляется сразу целиком
    try:
        shutil.copyfile(done[0], part)
        (os.replace if replace else os.rename)(part, target)
        done[0].unlink()
    except OSError:
        return False
    return True


# ------------------------------------------------------------ страховка (nhis.or.kr)

def insurance_leftovers(folder: str) -> List[str]:
    try:
        return sorted(f.name for f in Path(folder).iterdir() if f.is_file() and f.name.lower().startswith("nhis"))
    except OSError:
        return []


def collect_insurance(folder: str, path: str, replace: bool = False) -> bool:
    """Скачанную Chrome справку «nhis-….pdf» перенести из «Загрузок» в папку как nhis.pdf (replace — см. collect)."""
    src, target = Path(path), Path(folder) / "nhis.pdf"
    if not folder or not re.fullmatch(r"nhis-.+\.pdf", src.name, re.I) or not _complete(src) \
            or (target.exists() and not replace):
        return False
    part = target.with_name("~$nhis.part")
    try:
        shutil.copyfile(src, part)
        (os.replace if replace else os.rename)(part, target)
    except OSError:
        return False
    try:
        src.unlink()                            # занят (открыт в просмотрщике) — просто останется в «Загрузках»
    except OSError:
        pass
    return True
