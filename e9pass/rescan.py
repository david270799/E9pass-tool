"""Новая обработка уже готовых сканов: посмотреть, применить, вернуть прежний.

Прежний скан не удаляется: он лежит в scans/previous, и его можно вернуть в любой момент. Углы, поворот, стиль и поля
берутся те, с которыми скан сохраняли; если его сделала программа сама — углы ищутся заново.
"""

import json
import logging
import shutil
from pathlib import Path
from typing import Callable, Iterable, List, Optional

from PIL import Image

from . import scan, services
from .db import BUILTIN_A4, BUILTIN_FRONT, Database

log = logging.getLogger("e9pay")
PREVIOUS = "previous"
FILES = ("ID_front_scan.png", "ID_front_A4.pdf", "ID_front_settings.json")


def _version(db: Database, client_id: int) -> int:
    return int(db.meta(f"scan_version:{client_id}", "1") or 1)


def _front(db: Database, client_id: int):
    return next((d for d in db.documents_of_type(client_id, BUILTIN_FRONT)
                 if not d.is_processed_scan and d.path.exists()), None)


def _a4(db: Database, client_id: int):
    return next((d for d in db.documents_of_type(client_id, BUILTIN_A4) if d.path.exists()), None)


def _previous(db: Database, client_id: int) -> Path:
    return db.client(client_id).folder / services.SCANS / PREVIOUS


def previous_picture(db: Database, client_id: int) -> Optional[Path]:
    path = _previous(db, client_id) / FILES[0]
    return path if path.exists() and (path.parent / FILES[1]).exists() else None


def is_new(db: Database, client_id: int) -> bool:
    """Сейчас используется скан с новой обработкой."""
    return _version(db, client_id) >= scan.VERSION


def can_apply(db: Database, client_id: int) -> bool:
    """Есть готовый скан со старой обработкой и исходное фото."""
    return not is_new(db, client_id) and _a4(db, client_id) is not None and _front(db, client_id) is not None


def _settings(db: Database, client_id: int, doc) -> dict:
    return services.scan_settings(db.client(client_id), "ID_front", doc.path) or {}


def preview(db: Database, client_id: int, progress=None) -> Optional[Image.Image]:
    """Как будет выглядеть скан с новой обработкой (ничего не сохраняет)."""
    from .ocr.ocr_engine import find_card_corners, load_image
    doc = _front(db, client_id)
    if doc is None:
        return None
    s = _settings(db, client_id, doc)
    img = load_image(doc.path)
    if int(s.get("rotate", 0)) % 360:
        img = img.rotate(int(s["rotate"]), expand=True)
    corners = s.get("corners") or find_card_corners(img)
    card = scan.cut_card(img, corners, limit=1400) if corners is not None else img
    card = scan.apply_filter(card, s.get("filter", scan.AUTO["filter"]), int(s.get("strength", scan.AUTO["strength"])))
    return scan.round_corners(card) if s.get("rounded", scan.AUTO["rounded"]) and corners is not None else card


def _keep_client(db: Database, client_id: int, change: Callable[[], None]):
    """Поменять скан и собрать Master-PDF заново, если он был; этап клиента не меняется."""
    c = db.client(client_id)
    change()
    if c.master_pdf:
        if Path(c.master_pdf).exists():
            try:
                services.build_master(db, client_id)
            except Exception:  # noqa: BLE001
                log.exception("Master-PDF после смены скана")
                db.update_client(client_id, master_pdf="")
        else:
            db.update_client(client_id, master_pdf="")
    db.update_client(client_id, stage=c.stage)


def apply(db: Database, client_id: int, progress=None) -> bool:
    """Новая обработка вместо прежней; прежний скан — в запас."""
    doc, a4 = _front(db, client_id), _a4(db, client_id)
    if doc is None or a4 is None:
        return False
    s, manual = _settings(db, client_id, doc), a4.detected_by == services.SCAN_MANUAL
    old, folder = _previous(db, client_id), db.client(client_id).folder / services.SCANS

    def change():
        old.mkdir(parents=True, exist_ok=True)
        for name in FILES:
            (old / name).unlink(missing_ok=True)
            if (folder / name).exists():
                shutil.copy2(folder / name, old / name)
        (old / "info.json").write_text(json.dumps({"by": a4.detected_by, "version": _version(db, client_id)},
                                                  ensure_ascii=False), encoding="utf-8")
        services.make_id_a4(db, client_id, doc.path, s.get("corners"), s.get("filter"), s.get("strength"), s.get("margin"),
                            rotate=int(s.get("rotate", 0)), manual=manual, rounded=s.get("rounded"))
    _keep_client(db, client_id, change)
    return True


def swap(db: Database, client_id: int, progress=None) -> bool:
    """Поменять местами текущий и запасной скан: вернуть прежний или снова включить новый."""
    if previous_picture(db, client_id) is None:
        return False
    old, folder = _previous(db, client_id), db.client(client_id).folder / services.SCANS
    a4, now = _a4(db, client_id), _version(db, client_id)
    try:
        info = json.loads((old / "info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}

    def change():
        for name in FILES:
            mine, kept, tmp = folder / name, old / name, old / (name + ".tmp")
            if mine.exists():
                mine.replace(tmp)
            if kept.exists():
                kept.replace(mine)
            if tmp.exists():
                tmp.replace(kept)
        (old / "info.json").write_text(json.dumps({"by": a4.detected_by if a4 else "", "version": now},
                                                  ensure_ascii=False), encoding="utf-8")
        for d in db.documents_of_type(client_id, BUILTIN_A4):
            db.delete_document(d.id)
        db.add_document(client_id, BUILTIN_A4, folder / FILES[1], original_name=FILES[1], is_processed_scan=1,
                        detected_by=info.get("by") or "прежний скан")
        db.set_meta(f"scan_version:{client_id}", str(info.get("version", 1)))
    _keep_client(db, client_id, change)
    return True


def apply_many(db: Database, client_ids: Iterable[int], progress: Callable[[str], None] = lambda _t: None,
               cancel=None) -> dict:
    """Новая обработка всем, у кого скан еще прежний. Уже примененный раньше — просто включается."""
    ids, done, failed = list(client_ids), [], []
    for n, i in enumerate(ids, 1):
        if cancel and cancel():
            break
        progress(f"{n} из {len(ids)}")
        try:
            ok = swap(db, i) if previous_picture(db, i) and not is_new(db, i) else apply(db, i)
            (done if ok else failed).append(i)
        except Exception:  # noqa: BLE001 — одна карта не останавливает остальные
            log.exception("новая обработка скана")
            failed.append(i)
    return {"done": done, "failed": failed}


def restore_many(db: Database, client_ids: Iterable[int], progress: Callable[[str], None] = lambda _t: None,
                 cancel=None) -> dict:
    """Вернуть прежние сканы всем, у кого сейчас новый и прежний сохранен."""
    ids = restorable(db, client_ids)
    done = []
    for n, i in enumerate(ids, 1):
        if cancel and cancel():
            break
        progress(f"{n} из {len(ids)}")
        if swap(db, i):
            done.append(i)
    return {"done": done, "failed": []}


def restorable(db: Database, client_ids: Iterable[int]) -> List[int]:
    return [i for i in client_ids if is_new(db, i) and previous_picture(db, i)]
