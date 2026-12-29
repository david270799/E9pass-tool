"""Проверка точности OCR на проверенных картах и поиск сомнительной разметки (страница «Обучение OCR»).

Каждая карта читается целиком — так же, как при приемке, — и сравнивается с правильным ответом.
Подробности (какая карта, что прочитано) остаются на этом компьютере. Отчет для разработчика составляется
без личных данных: только счет, какие буквы и цифры путаются, и условия съемки.
"""

import json
import re
import time
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

import numpy as np

from . import training
from .training import BACK, FRONT, Card, TrainingStore

FIELDS = {"name": "ФИО", "arc": "Номер ID", "country": "Страна", "address": "Адрес"}
CHECKSUM = "номер ID не сходится с контрольной цифрой"
OK, NEAR, WRONG, EMPTY = "ok", "near", "wrong", "empty"      # верно, 1–2 знака, хуже, не прочитано


# ------------------------------------------------------------ сравнение

def _plain(field: str, text: str) -> str:
    if field == "arc":
        return re.sub(r"\D", "", text or "")
    if field == "address":
        return re.sub(r"[\s,.()\-]+", "", text or "")
    return " ".join(re.sub(r"[^A-Z ]", " ", (text or "").upper()).split())


def compare(field: str, want: str, got: str) -> dict:
    a, b = _plain(field, want), _plain(field, got)
    if a == b:
        return {"state": OK, "distance": 0}
    if not b:
        return {"state": EMPTY, "distance": len(a)}
    distance = training._levenshtein(a, b)
    out = {"state": NEAR if distance <= 2 else WRONG, "distance": distance}
    if field == "name":
        wa, wb = a.split(), b.split()
        if sorted(wa) == sorted(wb):
            out["kind"] = "слова переставлены"
        elif a.replace(" ", "") == b.replace(" ", ""):
            out["kind"] = "пробелы"
        elif len(wb) < len(wa):
            out["kind"] = "нет слова"
        elif len(wb) > len(wa):
            out["kind"] = "лишнее слово"
        else:
            out["kind"] = "буквы"
    return out


def confusions(field: str, want: str, got: str) -> List[str]:
    """Какие знаки перепутаны: «надо→прочитано». Только при небольших ошибках — иначе это не путаница букв."""
    a, b = _plain(field, want), _plain(field, got)
    if not b or training._levenshtein(a, b) > 3:
        return []
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal" and i2 - i1 <= 2 and j2 - j1 <= 2:
            out.append(f"{a[i1:i2].replace(' ', '␣') or '∅'}→{b[j1:j2].replace(' ', '␣') or '∅'}")
    return out


# ------------------------------------------------------------ сомнительная разметка

def doubts(card: Card, same_arc: Optional[Dict[str, set]] = None, got: Optional[dict] = None) -> List[str]:
    """Почему эту проверенную карту стоит посмотреть еще раз: ошибка в «правильном» ответе портит обучение."""
    from .ocr import back as back_ocr
    from .ocr.front import find_country, reg_no_checksum_ok
    out = []
    if card.side == FRONT:
        digits = re.sub(r"\D", "", card.arc)
        if not card.arc:
            out.append("нет номера ID")
        elif len(digits) != 13:
            out.append(f"в номере ID {len(digits)} цифр вместо 13")
        elif not reg_no_checksum_ok(f"{digits[:6]}-{digits[6:]}"):
            out.append(CHECKSUM)
        if re.search(r"[^A-Za-z \-'.]", card.name):
            out.append("в ФИО не только латинские буквы")
        elif len(card.name.split()) < 2:
            out.append("в ФИО одно слово")
        if not card.country:
            out.append("нет страны")
        elif find_country([card.country]) != _plain("country", card.country):
            out.append("страна написана не так, как на картах")
        if same_arc and len(same_arc.get(digits, ())) > 1:
            out.append("у этого номера ID в базе разные ФИО")
    elif card.side == BACK:
        if re.search(r"[A-Za-z]{4,}", card.address):
            out.append("в адресе латинские буквы")
        elif not back_ocr.is_address(card.address):
            out.append("не похоже на корейский адрес")
    # OCR уверенно прочитал совсем другое — возможно, данные от другой карты
    seen = got or {"name": card.pred_name, "arc": card.pred_arc, "address": card.pred_address}
    for field in ("name", "arc") if card.side == FRONT else ("address",):
        a, b = _plain(field, getattr(card, field)), _plain(field, seen.get(field, ""))
        if len(a) > 5 and len(b) > 5 and SequenceMatcher(None, a, b, autojunk=False).ratio() < .45:
            out.append(f"на фото, похоже, другой {FIELDS[field].lower() if field != 'arc' else 'номер ID'}")
    return out


