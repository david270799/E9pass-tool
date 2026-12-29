"""Образцы фото ID для настройки обрезки — без личных данных.

Внутренность карты закрывается целиком (имя, номер, лицо, адрес, печать): видны только узкая кромка карты
и то, что рядом с ней. Все дальше от карты — крупная мозаика, любой текст вне карты закрашен. Имена файлов
и сведения о съемке не сохраняются. Если карта на фото не нашлась, прятать нечего наверняка — такое фото
в набор не попадает. Все — на этом компьютере; отправляет ZIP сам человек, посмотрев каждое фото.
"""

import io
import json
import logging
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

import cv2
import numpy as np
from PIL import Image

from . import scan, services
from .db import BUILTIN_BACK, BUILTIN_FRONT, Database
from .ocr.ocr_engine import OcrEngine, find_card_corners, load_image

log = logging.getLogger("e9pay")
SIZE = 1600          # длинная сторона образца
RIM = 0.035          # видимая кромка карты — доля ее ширины
NEAR = 0.08          # сколько стола вокруг карты видно четко
LIMIT = 80


@dataclass
class Sample:
    image: Image.Image
    info: dict                    # углы и размер, без имен


@dataclass
class Result:
    samples: List[Sample] = field(default_factory=list)
    skipped: int = 0              # карта не нашлась или текст не удалось закрыть


def collect(db: Database, engine: Optional[OcrEngine] = None, progress: Callable[[str], None] = lambda _t: None,
            limit: int = LIMIT) -> Result:
    engine = engine or OcrEngine.get()
    todo = []
    for c in reversed(db.all_clients()):
        for d in db.documents(c.id):
            if d.is_processed_scan or d.doc_type not in (BUILTIN_FRONT, BUILTIN_BACK) or not d.path.exists():
                continue
            side = "front" if d.doc_type == BUILTIN_FRONT else "back"
            saved = services.scan_settings(c, "ID_front" if side == "front" else "ID_back", d.path)
            todo.append((d.path, side, saved))
    todo.sort(key=lambda t: t[2] is None)      # где углы уже ставил человек — самые полезные
    res = Result()
    for path, side, saved in todo:
        if len(res.samples) >= limit:
            break
        progress(f"{len(res.samples) + res.skipped + 1} из {min(len(todo), limit)}")
        try:
            s = make(engine, path, side, saved)
        except Exception:  # noqa: BLE001 — битое фото набор не останавливает
            log.exception("образец")
            s = None
        if s is None:
            res.skipped += 1
        else:
            res.samples.append(s)
    return res


def make(engine: OcrEngine, path: Path, side: str, saved: Optional[dict] = None) -> Optional[Sample]:
    img = load_image(path).convert("RGB")
    if saved and saved.get("rotate", 0) % 360:
        img = img.rotate(saved["rotate"], expand=True)
    k = min(1.0, SIZE / max(img.size))
    if k < 1:
        img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    auto = find_card_corners(img)
    manual = np.array(saved["corners"], np.float32) * k if saved and saved.get("corners") else None
    corners = manual if manual is not None else auto
    if corners is None:
        return None
    boxes = _boxes(engine, img)
    if not _whole_card(corners, boxes, trusted=manual is not None):
        return None
    out = hide(np.array(img), corners, boxes)
    left = _boxes(engine, Image.fromarray(out))          # проверка: текста не осталось
    if left:
        out = _cover(out, left)
        if _boxes(engine, Image.fromarray(out)):
            return None
    points = lambda p: None if p is None else [[round(float(x), 1), round(float(y), 1)] for x, y in p]
    return Sample(Image.fromarray(out), {"side": side, "size": [img.width, img.height],
                                         "manual": points(manual), "auto": points(auto)})


def _boxes(engine: OcrEngine, img: Image.Image) -> List[np.ndarray]:
    return [np.array(box, np.float32) for box, text, _s in engine.readtext(img) if any(ch.isalnum() for ch in text)]


def _whole_card(corners, boxes, trusted: bool) -> bool:
    """Рамка — действительно вся карта: похожа на нее пропорциями, и текст внутри нее."""
    w, h = scan._target_size(np.array(corners, np.float32))
    if not 0.85 < max(w, h) / min(w, h) / scan.CARD_RATIO < 1.18:
        return False
    if trusted or not boxes:
        return trusted
    poly = np.array(corners, np.float32)
    inside = sum(cv2.pointPolygonTest(poly, tuple(map(float, b.mean(axis=0))), False) >= 0 for b in boxes)
    return inside >= 0.9 * len(boxes)


def _inner(corners, by: float) -> np.ndarray:
    """Рамка карты, сдвинутая внутрь на долю by ее ширины (отрицательная — наружу)."""
    y = by * scan.CARD_RATIO
    unit = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], np.float32)
    pts = np.array(corners, np.float32)
    if np.linalg.norm(pts[1] - pts[0]) < np.linalg.norm(pts[3] - pts[0]):   # карта стоит на боку
        dx, dy = y, by
    else:
        dx, dy = by, y
    m = cv2.getPerspectiveTransform(unit, pts)
    box = np.array([[[dx, dy], [1 - dx, dy], [1 - dx, 1 - dy], [dx, 1 - dy]]], np.float32)
    return cv2.perspectiveTransform(box, m)[0]


def _mask(shape, *polygons) -> np.ndarray:
    m = np.zeros(shape[:2], np.uint8)
    for p in polygons:
        cv2.fillPoly(m, [np.round(p).astype(np.int32)], 1)
    return m > 0


def _coarse(img: np.ndarray, cells: int) -> np.ndarray:
    h, w = img.shape[:2]
    k = cells / max(h, w)
    small = cv2.resize(img, (max(2, round(w * k)), max(2, round(h * k))), interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def hide(img: np.ndarray, corners, boxes) -> np.ndarray:
    out = np.where(_mask(img.shape, _inner(corners, -NEAR))[..., None], img, _coarse(img, 26))
    card = _mask(img.shape, corners)
    out = _cover(out, boxes)
    out[_mask(img.shape, _inner(corners, RIM))] = np.median(img[card], axis=0) if card.any() else 200
    return out.astype(np.uint8)


def _cover(img: np.ndarray, boxes) -> np.ndarray:
    """Закрасить текст ровным цветом его окружения, с запасом."""
    out = img.copy()
    for b in boxes:
        c = b.mean(axis=0)
        size = min(np.linalg.norm(b[1] - b[0]), np.linalg.norm(b[2] - b[1]))
        far = np.linalg.norm(b - c, axis=1, keepdims=True)
        area = _mask(img.shape, c + (b - c) * (1 + size * 0.5 / np.maximum(far, 1)))
        if area.any():
            out[area] = np.median(img[area], axis=0)
    return out


def save_zip(samples: List[Sample], out_path: Path) -> Path:
    """ZIP: 001.jpg, 002.jpg… и corners.json (только углы и размеры)."""
    index = []
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_STORED) as z:
        for n, s in enumerate(samples, start=1):
            name, buf = f"{n:03d}.jpg", io.BytesIO()
            s.image.save(buf, "JPEG", quality=90)        # новый файл: без EXIF и геометки
            z.writestr(name, buf.getvalue())
            index.append({"file": name, **s.info})
        z.writestr("corners.json", json.dumps(index, ensure_ascii=False, indent=1))
    return Path(out_path)
