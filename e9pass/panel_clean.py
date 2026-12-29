"""Полоска E9pay внутри договора KICA: расширение до 0.9.1 печатало ее в PDF вместе со страницей.

Полоска нарисована поверх договора отдельным, последним слоем — он убирается, договор под ним цел.
Перед заменой файла проверяется: все строки договора на месте, и картинка вокруг полоски не изменилась.
Иначе файл остается как был. Прежний файл хранится в папке клиента, в подпапке «old».
"""

import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

import numpy as np
import pymupdf

from . import pdf_tools, services
from .db import Database

log = logging.getLogger("e9pay")
OLD = "old"                                    # подпапка клиента с прежними файлами
_PANEL = re.compile(r"^E9pay( [·✓⚠❚].*)?$")
_BACK = re.compile(rb"^\.0941\d* \.0941\d* \.0941\d* (RG|rg)")          # фон полоски #181818
CHECKED = "panel_checked_doc"


def has_panel(page) -> bool:
    return any(_PANEL.match(t.strip()) for t in page.get_text().splitlines())


def strip_panel(src: Path, dst: Path) -> Optional[bool]:
    """None — полоски в файле нет; True — чистая копия в dst; False — убрать не получилось (dst не создан)."""
    try:
        doc = pymupdf.open(src)
    except Exception:  # noqa: BLE001 — не PDF или поврежден
        return None
    with doc:
        if doc.needs_pass or not (doc.metadata or {}).get("producer", "").startswith("Skia/PDF"):
            return None                        # печать Chrome — всегда Skia
        dirty = [n for n in range(doc.page_count) if has_panel(doc[n])]
        if not dirty:
            return None
        if not all(_strip_page(doc, n) for n in dirty):
            return False
        for n in reversed(dirty):              # лист, на котором была одна полоска
            if n and _blank(doc[n]):
                doc.delete_page(n)
        # без новых меток в файле: на всех компьютерах из одного договора выйдет один и тот же файл
        doc.save(dst, garbage=4, deflate=True, no_new_id=True)
    return True


def _pixels(page) -> np.ndarray:
    p = page.get_pixmap(dpi=72)
    return np.frombuffer(p.samples, np.uint8).reshape(p.height, p.width, p.n).astype(int)


def _blank(page) -> bool:
    return not page.get_text().strip() and _pixels(page).min() > 250


def _strip_page(doc, n: int) -> bool:
    page = doc[n]
    if len(page.get_contents()) != 1:
        return False
    xref, data = page.get_contents()[0], page.read_contents()
    before, picture = page.get_text().splitlines(), _pixels(page)
    lines = data.split(b"\n")
    starts, depth, marks = [], 0, 0            # блоки верхнего уровня: (строка, незакрытые пометки)
    for i, l in enumerate(lines):
        if l == b"q":
            if not depth:
                starts.append((i, marks))
            depth += 1
        elif l == b"Q":
            depth -= 1
        elif l.endswith((b"BDC", b"BMC")):
            marks += 1
        elif l == b"EMC":
            marks -= 1
    for back in (i for i, l in enumerate(lines) if _BACK.match(l)):
        blocks = [s for s in starts if s[0] < back]
        for at, open_marks in blocks[-2:]:     # тень полоски — блоком раньше фона
            doc.update_stream(xref, b"\n".join(lines[:at] + [b"EMC"] * open_marks) + b"\n")
            if _same_document(doc[n], before, picture, page.rect):
                return True
    doc.update_stream(xref, data)
    return False


def _same_document(page, before: List[str], picture: np.ndarray, rect) -> bool:
    after = page.get_text().splitlines()
    gone = before[len(after):]
    if after != before[:len(after)] or not gone or not _PANEL.match(gone[0].strip()) or has_panel(page):
        return False
    ys, xs = np.nonzero(np.abs(_pixels(page) - picture).max(axis=2) > 6)
    if not len(ys):
        return False
    # изменилась только полоска: один прямоугольник, а не вся страница
    h, w = picture.shape[:2]
    return ys.max() - ys.min() < h * 0.35 and xs.max() - xs.min() < w * 0.95


def strip_in_place(path: Path) -> Optional[bool]:
    """То же, но с заменой самого файла (только что сохраненный договор, свежая копия)."""
    tmp = Path(path).with_name(Path(path).name + ".tmp")
    try:
        done = strip_panel(path, tmp)
        if done:
            tmp.replace(path)
        return done
    except Exception:  # noqa: BLE001 — чистка не должна мешать сохранить документ
        log.exception("полоска в договоре")
        return False
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class Report:
    cleaned: List[str] = field(default_factory=list)      # клиенты
    masters: List[str] = field(default_factory=list)      # у кого Master-PDF собран заново
    failed: List[str] = field(default_factory=list)       # «клиент: файл»

    def __bool__(self):
        return bool(self.cleaned or self.failed)


def clean_saved(db: Database, progress: Callable[[str], None] = lambda _t: None) -> Report:
    """Пройти документы, которые еще не проверялись, и убрать полоску. Каждый документ смотрим один раз."""
    rep, last = Report(), int(db.meta(CHECKED, "0") or 0)
    top = last
    for c in db.all_clients():
        done = False
        for d in db.documents(c.id):
            if d.id <= last:
                continue
            top = max(top, d.id)
            if d.is_processed_scan or not d.path.exists() or pdf_tools.real_extension(d.path) != ".pdf":
                continue
            try:
                ok = _clean_document(db, c, d)
            except Exception:  # noqa: BLE001 — один файл не останавливает остальные
                log.exception("чистка договора")
                ok = False
            if ok is None:
                continue
            progress(f"Убираю полоску из договора: {c.full_name}")
            if ok:
                done = True
            else:
                rep.failed.append(f"{c.full_name}: {d.path.name}")
        if done:
            rep.cleaned.append(c.full_name)
            if c.master_pdf and Path(c.master_pdf).exists():
                try:
                    services.build_master(db, c.id)
                    rep.masters.append(c.full_name)
                except Exception:  # noqa: BLE001
                    log.exception("Master-PDF после чистки")
                    db.update_client(c.id, master_pdf="")
                db.update_client(c.id, stage=c.stage)      # этап клиента чистка не меняет
    db.set_meta(CHECKED, str(top))
    return rep


def _clean_document(db: Database, c, d) -> Optional[bool]:
    from .sync import file_sha1
    tmp = d.path.with_name(d.path.name + ".tmp")
    try:
        done = strip_panel(d.path, tmp)
        if not done:
            return done
        keep = c.folder / OLD
        keep.mkdir(parents=True, exist_ok=True)
        shutil.copy2(d.path, services._unique(keep / d.path.name))
        digest = file_sha1(tmp)
        twin = any(x.file_hash == digest for x in db.documents(c.id))   # чистый уже пришел с другого компьютера
        db.delete_document(d.id)               # прежний файл синхронизация обратно не принесет
        if twin:
            d.path.unlink()
        else:
            tmp.replace(d.path)
            new = db.add_document(c.id, d.doc_type, d.path, original_name=d.original_name,
                                  password_status=d.password_status, detected_by=d.detected_by, added_at=d.added_at)
            db.set_doc_hash(new, digest)
        return True
    finally:
        tmp.unlink(missing_ok=True)
