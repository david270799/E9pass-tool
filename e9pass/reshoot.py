"""Переснятые ID-карты: кому переснять, раздача новых фото по клиентам, возврат старых.

Новые фото приходят пачкой от всех клиентов сразу. Лицо узнается по номеру ID (или по имени, если номер
прочитан с ошибкой), оборот — номера на нем нет — по адресу или по соседнему фото. Старые фото клиента
хранятся до тех пор, пока новый скан не готов: до этого все можно вернуть. Все — на этом компьютере.
"""

import json
import logging
import re
import shutil
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Iterable, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from . import config, services
from .db import BUILTIN_A4, BUILTIN_BACK, BUILTIN_FRONT, Client, Database
from .ocr import back as back_ocr
from .ocr import detect
from .ocr.front import normalize_name
from .ocr.ocr_engine import IMAGE_EXTENSIONS, OcrEngine

log = logging.getLogger("e9pay")
KINDS = {"front": BUILTIN_FRONT, "back": BUILTIN_BACK}
UNKNOWN_KEY = "reshoot_unknown"


def _dir(name: str) -> Path:
    path = config.data_dir() / "reshoot" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


# ------------------------------------------------------------ кому переснять

def flagged(db: Database) -> List[Client]:
    """Клиенты с отметкой «Плохое фото» за все месяцы: новые месяцы — первыми."""
    found = [c for c in db.all_clients() if c.bad_photo]
    order = {}
    for p in {c.batch_period for c in found}:
        order.update({c.id: n for n, c in enumerate(db.clients(p))})
    return sorted(found, key=lambda c: (-int(re.sub(r"\D", "", c.batch_period) or 0), order.get(c.id, 0)))


