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
MAX_FILL = 0.05              # дорисовывается не больше этой доли стороны карты


def warp_perspective(img: Image.Image, corners: Sequence[Sequence[float]], exact: bool = False,
                     fill: bool = False) -> Image.Image:
    """Вырезает четырехугольник (tl, tr, br, bl) и выпрямляет его в прямоугольник.

    exact — точные пропорции ID-карты (85.6 × 54 мм), если рамка на них похожа: скан не растянут.
    fill — угол стоит за краем фото: недостающий край дорисовать фоном карты (без fill — белым).
    """
    pts = np.array(corners, dtype="float32")
    width, height = _target_size(pts, exact)
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], "float32")
    m = cv2.getPerspectiveTransform(pts, dst)
    src = np.array(img.convert("RGB"))
    out = cv2.warpPerspective(src, m, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    missing = _missing(src.shape[:2], m, (width, height))
    if missing.any():
        out = _fill_edge(out, missing) if fill else np.where(missing[..., None] > 0, 255, out).astype(np.uint8)
    result = Image.fromarray(out)
    if result.height > result.width:  # карта горизонтальная
        result = result.rotate(90, expand=True)
    return result


def cut_card(img: Image.Image, corners: Sequence[Sequence[float]]) -> Image.Image:
    """Карта с фото по рамке, с учетом настроек AUTO."""
    if not AUTO["fill"]:                         # без дорисовки рамка не выходит за край фото
        corners = [(min(max(x, 0), img.width - 1), min(max(y, 0), img.height - 1)) for x, y in corners]
    card = warp_perspective(img, corners, exact=AUTO["exact"], fill=AUTO["fill"])
    return clean_edges(card) if AUTO["clean"] else card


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
    """Где на скане нет фотографии (рамка вышла за ее край): маска 0/1."""
    h, w = shape
    inside = cv2.warpPerspective(np.full((h, w), 255, np.uint8), m, size, flags=cv2.INTER_NEAREST)
    return (inside < 128).astype(np.uint8)


def _fill_edge(card: np.ndarray, missing: np.ndarray) -> np.ndarray:
    """Продолжить фон карты на недостающий край: цвет соседних мест, без рисунка, с зерном как у фото.
    Букв, цифр и лица здесь не появляется — только гладкий фон."""
    near = cv2.dilate(missing, np.ones((5, 5), np.uint8))   # самый край фото бывает темным — тоже закрыть
    color = _background_near(card, near)
    ring = (cv2.dilate(near, np.ones((25, 25), np.uint8)) > 0) & (near == 0)
    noise = card.astype(np.float32) - cv2.GaussianBlur(card, (0, 0), 2)
    grain = min(4.0, float(np.median(np.abs(noise[ring])))) if ring.any() else 0.0
    color = color + np.random.default_rng(0).normal(0, grain, color.shape)
    a = np.maximum(cv2.GaussianBlur(near.astype(np.float32), (0, 0), 1.5), missing)[..., None]
    return np.clip(card * (1 - a) + color * a, 0, 255).astype(np.uint8)


def _background_near(card: np.ndarray, hole: np.ndarray) -> np.ndarray:
    """Плавный цвет фона карты в дырке: среднее по видимым местам вокруг, темное (текст) не учитывается."""
    f = max(1, max(card.shape[:2]) // 400)
    small = cv2.resize(card, None, fx=1 / f, fy=1 / f, interpolation=cv2.INTER_AREA).astype(np.float32)
    ok = cv2.resize(hole, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST) == 0
    gray = small.mean(axis=2)
    local = cv2.dilate(np.where(ok, gray, 0).astype(np.float32), np.ones((61, 61), np.uint8))
    local = cv2.GaussianBlur(local, (0, 0), 15)
    weight = (ok & (gray > local * 0.82)).astype(np.float32)
    out, done = np.zeros_like(small), np.zeros(gray.shape, bool)
    for sigma in (4, 9, 20, 60):                # ближние места важнее; где рядом пусто — берем шире
        w = cv2.GaussianBlur(weight, (0, 0), sigma)
        c = cv2.GaussianBlur(small * weight[..., None], (0, 0), sigma) / np.maximum(w, 1e-6)[..., None]
        take = ~done & (w > 0.02)
        out[take], done = c[take], done | take
    out[~done] = np.median(small[ok], axis=0) if ok.any() else 235
    out = cv2.GaussianBlur(out, (0, 0), 2)
    return cv2.resize(out, (card.shape[1], card.shape[0]), interpolation=cv2.INTER_LINEAR)


def text_is_cut(img: Image.Image, corners: Sequence[Sequence[float]]) -> bool:
    """Рамка вышла за край фото, и прямо у этого края есть текст или рисунок: дорисовать его нельзя,
    нужно новое фото."""
    pts = np.array(corners, dtype="float32")
    size = _target_size(pts)
    m = cv2.getPerspectiveTransform(pts, np.array([[0, 0], [size[0] - 1, 0], [size[0] - 1, size[1] - 1],
                                                   [0, size[1] - 1]], "float32"))
    src = np.array(img.convert("RGB"))
    missing = _missing(src.shape[:2], m, size)
    if not missing.any():
        return False
    card = cv2.warpPerspective(src, m, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    gray = cv2.GaussianBlur(cv2.cvtColor(card, cv2.COLOR_RGB2GRAY), (3, 3), 0).astype(np.float32)
    near = cv2.dilate(missing, np.ones((5, 5), np.uint8))
    band = max(9, round(max(size) * 0.012)) | 1
    ring = (cv2.dilate(near, np.ones((band, band), np.uint8)) > 0) & (near == 0)
    light = _background_near(card, near).mean(axis=2)
    dark = (ring & (gray < light - 30)).astype(np.uint8)
    # буква или фото — это пятно, а не отдельные точки шума
    _n, _lab, stats, _c = cv2.connectedComponentsWithStats(dark, connectivity=8)
    return bool((stats[1:, cv2.CC_STAT_AREA] >= band * 1.5).any())


def clean_edges(card: Image.Image) -> Image.Image:
    """Рамка чуть шире карты: вдоль края скана осталась тонкая полоска стола. Найти ее и закрыть фоном карты.
    Полосы шире 2,5% стороны не трогаем — это уже не «чуть-чуть», а рисунок карты или неверная рамка."""
    arr = np.array(card.convert("RGB"))
    h, w = arr.shape[:2]
    lab = cv2.cvtColor(cv2.GaussianBlur(arr, (0, 0), 1), cv2.COLOR_RGB2LAB).astype(np.float32)
    lab[..., 0] *= 0.8                          # свет на карте неровный — цвет важнее яркости
    hole = np.zeros((h, w), np.uint8)
    for side in range(4):                       # каждую сторону — как «верх»
        view, mask = np.rot90(lab, side), np.rot90(hole, side)
        depth = max(6, round(min(h, w) * 0.025))
        inner = cv2.blur(np.median(view[depth + 2:depth * 3], axis=0)[None], (31, 1))[0]
        far = np.linalg.norm(view[:depth] - inner[None], axis=2) > 20
        run = np.where(far.all(axis=0), -1, np.argmin(far, axis=0)).astype(np.float32)   # сколько подряд от края
        known = run >= 0                        # -1: чужой цвет до самой глубины — линия рисунка карты, берем соседей
        if known.sum() < len(run) * 0.5 or (run[known] > 0).mean() < 0.12:
            continue
        run = np.interp(np.arange(len(run)), np.flatnonzero(known), run[known]).astype(np.float32)
        k = max(9, len(run) // 60) | 1
        smooth = cv2.erode(cv2.dilate(run[None], np.ones((1, k))), np.ones((1, k)))[0]   # щели в полоске
        smooth = np.minimum(smooth, cv2.blur(smooth[None], (k, 1))[0] + 2)
        cut = np.where(smooth > 0.5, np.ceil(smooth) + 2, 0)
        mask[:depth + 3][np.arange(depth + 3)[:, None] < cut[None]] = 1
    return Image.fromarray(_fill_edge(arr, hole)) if hole.any() else card


def snap_corner(img: np.ndarray, corners: Sequence[Sequence[float]], index: int, radius: float):
    """Магнит: край карты рядом с двумя сторонами этого угла → точное место угла (или None, если края не видно).

    img — серое изображение; radius — насколько далеко искать, в его пикселях.
    """
    pts = np.array(corners, np.float64)
    here, before, after = pts[index], pts[index - 1], pts[(index + 1) % 4]
    center = pts.mean(axis=0)
    a = _edge_line(img, before, here, center, radius)
    b = _edge_line(img, here, after, center, radius)
    if a is None and b is None:
        return None
    p = intersect(*(a or (before, here)), *(b or (here, after)))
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


def _edge_line(img, p, q, center, radius):
    """Прямой резкий край вдоль стороны pq в пределах radius от нее → две точки на нем."""
    h, w = img.shape[:2]
    d = q - p
    length = np.linalg.norm(d)
    if length < 40:
        return None
    n = np.array([-d[1], d[0]]) / length
    if np.dot(center - p, n) < 0:               # n смотрит внутрь карты
        n = -n
    ts = np.linspace(0.06, 0.94, 90)
    offs = np.arange(-radius - 2, radius + 2.5, 0.5)
    grid = p + ts[:, None, None] * d + offs[None, :, None] * n
    xs, ys = grid[..., 0].astype(np.float32), grid[..., 1].astype(np.float32)
    good = ((xs > 1) & (xs < w - 2) & (ys > 1) & (ys < h - 2)).all(axis=1)
    if good.sum() < 30:
        return None
    prof = cv2.remap(img, xs[good], ys[good], cv2.INTER_LINEAR).astype(np.float32)
    signed = prof[:, 4:] - prof[:, :-4]         # перепад на 2 пикселях
    grad = np.abs(signed)
    o = offs[2:-2]
    score = grad * np.exp(-(o / (radius * 0.9)) ** 2)
    best, t = score.argmax(axis=1), ts[good]
    strength = grad[np.arange(len(best)), best]
    keep = strength > max(10.0, np.median(strength) * 0.5)
    if keep.sum() < 25:
        return None
    x, y, sign = t[keep], o[best[keep]], np.sign(signed[np.arange(len(best)), best])[keep]
    rng, top, line = np.random.default_rng(0), 0, None
    for _ in range(120):                        # прямая, с которой согласно больше всего точек
        i, j = rng.choice(len(x), 2, replace=False)
        if abs(x[i] - x[j]) < 0.15:
            continue
        k = (y[j] - y[i]) / (x[j] - x[i])
        b = y[i] - k * x[i]
        # край карты: везде светлее с одной и той же стороны; у рисунка и текста — вперемешку
        ok = (np.abs(y - (k * x + b)) <= 1.2) & (sign == sign[i])
        if ok.sum() > top:
            top, line = ok.sum(), ok
    if line is None or top < 0.55 * good.sum():
        return None
    k, b = np.polyfit(x[line], y[line], 1)
    return p + b * n, p + d + (k + b) * n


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
    flat = cv2.fastNlMeansDenoisingColored(flat, None, 3, 3, 5, 15)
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


def a4_page(card: Image.Image, margin_mm: float = 10) -> Image.Image:
    """Лист А4 (книжный): белое поле, карта на всю ширину между полями, по центру, белое поле."""
    page_w = round(A4_MM[0] / 25.4 * DPI)
    page_h = round(A4_MM[1] / 25.4 * DPI)
    page = Image.new("RGB", (page_w, page_h), "white")
    if card.height > card.width:
        card = card.rotate(90, expand=True)
    margin = round(margin_mm / 25.4 * DPI)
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
    card.save(png)
    pdf = save_a4_pdf(card, out_dir / f"{stem}_A4.pdf", margin_mm) if make_pdf else None
    return png, pdf