def doubtful(store: TrainingStore) -> Dict[int, List[str]]:
    """{карта: причины} по всем проверенным картам."""
    cards = [c for c in store.cards(training.DONE) if c.side in (FRONT, BACK)]
    same = {}
    for c in cards:
        if c.side == FRONT and c.arc:
            same.setdefault(re.sub(r"\D", "", c.arc), set()).add(_plain("name", c.name))
    last = load_last(store) or {}
    read = {r["id"]: r["got"] for r in last.get("cards", [])}
    found = {c.id: doubts(c, same, read.get(c.id)) for c in cards}
    # у части новых номеров контрольной цифры может не быть: если таких много, это не ошибка разметки
    fronts = sum(c.side == FRONT for c in cards)
    if sum(CHECKSUM in v for v in found.values()) > max(3, fronts * .1):
        found = {k: [x for x in v if x != CHECKSUM] for k, v in found.items()}
    return {k: v for k, v in found.items() if v}


# ------------------------------------------------------------ проверка

def _folder() -> Path:
    path = training.training_dir() / "quality"
    path.mkdir(exist_ok=True)
    return path


def photo_facts(path: Path) -> dict:
    """Условия съемки — чтобы понять, на каких фото OCR ошибается."""
    import cv2

    from .ocr.ocr_engine import find_card_corners, load_image
    img = load_image(path)
    pts = find_card_corners(img)
    gray = np.array(img.convert("L"))
    if pts is None:
        width = 0
    else:
        width = int(max(np.linalg.norm(pts[1] - pts[0]), np.linalg.norm(pts[2] - pts[1])))
        x, y, w, h = cv2.boundingRect(np.int32(pts))
        part = gray[max(0, y):y + h, max(0, x):x + w]
        gray = part if part.size else gray
    k = 900 / max(gray.shape)
    small = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    return {"photo": max(img.size), "card": width, "sharp": round(float(cv2.Laplacian(small, cv2.CV_64F).var())),
            "light": round(float(small.mean())), "glare": round(float((small > 250).mean()), 3)}


def is_check_card(card: Card) -> bool:
    """Отложенная карта: в обучение не попадает, поэтому проверка на ней честная."""
    return int(card.image_hash[:8], 16) % 5 == 0


def pick(store: TrainingStore, limit: int = 0, only_check: bool = False) -> List[Card]:
    """Карты для проверки: сначала отложенные; порядок случайный, но всегда один и тот же."""
    cards = [c for c in store.cards(training.DONE) if c.side in (FRONT, BACK) and c.path.exists()]
    if only_check:
        cards = [c for c in cards if is_check_card(c)]
    cards.sort(key=lambda c: (not is_check_card(c), c.image_hash))
    return cards[:limit] if limit else cards


def read_card(engine, card: Card) -> dict:
    from . import services
    if card.side == FRONT:
        data, _lines = engine.read_front(card.path)
        return {"name": data.name, "arc": data.reg_no, "country": data.country}
    return {"address": services._read_back(engine, card.path)[0]}


