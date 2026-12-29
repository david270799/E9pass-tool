"""Обработка фото ID: выравнивание по 4 углам, стиль скана, скругленные углы, лист А4."""

from pathlib import Path
from typing import Optional, Sequence

import cv2
import numpy as np
from PIL import Image

A4_MM = (210, 297)
DPI = 300
CARD_RATIO = 85.6 / 54.0

FILTER_ORIGINAL, FILTER_ENHANCE, FILTER_VIVID = "original", "enhance", "vivid"
FILTER_TEXT = "text"
# стили скана: (код, название, пояснение); прежние «Контраст» и «Чистый скан» открываются как «Улучшить»
FILTERS = (
    (FILTER_ORIGINAL, "Оригинал", "Как на фото, без обработки"),
    (FILTER_ENHANCE, "Улучшить", "Убирает тени и желтизну, выравнивает свет, цвета карты естественные"),
    (FILTER_VIVID, "Яркий", "Фон белее, цвета сочнее — для бледных и темных фото"),
    (FILTER_TEXT, "Текст", "Буквы и цифры темнее и четче — для нерезких фото"),
)
CORNER_RADIUS = 3.18 / 85.6  # радиус скругления угла ID-карты (ISO 7810) к ее ширине


# как делать скан, если не сказано иначе (меняется в «Настройки → ID-карты»)
AUTO = {"filter": FILTER_ENHANCE, "strength": 50, "margin": 10, "rounded": True,
        "exact": True, "clean": True, "fill": True}
VERSION = 2                  # обработка краев: 1 — до образцов, 2 — новая (сканы помнят, какой сделаны)
MAX_FILL = 0.05              # дорисовывается не больше этой доли стороны карты


