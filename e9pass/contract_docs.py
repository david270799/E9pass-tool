"""Договоры в карточках клиентов: номер каждого, повторы и второй договор, договоры за месяц.

Договор узнается по номеру (신청번호, 000000-0000-0000): номер тот же — это тот же документ, другой — второй договор.
Прочитанное запоминается в базе: бланк читается один раз, пока файл не изменился.
"""

import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Callable, List, Optional

from . import contracts
from .contracts import ContractData
from .db import Database

log = logging.getLogger("e9pay")
CODE = "contract"
SAME, SECOND, UNCLEAR = "same", "second", "unclear"


def _stamp(path: Path) -> str:
    s = path.stat()
    return f"{path.name}|{s.st_size}|{int(s.st_mtime)}"


def read(db: Database, doc, ocr: bool = False, engine=None) -> ContractData:
    """Данные договора. ocr=False — только из текста PDF (мгновенно); скан без текста тогда остается без номера."""
    empty = ContractData(file=doc.path.name)
    if not doc.path.exists() or doc.password_status == "locked":
        empty.error = "файла нет" if not doc.path.exists() else "PDF с паролем"
        return empty
    stamp = _stamp(doc.path)
    try:
        kept = json.loads(db.meta(f"contract:{doc.id}", "") or "{}")
    except ValueError:
        kept = {}
    if kept.get("stamp") == stamp:
        return ContractData(**kept["data"])
    if not ocr and not contracts.has_text(doc.path):
        return empty
    data = contracts.read_contract(doc.path, engine, ocr=ocr)
    if ocr or data.number:
        _keep(db, doc, stamp, data)
    return data


def _keep(db: Database, doc, stamp: str, data: ContractData):
    db.set_meta(f"contract:{doc.id}", json.dumps({"stamp": stamp, "data": asdict(data)}, ensure_ascii=False))


def set_number(db: Database, doc, number: str):
    """Номер вписал человек (скан не прочитался)."""
    data = read(db, doc)
    data.number = number
    _keep(db, doc, _stamp(doc.path), data)


def docs_of(db: Database, client_id: int) -> list:
    return [d for d in db.documents(client_id) if d.doc_type == CODE and d.path.exists()]


def numbered(db: Database, client_id: int) -> list:
    """[(документ, номер)] по порядку номеров (в начале номера — дата); без номера — в конце."""
    items = [(d, read(db, d).number) for d in docs_of(db, client_id)]
    return sorted(items, key=lambda x: (not x[1], x[1], x[0].id))


def unique(db: Database, client_id: int) -> list:
    """Разные договоры клиента: копия с тем же номером не в счет."""
    out, seen = [], set()
    for d, number in numbered(db, client_id):
        if d.password_status == "locked":
            continue
        key = number or contracts.file_hash(d.path)
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def check_new(db: Database, client_id: int, new_ids) -> List[dict]:
    """Договоры, добавленные к уже имеющимся: [{kind, doc, old, number, old_number}]."""
    new_ids, out = set(new_ids), []
    have = [d for d in docs_of(db, client_id) if d.id not in new_ids]
    for d in docs_of(db, client_id):
        if d.id not in new_ids:
            continue
        if have:
            number = read(db, d, ocr=True).number
            known = [(o, read(db, o, ocr=True).number) for o in have]
            same_file = next((x for x in known if contracts.file_hash(x[0].path) == contracts.file_hash(d.path)), None)
            same = same_file or next((x for x in known if number and x[1] == number), None)
            blank = next((x for x in known if not x[1]), None)
            old, old_number = same or (known[0] if not number else blank) or known[0]
            kind = SAME if same else UNCLEAR if not number or blank else SECOND
            out.append({"kind": kind, "doc": d, "old": old, "number": number, "old_number": old_number})
            if kind == SAME:
                continue
        have.append(d)
    return out


def drop(db: Database, client_id: int, doc):
    """Убрать только что добавленную копию вместе с файлом."""
    db.delete_document(doc.id)
    root = db.client(client_id).folder.resolve()
    if doc.path.exists() and root in doc.path.resolve().parents:
        try:
            doc.path.unlink()
        except OSError:
            log.warning("копия договора осталась в папке клиента")


def clients_in(db: Database, period: str) -> list:
    return db.clients(period) if period else db.all_clients()


def of_month(db: Database, period: str, engine=None, progress: Callable[[str], None] = lambda _t: None) -> List[ContractData]:
    """Договоры из карточек клиентов месяца ('' — всех месяцев)."""
    todo = [(c, d) for c in clients_in(db, period) for d in docs_of(db, c.id)]
    out = []
    for n, (c, d) in enumerate(todo, 1):
        progress(f"{n} из {len(todo)}")
        data = read(db, d, ocr=True, engine=engine)
        data.client_id, data.doc_id = c.id, d.id
        data.full_name = data.full_name or (c.full_name or "").upper()
        data.birth_date = data.birth_date or c.birth_date or ""
        data.phone, data.email = data.phone or c.phone or "", data.email or c.email or ""
        out.append(data)
    return out


def count(db: Database, period: str) -> int:
    return sum(len(docs_of(db, c.id)) for c in clients_in(db, period))


def find_doc(db: Database, data: ContractData) -> Optional[object]:
    return next((d for d in db.documents(data.client_id) if d.id == data.doc_id), None) if data.doc_id else None