def check(cards: Iterable[Card], engine, progress: Callable[[str], None] = lambda _m: None, cancel=None,
          facts: bool = True, title: str = "") -> List[dict]:
    """Прочитать карты и сравнить: [{id, side, got, fields: {поле: {state, distance…}}, facts, check}]."""
    cards, rows, start = list(cards), [], time.time()
    for n, card in enumerate(cards, 1):
        if cancel and cancel():
            break
        left = (time.time() - start) / max(n - 1, 1) * (len(cards) - n + 1)
        progress(f"{title}{n} из {len(cards)}" + (f" · осталось ~{max(1, round(left / 60))} мин" if n > 3 else ""))
        try:
            got = read_card(engine, card)
        except Exception:  # noqa: BLE001 — битое фото не останавливает проверку
            got = {}
        fields = {f: compare(f, getattr(card, f), got.get(f, ""))
                  for f in (training.FIELDS_FRONT if card.side == FRONT else training.FIELDS_BACK) if getattr(card, f)}
        row = {"id": card.id, "side": card.side, "got": got, "fields": fields, "check": is_check_card(card)}
        if facts:
            try:
                row["facts"] = photo_facts(card.path)
            except Exception:  # noqa: BLE001
                row["facts"] = {}
        rows.append(row)
    return rows


def score(rows: List[dict]) -> Dict[str, dict]:
    """{поле: {ok, near, wrong, empty, total}}"""
    out = {}
    for r in rows:
        for f, x in r["fields"].items():
            s = out.setdefault(f, {OK: 0, NEAR: 0, WRONG: 0, EMPTY: 0, "total": 0})
            s[x["state"]] += 1
            s["total"] += 1
    return out


def share(rows: List[dict]) -> float:
    """Доля полей, прочитанных полностью верно."""
    s = score(rows).values()
    return sum(x[OK] for x in s) / max(sum(x["total"] for x in s), 1)