def warp_perspective(img: Image.Image, corners: Sequence[Sequence[float]], exact: bool = False,
                     fill: bool = False, trim: bool = False, limit: int = 0) -> Image.Image:
    """Вырезает четырехугольник (tl, tr, br, bl) и выпрямляет его в прямоугольник.

    exact — точные пропорции ID-карты (85.6 × 54 мм), если рамка на них похожа: скан не растянут.
    fill — угол стоит за краем фото: недостающий край дорисовать (без fill — белым).
    trim — рамка вышла чуть шире карты: подтянуть картинку к настоящему краю, чтобы стол не попал в скан.
    limit — длинная сторона скана не больше стольких пикселей.
    """
    pts = np.array(corners, dtype="float32")
    width, height = _target_size(pts, exact)
    if limit and max(width, height) > limit:
        k = limit / max(width, height)
        width, height = round(width * k), round(height * k)
    m = cv2.getPerspectiveTransform(np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
                                             "float32"), pts)
    src = np.array(img.convert("RGB"))
    shifts = _table_strips(src, m, width, height) if trim else None
    if shifts is None:
        out = cv2.warpPerspective(src, m, (width, height), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                                  borderMode=cv2.BORDER_REPLICATE)
        missing = _missing(src.shape[:2], m, (width, height))
    else:
        x, y = _photo_points(m, *_pull_in(width, height, shifts))
        out = cv2.remap(src, x, y, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        h, w = src.shape[:2]
        missing = ((x < 0) | (y < 0) | (x > w - 1) | (y > h - 1)).astype(np.uint8)
    if missing.any():
        out = _fill_edge(out, missing) if fill else np.where(missing[..., None] > 0, 255, out).astype(np.uint8)
    result = Image.fromarray(out)
    if result.height > result.width:  # карта горизонтальная
        result = result.rotate(90, expand=True)
    return result


def cut_card(img: Image.Image, corners: Sequence[Sequence[float]], limit: int = 2480) -> Image.Image:
    """Карта с фото по рамке, с учетом настроек AUTO. Крупнее ширины листа А4 (2480 точек) скан не нужен."""
    if not AUTO["fill"]:                         # без дорисовки рамка не выходит за край фото
        corners = [(min(max(x, 0), img.width - 1), min(max(y, 0), img.height - 1)) for x, y in corners]
    return warp_perspective(img, corners, exact=AUTO["exact"], fill=AUTO["fill"], trim=AUTO["clean"], limit=limit)


def _photo_points(m, x, y):
    """Точки скана → точки фото."""
    d = m[2, 0] * x + m[2, 1] * y + m[2, 2]
    return ((m[0, 0] * x + m[0, 1] * y + m[0, 2]) / d).astype(np.float32), \
           ((m[1, 0] * x + m[1, 1] * y + m[1, 2]) / d).astype(np.float32)


def _pull_in(width: int, height: int, shifts):
    """Сетка скана, у которой край каждой стороны сдвинут внутрь на shifts (верх, право, низ, лево)."""
    top, right, bottom, left = shifts
    x, y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    u, v = x / max(width - 1, 1), y / max(height - 1, 1)
    return (x + left[:, None] * (1 - u) - right[:, None] * u, y + top[None] * (1 - v) - bottom[None] * v)


def _table_strips(src, m, width: int, height: int):
    """Насколько вдоль каждой стороны рамка заходит на стол, в пикселях скана: (верх, право, низ, лево)
    или None, если рамка точная. Ищем настоящий край карты не дальше 2,2% ее ширины внутрь."""
    k = max(1.0, max(width, height) / 850)                      # считаем на скане шириной около 850
    w, h = int(round(width / k)), int(round(height / k))
    out, deep, inside = 20, 3, round(.022 * max(w, h))
    grid = np.meshgrid(np.arange(-out, w + out, dtype=np.float32) * k, np.arange(-out, h + out, dtype=np.float32) * k)
    px, py = _photo_points(m, *grid)
    small = cv2.resize(src, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA) if k > 1.5 else src
    f = small.shape[1] / src.shape[1]
    view = cv2.remap(small, px * f, py * f, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    lab = cv2.cvtColor(cv2.GaussianBlur(view, (0, 0), .8), cv2.COLOR_RGB2LAB).astype(np.float32)
    seen = ((px >= 0) & (py >= 0) & (px <= src.shape[1] - 1) & (py <= src.shape[0] - 1)).astype(np.float32)
    shifts, any_found = [], False
    for turn, length, full in ((0, w, width), (1, h, height), (2, w, width), (3, h, height)):
        # каждая сторона — как верхняя: строки — глубина, столбцы — вдоль стороны
        a, ok = np.rot90(lab, turn), np.rot90(seen, turn)
        found = _strip_of_side(a[:out + inside + 12, out:out + length], ok[:out + inside + 12, out:out + length],
                               out, inside, deep)
        if found is None:
            shifts.append(np.zeros(full, np.float32))
            continue
        any_found = True
        found = np.interp(np.linspace(0, length - 1, full), np.arange(length), found).astype(np.float32) * k
        shifts.append(found[::-1].copy() if turn in (2, 3) else found)       # после поворота счет идет с другого конца
    # np.rot90 против часовой: 1 — правая сторона, 2 — нижняя, 3 — левая
    return shifts if any_found else None


def _strip_of_side(lab, seen, out: int, inside: int, deep: int):
    """Ширина полоски стола вдоль стороны (по столбцам) или None. lab: строка out — сама рамка."""
    rows, cols = lab.shape[:2]
    total = np.concatenate([np.zeros((1, cols, 3), np.float32), np.cumsum(lab, axis=0)])
    lo, hi = out - 10, out + inside                             # где может быть край карты
    at = np.arange(lo, hi + 1)
    card = (total[at + deep + 1] - total[at + 1]) / deep          # сразу за краем — карта
    table = (total[at] - total[at - deep]) / deep               # сразу перед ним — стол
    step = np.linalg.norm(card - table, axis=2)
    step = step / (step + 18) * (seen[at - deep] > 0)           # без «потолка»: иначе у резкого края нет вершины
    step = cv2.blur(step, (9, 1))
    # путь вдоль стороны: сильная граница без скачков, при равных — ближе к рамке
    cost = -step + .004 * np.abs(at - out)[:, None]
    best, back = cost[:, 0].copy(), np.zeros((len(at), cols), np.int8)
    for c in range(1, cols):
        near = np.stack([np.r_[np.inf, best[:-1]] + .06, best, np.r_[best[1:], np.inf] + .06])
        move = near.argmin(axis=0)
        back[:, c] = move - 1
        best = near[move, np.arange(len(at))] + cost[:, c]
    path = np.empty(cols, int)
    path[-1] = int(best.argmin())
    for c in range(cols - 1, 0, -1):
        path[c - 1] = path[c] + back[path[c], c]
    middle = slice(int(cols * .06), int(cols * .94))            # концы — скругленные углы карты
    power = step[path, np.arange(cols)]
    if np.median(power[middle]) < .3:
        return None
    edge = _smooth_edge(at[path] - out, power * (seen[np.maximum(at[path] - deep, 0), np.arange(cols)] > 0), middle)
    if edge is None:
        return None
    # полоска между рамкой и краем должна быть похожа на стол, а не на карту
    lines = np.arange(rows)[:, None]
    strip = (lines >= out) & (lines < edge[None] + out - .5)
    if edge[middle].max() < -2:                                 # рамка внутри карты — стола в скане нет
        return None
    if strip[:, middle].sum() > cols * .25:
        row = np.clip(np.rint(edge).astype(int) + out, 0, rows - 10)
        far = (total[out - 2] - total[out - 12]) / 10
        own = (total[row + 9, np.arange(cols)] - total[row + 2, np.arange(cols)]) / 7
        to_table = np.linalg.norm(lab - far[None], axis=2)[:, middle][strip[:, middle]].mean()
        to_card = np.linalg.norm(lab - own[None], axis=2)[:, middle][strip[:, middle]].mean()
        if to_table > to_card:
            return None
    return np.maximum(edge + 2.0, 0)                            # с запасом 0,2 мм: сам край бывает с темной каймой


def _smooth_edge(depth, weight, middle):
    """Край карты — прямая с небольшим плавным изгибом (объектив): волны и скачки исказили бы текст на скане."""
    x = np.linspace(-1, 1, len(depth))
    use = np.zeros(len(depth), bool)
    use[middle] = True
    w = weight * use
    if (w > .25).sum() < use.sum() * .4:
        return None
    fit = np.array([0.0, 0.0, np.median(depth[w > .25])])
    for size in (6, 4, 2.5, 1.5, 1.5):                          # выбросы (тень, рисунок стола) — без веса
        err = np.abs(depth - np.polyval(fit, x))
        k = w * (err < size * 2) / (1 + (err / size) ** 2)
        if (k > .05).sum() < use.sum() * .3:
            return None
        bend = np.sqrt(1.5 * k.sum() / len(depth))              # изгиб — только если он ясно виден
        a = np.vstack([np.vander(x, 3) * np.sqrt(k)[:, None], [[bend * np.sqrt(len(depth)) * .3, 0, 0]]])
        fit = np.linalg.lstsq(a, np.r_[depth * np.sqrt(k), 0], rcond=None)[0]
    return np.polyval(fit, x).astype(np.float32)


def _target_size(pts: np.ndarray, exact: bool = False):
    tl, tr, br, bl = pts
    width = max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl), 10)
    height = max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl), 10)
    if exact:
        ratio = CARD_RATIO if width >= height else 1 / CARD_RATIO
        if 0.8 < width / height / ratio < 1.25:  # иначе это не карта целиком — пропорции не трогаем
            width, height = max(width, height * ratio), max(height, width / ratio)
    return int(width), int(height)