def export_list(clients: Iterable[Client], out_path: Path) -> Path:
    """Excel: ФИО, номер ID, телефон."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Переснять ID"
    ws.append(["ФИО", "Номер ID", "Телефон"])
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="F5C518")
    for c in clients:
        ws.append([normalize_name(c.full_name).upper(), c.arc_number, c.phone])
        for cell in ws[ws.max_row]:
            cell.number_format = "@"
    for col, width in zip("ABC", (38, 20, 18)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    wb.save(out_path)
    return Path(out_path)


# ------------------------------------------------------------ что уже пришло

def pending(db: Database, client_id: int) -> Optional[dict]:
    """Новые фото клиента, которые еще не проверены: {"front": id документа, "back": …, "check": [...], "old": [...]}"""
    try:
        return json.loads(db.meta(f"reshoot:{client_id}", "") or "null")
    except ValueError:
        return None


def _save(db: Database, client_id: int, info: Optional[dict]):
    db.set_meta(f"reshoot:{client_id}", json.dumps(info, ensure_ascii=False) if info else "")


def unknown(db: Database) -> List[dict]:
    """Фото, у которых клиент не нашелся: {"file", "name", "kind", "why", "suggest"}."""
    try:
        items = json.loads(db.meta(UNKNOWN_KEY, "") or "[]")
    except ValueError:
        items = []
    return [x for x in items if Path(x["file"]).exists()]


def _save_unknown(db: Database, items: List[dict]):
    db.set_meta(UNKNOWN_KEY, json.dumps(items, ensure_ascii=False))


def forget(db: Database, file: str):
    """Убрать нераспознанное фото (копию; исходный файл человека не трогаем)."""
    _save_unknown(db, [x for x in unknown(db) if x["file"] != file])
    Path(file).unlink(missing_ok=True)


# ------------------------------------------------------------ замена и возврат

def assign(db: Database, client_id: int, kind: str, file: Path, name: str = "", why: str = "", check: bool = False) -> int:
    """Новое фото — клиенту вместо старого. Старое (и сканы с него) — в запас до finish()."""
    client = db.client(client_id)
    info = pending(db, client_id) or {"front": None, "back": None, "check": [], "old": []}
    if info[kind]:                               # прислали еще раз — предыдущее новое фото не нужно
        _drop(db, client_id, [d for d in db.documents(client_id) if d.id == info[kind] or d.is_processed_scan and
                              d.doc_type == (BUILTIN_A4 if kind == "front" else BUILTIN_BACK)])
    else:
        backup = _dir("old") / str(client_id)
        backup.mkdir(exist_ok=True)
        types = (BUILTIN_FRONT, BUILTIN_A4) if kind == "front" else (BUILTIN_BACK,)
        for d in db.documents(client_id):
            if d.doc_type not in types:
                continue
            kept = ""
            if d.path.exists():
                kept = str(services._unique(backup / d.path.name))
                shutil.move(str(d.path), kept)
            info["old"].append({"kind": kind, "type": d.doc_type, "path": str(d.path), "kept": kept, "name": d.original_name,
                                "scan": int(d.is_processed_scan), "by": d.detected_by, "added": d.added_at})
            db.delete_document(d.id)
    file = Path(file)
    dst = services._named_with_real_ext(client.folder / services.ORIGINALS, Path(name or file.name), file.suffix.lower())
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(file), str(dst))
    info[kind] = db.add_document(client_id, KINDS[kind], dst, original_name=name or file.name, detected_by=why or "новое фото")
    info["check"] = [k for k in info["check"] if k != kind] + ([kind] if check else [])
    _save(db, client_id, info)
    db.update_client(client_id, master_pdf="", bad_photo=1)
    services._refresh_status(db, client_id)
    services.mark_changed(db, client_id)
    return info[kind]


def _drop(db: Database, client_id: int, docs):
    root = db.client(client_id).folder.resolve()
    for d in docs:
        if d.path.exists() and root in d.path.resolve().parents:
            d.path.unlink()
        db.delete_document(d.id)


def undo(db: Database, client_id: int) -> bool:
    """Не тот клиент: вернуть старые фото, новые — обратно в «не узнал»."""
    info = pending(db, client_id)
    if not info:
        return False
    docs = db.documents(client_id)
    items = unknown(db)
    for kind in KINDS:
        d = next((x for x in docs if x.id == info[kind]), None)
        if d is None:
            continue
        if d.path.exists():
            back = services._unique(_dir("new") / d.path.name)
            shutil.move(str(d.path), str(back))
            items.append({"file": str(back), "name": d.original_name, "kind": kind, "why": "вы вернули его обратно", "suggest": None})
        db.delete_document(d.id)
        scan_type = BUILTIN_A4 if kind == "front" else BUILTIN_BACK
        _drop(db, client_id, [x for x in db.documents(client_id) if x.is_processed_scan and x.doc_type == scan_type])
    for o in info["old"]:
        path = Path(o["path"])
        if o["kept"] and Path(o["kept"]).exists():
            path = services._unique(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(o["kept"], str(path))
        db.add_document(client_id, o["type"], path, original_name=o["name"], is_processed_scan=o["scan"],
                        detected_by=o["by"], added_at=o["added"])
    _save_unknown(db, items)
    _save(db, client_id, None)
    shutil.rmtree(_dir("old") / str(client_id), ignore_errors=True)
    services._refresh_status(db, client_id)
    return True


def discard(db: Database, client_id: int):
    """Старые фото больше не нужны."""
    if pending(db, client_id):
        shutil.rmtree(_dir("old") / str(client_id), ignore_errors=True)
        _save(db, client_id, None)


def finish(db: Database, client_id: int):
    """Новый скан готов: старые фото удалить, отметку «Плохое фото» снять."""
    discard(db, client_id)
    db.update_client(client_id, bad_photo=0)


def scan_ready(db: Database, client_id: int, doc_id: int) -> bool:
    """Скан сделали из карточки клиента: если он с нового фото — клиент больше не в списке."""
    info = pending(db, client_id)
    if not info or doc_id != info["front"]:
        return False
    finish(db, client_id)
    return True


# ------------------------------------------------------------ распознавание

@dataclass
class Photo:
    file: Path
    name: str
    kind: str = ""                # front / back / '' — не ID-карта
    arc: str = ""
    person: str = ""
    address: str = ""
    client: Optional[int] = None
    why: str = ""
    check: bool = False
    suggest: Optional[int] = None


@dataclass
class Result:
    photos: List[Photo] = field(default_factory=list)

    @property
    def placed(self) -> int:
        return len({p.client for p in self.photos if p.client})

    @property
    def lost(self) -> int:
        return sum(1 for p in self.photos if not p.client)


def distribute(db: Database, files: Iterable[Path], engine: Optional[OcrEngine] = None,
               progress: Callable[[str], None] = lambda _t: None) -> Result:
    """Прочитать пачку фото и раздать клиентам. Исходные файлы не трогаем — работаем с копиями."""
    engine = engine or OcrEngine.get()
    files = [Path(f) for f in files if Path(f).suffix.lower() in IMAGE_EXTENSIONS]
    files.sort(key=lambda f: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", f.name.lower())])
    res = Result()
    for n, f in enumerate(files, start=1):
        progress(f"{n} из {len(files)} · {f.name}")
        copy = services._unique(_dir("new") / f.name)
        shutil.copy2(f, copy)
        photo = Photo(copy, f.name)
        try:
            _read(engine, photo)
        except Exception:  # noqa: BLE001 — одно битое фото не останавливает пачку
            log.exception("новое фото")
            photo.why = "файл не открывается"
        res.photos.append(photo)
    progress("Ищу клиентов")
    match(res.photos, flagged(db), db.all_clients())
    lost = unknown(db)
    for p in res.photos:
        if p.client:
            assign(db, p.client, p.kind, p.file, p.name, p.why, p.check)
            if p.address and not db.client(p.client).registered_address:
                services.set_client_fields(db, p.client, registered_address=p.address)
        else:
            lost.append({"file": str(p.file), "name": p.name, "kind": p.kind, "why": p.why, "suggest": p.suggest})
    _save_unknown(db, lost)
    return res


def _read(engine: OcrEngine, p: Photo):
    lines = engine.read_image_lines(p.file)
    kind, _why = detect.classify_photo(lines)
    if kind == detect.BACK:
        p.kind = "back"
        p.address, _w = services._read_back(engine, p.file, lines)
        return
    card, _lines = services._read_front(engine, p.file, lines)
    p.arc, p.person = re.sub(r"\D", "", card.reg_no), normalize_name(card.name or "")
    if kind == detect.FRONT or len(p.arc) == 13 or p.person:
        p.kind = "front"
    else:
        p.why = "это не похоже на ID-карту"


def _letters(text: str) -> str:
    return re.sub(r"[^a-z가-힣0-9]", "", (text or "").lower())


def _alike(a: str, b: str) -> float:
    a, b = _letters(a), _letters(b)
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def match(photos: List[Photo], waiting: List[Client], everyone: List[Client]):
    """Чье фото: лица — по номеру и имени, обороты — по адресу или соседнему фото."""
    digits = {c.id: re.sub(r"\D", "", c.arc_number or "") for c in everyone}
    names = {c.id: c.full_name or "без имени" for c in everyone}
    for p in photos:
        if p.kind != "front" or p.why:
            continue
        exact = [c for c in waiting if len(p.arc) == 13 and digits[c.id] == p.arc]
        if exact:
            p.client, p.why = exact[0].id, "новое фото: номер ID совпал"
            continue
        near = []
        for c in waiting:
            same = sum(a == b for a, b in zip(p.arc, digits[c.id])) if len(p.arc) == len(digits[c.id]) == 13 else 0
            name = _alike(p.person, c.full_name)
            if same >= 11 and name >= 0.7 or name >= 0.9 and (same >= 9 or len(p.arc) != 13 or not digits[c.id]):
                near.append((same / 13 + name, c))
        near.sort(key=lambda x: -x[0])
        if near and (len(near) == 1 or near[0][0] - near[1][0] > 0.15):
            p.client, p.check = near[0][1].id, True
            p.why = "новое фото: узнан по имени, номер прочитан не точно"
            continue
        other = [c for c in everyone if len(p.arc) == 13 and digits[c.id] == p.arc]
        if other:
            p.suggest = other[0].id
            p.why = f"это {names[p.suggest]}, но отметки «Плохое фото» у клиента нет"
        else:
            p.why = f"номера {p.arc[:6]}-{p.arc[6:]} нет в списке" if len(p.arc) == 13 else "номер ID не читается"
    # обороты: сначала по адресу, потом — чье лицо рядом в пачке
    taken = {p.client for p in photos if p.kind == "back" and p.client}
    for p in photos:
        if p.kind != "back" or p.client or p.why:
            continue
        best = sorted(((_alike(p.address, c.registered_address), c) for c in waiting if c.id not in taken), key=lambda x: -x[0])
        if best and best[0][0] >= 0.85 and (len(best) == 1 or best[0][0] - best[1][0] > 0.08):
            p.client, p.why, p.check = best[0][1].id, "новое фото: адрес совпал", best[0][0] < 0.95
            taken.add(p.client)
    for i, p in enumerate(photos):
        if p.kind != "back" or p.client or p.why:
            continue
        for j in (i - 1, i + 1):                 # обычно снимают лицо, потом оборот
            q = photos[j] if 0 <= j < len(photos) else None
            if q and q.kind == "front" and q.client and q.client not in taken:
                p.client, p.check, p.why = q.client, True, "новое фото: оборот подобран по соседнему фото"
                taken.add(p.client)
                break
        else:
            p.why = "оборот: чей он, по адресу не видно"


def assign_unknown(db: Database, file: str, client_id: int):
    """Человек сказал, чье это фото."""
    item = next((x for x in unknown(db) if x["file"] == file), None)
    if item:
        _save_unknown(db, [x for x in unknown(db) if x["file"] != file])
        assign(db, client_id, item["kind"] or "front", Path(file), item["name"], "новое фото: клиент выбран вручную")