def run(store: TrainingStore, limit: int = 0, progress: Callable[[str], None] = lambda _m: None, cancel=None) -> dict:
    """Проверка текущей модели; если подключена дообученная — еще и стандартной, на отложенных картах."""
    from . import ocr_trainer
    from .ocr.ocr_engine import OcrEngine
    cards = pick(store, limit)
    rows = check(cards, OcrEngine.get(), progress, cancel)
    trained = [k for k in ocr_trainer.MODELS if ocr_trainer.active_model(k)]
    result = {"date": datetime.now().isoformat(timespec="seconds"), "cards": rows, "score": score(rows),
              "trained": trained, "all": len(pick(store))}
    if trained and not (cancel and cancel()):
        own = [r for r in rows if r["check"]]
        base = check([c for c in cards if is_check_card(c)][:len(own)], OcrEngine(trained=False), progress, cancel,
                     facts=False, title="стандартная модель: ")
        result["compare"] = {"trained": score(own), "stock": score(base), "cards": len(base)}
    (_folder() / "last.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    past = history()
    past.append({"date": result["date"], "cards": len(rows), "trained": trained,
                 "ok": {f: round(s[OK] / max(s["total"], 1), 4) for f, s in result["score"].items()}})
    (_folder() / "history.json").write_text(json.dumps(past[-50:], ensure_ascii=False), encoding="utf-8")
    return result


def load_last(_store=None) -> Optional[dict]:
    try:
        return json.loads((_folder() / "last.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def history() -> List[dict]:
    try:
        return json.loads((_folder() / "history.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def mistakes(result: Optional[dict]) -> Dict[int, List[str]]:
    """{карта: что прочитано неверно} по последней проверке."""
    out = {}
    for r in (result or {}).get("cards", []):
        bad = [f"{FIELDS[f]}: " + ("не прочитано" if x["state"] == EMPTY else f"прочитано «{r['got'].get(f, '')}»")
               for f, x in r["fields"].items() if x["state"] != OK]
        if bad:
            out[r["id"]] = bad
    return out


# ------------------------------------------------------------ отчет

def summary(result: dict) -> str:
    """Коротко для экрана."""
    lines = []
    for f, title in FIELDS.items():
        s = result["score"].get(f)
        if s:
            lines.append(f"{title}: верно {s[OK]} из {s['total']} ({s[OK] * 100 // s['total']}%)"
                         f" · 1–2 знака: {s[NEAR]} · хуже: {s[WRONG]} · не прочитано: {s[EMPTY]}")
    return "\n".join(lines)


def report(store: TrainingStore, result: dict) -> str:
    """Отчет для разработчика. Личных данных нет: ни имен, ни номеров, ни адресов, ни имен файлов."""
    from . import __version__
    from .ocr import ocr_engine
    from .ocr_trainer import history as models_history
    cards = {c.id: c for c in store.cards()}
    out = ["ОТЧЕТ О ТОЧНОСТИ OCR (без личных данных)", f"дата проверки: {result['date']}",
           f"версия: {__version__} · новый поиск углов: {'да' if ocr_engine.NEW_FINDER else 'нет'}",
           f"проверено карт: {len(result['cards'])} из {result['all']}",
           "дообученные модели: " + (", ".join(result["trained"]) or "нет"), "", summary(result), ""]
    if result.get("compare"):
        c = result["compare"]
        out.append(f"ДООБУЧЕННАЯ ПРОТИВ СТАНДАРТНОЙ (отложенные карты: {c['cards']}), верно полностью:")
        for f in FIELDS:
            a, b = c["trained"].get(f), c["stock"].get(f)
            if a and b:
                out.append(f"  {FIELDS[f]}: {a[OK]}/{a['total']} против {b[OK]}/{b['total']}")
        out.append("")
    for key, h in models_history().items():
        out.append(f"модель {key}: {h.get('date', '')}, {h.get('before', 0):.3f} → {h.get('after', 0):.3f}")
    pairs = {f: Counter() for f in FIELDS}
    kinds = Counter()
    for r in result["cards"]:
        card = cards.get(r["id"])
        for f, x in r["fields"].items():
            if x["state"] != OK and card:
                pairs[f].update(confusions(f, getattr(card, f), r["got"].get(f, "")))
                if x.get("kind"):
                    kinds[x["kind"]] += 1
    out.append("\nЧТО ПУТАЕТСЯ (надо→прочитано, ∅ — нет знака, ␣ — пробел):")
    for f, c in pairs.items():
        if c:
            out.append(f"  {FIELDS[f]}: " + ", ".join(f"{k} ×{n}" for k, n in c.most_common(25)))
    out.append("  ошибки в ФИО: " + (", ".join(f"{k} — {n}" for k, n in kinds.most_common()) or "нет"))
    out.append("\nУСЛОВИЯ СЪЕМКИ (доля полей, прочитанных верно):")
    for title, key, steps in (("ширина карты, точек", "card", (1, 500, 800, 1200, 2000)),
                              ("резкость", "sharp", (100, 300, 700, 1500)), ("яркость", "light", (80, 120, 160, 200)),
                              ("блик, доля", "glare", (.01, .05, .15))):
        groups = {}
        for r in result["cards"]:
            v = r.get("facts", {}).get(key)
            if v is not None:
                groups.setdefault(sum(v >= s for s in steps), []).append(r)
        names = ["не найдена" if key == "card" else f"<{steps[0]}"] + [f"{a}–{b}" for a, b in zip(steps, steps[1:])] + [f"≥{steps[-1]}"]
        out.append(f"  {title}: " + "; ".join(f"{names[g]}: {share(rs) * 100:.0f}% ({len(rs)})" for g, rs in sorted(groups.items())))
    out.append("\nКАРТЫ С ОШИБКАМИ (номер по порядку; число — на сколько знаков):")
    for n, r in enumerate(result["cards"], 1):
        bad = [f"{f}:{x['state']}{x['distance']}" + (f"/{x['kind']}" if x.get("kind") else "")
               for f, x in r["fields"].items() if x["state"] != OK]
        if bad:
            fc = r.get("facts", {})
            out.append(f"  {n} {r['side']} {' '.join(bad)} | карта {fc.get('card', '?')} резк {fc.get('sharp', '?')} "
                       f"свет {fc.get('light', '?')} блик {fc.get('glare', '?')}{' отлож' if r['check'] else ''}")
    d = Counter(x for reasons in doubtful(store).values() for x in reasons)
    out.append("\nСОМНИТЕЛЬНАЯ РАЗМЕТКА: " + (", ".join(f"{k} — {n}" for k, n in d.most_common()) or "нет"))
    out.append("\nПРОШЛЫЕ ПРОВЕРКИ:")
    out += [f"  {h['date']} карт {h['cards']}: " + ", ".join(f"{FIELDS[f]} {v * 100:.0f}%" for f, v in h["ok"].items())
            for h in history()[-10:]]
    return "\n".join(out)