def _missing(shape, m, size) -> np.ndarray:
    """Где на скане нет фотографии (рамка вышла за ее край): маска 0/1. m — из скана в фото."""
    h, w = shape
    inside = cv2.warpPerspective(np.full((h, w), 255, np.uint8), m, size, flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
    return (inside < 128).astype(np.uint8)


def _fill_edge(card: np.ndarray, missing: np.ndarray) -> np.ndarray:
    """Продолжить карту на недостающий край: цвет — у ближайших точек кромки, узор — ее же отражение.
    Темные пятна (буквы, фото) не отражаются: новых букв и цифр здесь не появляется."""
    hole = cv2.dilate(missing, np.ones((5, 5), np.uint8))       # самый край фото бывает темным — тоже закрыть
    if hole.all():
        return card
    img, ok = card.astype(np.float32), 1 - hole.astype(np.float32)
    scale = max(card.shape[:2]) / 850

    def smooth(sigma):
        return cv2.GaussianBlur(img * ok[..., None], (0, 0), sigma) / np.maximum(cv2.GaussianBlur(ok, (0, 0), sigma), 1e-3)[..., None]
    base, wide = smooth(3 * scale), smooth(14 * scale)
    _d, labels = cv2.distanceTransformWithLabels(hole, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    ys, xs = np.nonzero(hole == 0)
    order = np.zeros(labels.max() + 1, np.int64)
    order[labels[ys, xs]] = np.arange(len(ys))
    hy, hx = np.nonzero(hole)
    near = order[labels[hy, hx]]
    ny, nx = ys[near], xs[near]                                 # ближайшая настоящая точка
    depth = np.hypot(hy - ny, hx - nx)
    # цвет: у самой кромки — точный, дальше — плавнее
    a = np.minimum(depth / (10 * scale), 1)[:, None]
    color = base[ny, nx] * (1 - a) + wide[ny, nx] * a
    # узор: отражение полоски шириной 9 точек, туда и обратно
    band = max(4.0, 9 * scale)
    back = band - np.abs(depth % (2 * band) - band)
    unit = np.maximum(depth, 1e-3)
    ry = np.clip(np.rint(ny + (ny - hy) / unit * back), 0, card.shape[0] - 1).astype(int)
    rx = np.clip(np.rint(nx + (nx - hx) / unit * back), 0, card.shape[1] - 1).astype(int)
    detail = (img[ry, rx] - base[ry, rx]) * ok[ry, rx][:, None]
    detail[detail.mean(axis=1) < -26] = 0
    out = card.copy()
    out[hy, hx] = np.clip(color + np.clip(detail, -22, 22), 0, 255).astype(np.uint8)
    return out


def text_is_cut(img: Image.Image, corners: Sequence[Sequence[float]]) -> bool:
    """Рамка вышла за край фото, и прямо у этого края есть буквы: дорисовать их нельзя, нужно новое фото."""
    pts = np.array(corners, dtype="float32")
    size = _target_size(pts)
    m = cv2.getPerspectiveTransform(np.array([[0, 0], [size[0] - 1, 0], [size[0] - 1, size[1] - 1],
                                              [0, size[1] - 1]], "float32"), pts)
    src = np.array(img.convert("RGB"))
    missing = _missing(src.shape[:2], m, size)
    if not missing.any():
        return False
    card = cv2.warpPerspective(src, m, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_REPLICATE)
    scale = max(size) / 850
    gray = cv2.GaussianBlur(cv2.cvtColor(card, cv2.COLOR_RGB2GRAY), (0, 0), 1.2 * scale)
    # штрихи букв темнее всего вокруг себя; полосы и узор карты — нет
    k = int(17 * scale) | 1
    strokes = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    near = cv2.dilate(missing, np.ones((5, 5), np.uint8))
    band = int(11 * scale) | 1
    ring = (cv2.dilate(near, np.ones((band, band), np.uint8)) > 0) & (near == 0)
    c = round(.055 * max(size))                                 # в скругленных углах карты виден стол — это не буквы
    for y in (slice(0, c), slice(-c, None)):
        for x in (slice(0, c), slice(-c, None)):
            ring[y, x] = False
    dark = (ring & (strokes > 41)).astype(np.uint8)
    _n, _lab, stats, _c = cv2.connectedComponentsWithStats(dark, connectivity=8)
    return bool((stats[1:, cv2.CC_STAT_AREA] >= 14 * scale * scale).any())


def snap_corner(img: np.ndarray, corners: Sequence[Sequence[float]], index: int, radius: float):
    """Магнит: край карты рядом с двумя сторонами этого угла → точное место угла (или None, если края не видно).

    img — card_finder.features(фото); radius — насколько далеко искать, в его пикселях.
    """
    from .ocr.card_finder import best_line
    pts = np.array(corners, np.float64)
    here, before, after = pts[index], pts[index - 1], pts[(index + 1) % 4]
    center, step = pts.mean(axis=0), max(.5, radius / 16)
    sides = []
    for p, q in ((before, here), (here, after)):
        if np.linalg.norm(q - p) < 40:
            return None
        a, b, power = best_line(img, p, q, center, radius, step, radius, .12)
        sides.append((a, b) if power > .12 else None)
    if sides == [None, None]:
        return None
    p = intersect(*(sides[0] or (before, here)), *(sides[1] or (here, after)))
    if p is None or np.linalg.norm(p - here) > radius * 1.5:
        return None
    return float(p[0]), float(p[1])


def intersect(p1, p2, p3, p4):
    """Точка пересечения прямых p1p2 и p3p4 (None — параллельны)."""
    d1, d2 = np.subtract(p2, p1).astype(float), np.subtract(p4, p3).astype(float)
    det = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(det) < 1e-6 * (np.linalg.norm(d1) * np.linalg.norm(d2) + 1e-9):
        return None
    t = ((p3[0] - p1[0]) * d2[1] - (p3[1] - p1[1]) * d2[0]) / det
    return np.array([p1[0] + t * d1[0], p1[1] + t * d1[1]])


def round_corners(card: Image.Image, fill=(255, 255, 255)) -> Image.Image:
    """Углы карты скруглены: то, что за скруглением (стол, фон), закрашивается белым —
    так точки можно ставить на «острые» углы, и фон в углах не виден."""
    w, h = card.size
    r = max(2, round(max(w, h) * CORNER_RADIUS))
    mask = np.zeros((h, w), np.uint8)
    cv2.rectangle(mask, (r, 0), (w - 1 - r, h - 1), 255, -1)
    cv2.rectangle(mask, (0, r), (w - 1, h - 1 - r), 255, -1)
    for cx, cy in ((r, r), (w - 1 - r, r), (r, h - 1 - r), (w - 1 - r, h - 1 - r)):
        cv2.circle(mask, (cx, cy), r, 255, -1, lineType=cv2.LINE_AA)
    arr = np.array(card.convert("RGB")).astype(np.float32)
    a = (mask.astype(np.float32) / 255)[..., None]
    out = arr * a + np.array(fill, np.float32) * (1 - a)
    return Image.fromarray(out.astype(np.uint8))


def enhance(arr: np.ndarray, strength: int = 50) -> np.ndarray:
    """«Улучшить»: выравнивает освещение (убирает тени и неравномерный свет), делает фон карты чисто
    светлым и нейтральным, добавляет локальный контраст, чуть ярче цвета, резкость текста и легкое
    шумоподавление. Фото и цвета карты остаются цветными."""
    h, w = arr.shape[:2]
    # фон / освещение: темное (текст, фото) «закрашиваем» светлым вокруг — расширением по уменьшенной копии,
    # иначе вокруг фото появится светлый ореол
    f = 4
    small = cv2.resize(arr, (max(1, w // f), max(1, h // f)), interpolation=cv2.INTER_AREA)
    k = max(15, (max(small.shape[:2]) // 3) | 1)
    bg = cv2.dilate(small, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    bg = cv2.GaussianBlur(bg, (0, 0), k / 3)
    bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    flat = np.clip(arr.astype(np.float32) / np.maximum(bg, 1) * 242, 0, 255).astype(np.uint8)
    flat = cv2.fastNlMeansDenoisingColored(flat, None, 3, 3, 5, 9)
    lab = cv2.cvtColor(flat, cv2.COLOR_RGB2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=1.4, tileGridSize=(8, 8)).apply(l)
    out = cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2RGB)
    hsv = cv2.cvtColor(out, cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[..., 1] = np.clip(hsv[..., 1] * 1.15, 0, 255)
    out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)
    blur = cv2.GaussianBlur(out, (0, 0), 1.2)
    out = cv2.addWeighted(out, 1.5, blur, -0.5, 0)  # резкость текста
    alpha = 0.4 + strength / 100 * 0.6           # сила: насколько заметно улучшение
    return cv2.addWeighted(out, alpha, arr, 1 - alpha, 0)


def _vivid(arr: np.ndarray) -> np.ndarray:
    """«Яркий»: светлые места фона — почти белые, темное — темнее, цвета сочнее."""
    lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).astype(np.float32)
    lo, hi = np.percentile(lab[..., 0], (1, 80))
    x = np.clip((lab[..., 0] - lo) / max(hi - lo, 1), 0, 1.15)
    lab[..., 0] = np.clip(18 + 226 * x ** 1.1, 0, 252)
    lab[..., 1:] = 128 + (lab[..., 1:] - 128) * 1.45
    return cv2.cvtColor(np.clip(lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB)


def _dark_strokes(arr: np.ndarray) -> np.ndarray:
    """«Текст»: тонкие темные штрихи (буквы, цифры) темнее и резче; фото и фон почти не меняются."""
    lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
    light = lab[..., 0]
    k = max(5, round(max(arr.shape[:2]) * 0.012)) | 1
    strokes = cv2.morphologyEx(light, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    extra = np.clip(strokes.astype(np.float32) - 8, 0, None) * 1.3      # до 8 — рисунок фона и шум
    lab[..., 0] = np.clip(light - extra, 0, 255).astype(np.uint8)
    out = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    return cv2.addWeighted(out, 1.6, cv2.GaussianBlur(out, (0, 0), 1.0), -0.6, 0)


def apply_filter(img: Image.Image, mode: str, strength: int = 50) -> Image.Image:
    """strength 0..100 — насколько заметна обработка."""
    if mode == FILTER_ORIGINAL:
        return img
    arr = np.array(img.convert("RGB"))
    if mode not in (FILTER_VIVID, FILTER_TEXT):
        return Image.fromarray(enhance(arr, strength))
    base = enhance(arr, 100)
    out = _vivid(base) if mode == FILTER_VIVID else _dark_strokes(base)
    alpha = 0.4 + strength / 100 * 0.6
    return Image.fromarray(cv2.addWeighted(out, alpha, arr, 1 - alpha, 0))


def a4_page(card: Image.Image, margin_mm: float = 10, dpi: int = DPI) -> Image.Image:
    """Лист А4 (книжный): белое поле, карта на всю ширину между полями, по центру, белое поле."""
    page_w = round(A4_MM[0] / 25.4 * dpi)
    page_h = round(A4_MM[1] / 25.4 * dpi)
    page = Image.new("RGB", (page_w, page_h), "white")
    if card.height > card.width:
        card = card.rotate(90, expand=True)
    margin = round(margin_mm / 25.4 * dpi)
    target_w = page_w - 2 * margin
    target_h = round(target_w * card.height / card.width)
    resized = card.resize((target_w, target_h), Image.LANCZOS)
    page.paste(resized, ((page_w - target_w) // 2, (page_h - target_h) // 2))
    return page


def save_a4_pdf(card: Image.Image, out_path: Path, margin_mm: float = 10) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    a4_page(card, margin_mm).save(out_path, "PDF", resolution=DPI)
    return out_path


def process_id_photo(src: Path, out_dir: Path, corners: Optional[Sequence] = None,
                     filter_mode: str = FILTER_ENHANCE, strength: int = 50,
                     margin_mm: float = 10, stem: str = "ID_front", rotate: int = 0,
                     make_pdf: bool = True, rounded: bool = True):
    """Полный цикл для фото ID: (путь к обработанному PNG, путь к PDF на А4 или None).

    corners — в пикселях изображения после поворота rotate (градусы против часовой). Угол за краем фото —
    недостающий край дорисовывается фоном карты. Пропорции, дорисовка и чистка краев — по AUTO.
    """
    from .ocr.ocr_engine import find_card_corners, load_image

    img = load_image(src)
    if rotate % 360:
        img = img.rotate(rotate, expand=True)
    if corners is None:
        corners = find_card_corners(img)
    card = cut_card(img, corners) if corners is not None else img
    card = apply_filter(card, filter_mode, strength)
    if rounded and corners is not None:
        card = round_corners(card)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    png = out_dir / f"{stem}_scan.png"
    card.save(png, compress_level=3)
    pdf = save_a4_pdf(card, out_dir / f"{stem}_A4.pdf", margin_mm) if make_pdf else None
    return png, pdf
