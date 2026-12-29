"""Поиск ID-карты на фото: четыре длинные прямые границы «стол — карта».

Настроен на образцах из работы. Каждая сторона ищется как прямая, вдоль которой цвет снаружи и внутри
разный. У карты есть и свои внутренние полосы (темный верх и левый край), поэтому для стороны берется
несколько прямых, а выбираются все четыре вместе: снаружи не должно быть еще одной сильной границы,
пропорции — как у карты, а в скругленных углах виден стол.
"""

from typing import List, Optional, Tuple

import cv2
import numpy as np

SIZE = 640                 # на такой уменьшенной копии ищем, потом уточняем на крупной
SAMPLES = 56               # точек вдоль стороны
ALONG = np.linspace(.07, .93, SAMPLES)      # без концов: углы карты скруглены
BORDER = .34               # «сила» края самого снимка: карта могла поместиться впритык
BEYOND = .55               # насколько мешает граница снаружи
CORNER = .35               # вес скругленных углов
RATIO = 85.6 / 54.0
_TIP = ((.06, .06), (.17, .05), (.05, .17))
_IN = ((.62, .62), (.95, .45), (.45, .95))


def features(rgb: np.ndarray) -> np.ndarray:
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    return cv2.GaussianBlur(lab, (0, 0), 1.0)


def _cross(a, b, c, d):
    from ..scan import intersect
    return intersect(a, b, c, d)


def _long(q) -> float:
    return max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[1]), 1.0)


def _shape(q) -> float:
    """Насколько четырехугольник похож на карту (0…1)."""
    top, right, bottom, left = (np.linalg.norm(q[(k + 1) % 4] - q[k]) for k in range(4))
    w, h = (top + bottom) / 2, (right + left) / 2
    ratio = max(w, h) / max(1, min(w, h))
    even = min(top, bottom) / max(top, bottom, 1) * min(left, right) / max(left, right, 1)
    return float(np.exp(-((ratio - RATIO) / .22) ** 2) * even)


def _steps(img, p, q, center, reach, step, window, exact=False):
    """Перепад цвета поперек стороны pq: (точки вдоль, сдвиги, 3), сдвиги (внутрь > 0), нормаль внутрь."""
    d = q - p
    n = np.array([-d[1], d[0]]) / max(np.linalg.norm(d), 1e-6)
    if np.dot(center - p, n) < 0:
        n = -n
    offs = np.arange(-reach - window * step, reach + (window + .5) * step, step)
    grid = p + ALONG[:, None, None] * d + offs[None, :, None] * n
    h, w = img.shape[:2]
    x, y = grid[..., 0], grid[..., 1]
    v = cv2.remap(img, x.astype(np.float32), y.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    total = np.concatenate([np.zeros((SAMPLES, 1, 3), np.float32), np.cumsum(v, axis=1)], axis=1)
    i = np.arange(window, len(offs) - window)
    dv = (total[:, i + window] - 2 * total[:, i] + total[:, i - window]) / window
    size = np.linalg.norm(dv, axis=2)
    # грубый поиск: очень резкое место не важнее прочих; точная подгонка: нужна вершина, а не «полка»
    dv *= (1.35 / (size + 12) if exact else np.minimum(size, 30) / np.maximum(size, 1e-3) / 30)[..., None]
    dv[~((x >= 0) & (x <= w - 1) & (y >= 0) & (y <= h - 1))[:, i]] = 0
    return dv, offs[i], n


def _lines(dv, offs, tilt, alike):
    """Все прямые через сдвиги a (в начале) и b (в конце): (a, b, сила)."""
    a, b = np.meshgrid(np.arange(len(offs)), np.arange(len(offs)), indexing="ij")
    ok = np.abs(offs[a] - offs[b]) <= tilt
    a, b = a[ok], b[ok]
    t = (ALONG - ALONG[0]) / (ALONG[-1] - ALONG[0])
    g = dv[np.arange(SAMPLES)[None], np.rint(a[:, None] + (b - a)[:, None] * t[None]).astype(int)]
    power = (1 - alike) * np.linalg.norm(g, axis=2).mean(1) + alike * np.linalg.norm(g.mean(1), axis=1)
    return offs[a], offs[b], power


def _ends(p, q, n, oa, ob):
    k = (ob - oa) / (ALONG[-1] - ALONG[0])
    return p + (oa - k * ALONG[0]) * n, q + (oa + k * (1 - ALONG[0])) * n


def best_line(img, p, q, center, reach, step, tilt, near=0.0, exact=True) -> Tuple[np.ndarray, np.ndarray, float]:
    """Самая сильная граница не дальше reach от стороны pq. near — насколько предпочитать ближнюю."""
    dv, offs, n = _steps(img, p, q, center, reach, step, max(2, int(round(3 / step))), exact)
    a, b, power = _lines(dv, offs, tilt, .5)
    j = int((power - near * (np.abs(a) + np.abs(b)) / 2 / reach).argmax())
    return (*_ends(p, q, n, a[j], b[j]), float(power[j]))


def _side_options(img, p, q, center, width, keep=4) -> list:
    """Возможные прямые для стороны: (начало, конец, сила, сдвиг внутрь, это край снимка?)."""
    step = max(1.0, .006 * width)
    dv, offs, n = _steps(img, p, q, center, .10 * width, step, max(3, int(round(.012 * width / step))))
    a, b, power = _lines(dv, offs, .045 * width, .6)
    middle, found = (a + b) / 2, []
    for j in np.argsort(-power):
        if power[j] < .10 or len(found) >= keep:
            break
        if all(abs(middle[j] - f[3]) > .016 * width for f in found):
            found.append((*_ends(p, q, n, a[j], b[j]), float(power[j]), float(middle[j]), False))
    h, w = img.shape[:2]
    c, d = (p + q) / 2, q - p
    if abs(d[0]) > abs(d[1]):
        y = 0.0 if c[1] < center[1] else h - 1.0
        e0, e1 = np.array([p[0], y]), np.array([q[0], y])
    else:
        x = 0.0 if c[0] < center[0] else w - 1.0
        e0, e1 = np.array([x, p[1]]), np.array([x, q[1]])
    shift = float(np.dot((e0 + e1) / 2 - c, n))
    if abs(shift) < .10 * width:
        found.append((e0, e1, BORDER, shift, True))
    return found


def _corner_power(img, quads, only=None):
    """В самом уголке рамки виден стол, а чуть глубже — карта: (0…1, сколько углов видно)."""
    h, w = img.shape[:2]
    n = len(quads)
    after, before = np.roll(quads, -1, axis=1) - quads, np.roll(quads, 1, axis=1) - quads
    la, lb = np.linalg.norm(after, axis=2), np.linalg.norm(before, axis=2)
    r = .037 * np.maximum(la.max(1), lb.max(1))[:, None]
    a = after / np.maximum(la, 1)[..., None] * r[..., None]
    b = before / np.maximum(lb, 1)[..., None] * r[..., None]

    def color(points):
        at = np.stack([quads + u * a + v * b for u, v in points], axis=2)
        x, y = at[..., 0], at[..., 1]
        ok = (x >= 0) & (x <= w - 1) & (y >= 0) & (y <= h - 1)
        v = cv2.remap(img, x.reshape(n, -1).astype(np.float32), y.reshape(n, -1).astype(np.float32),
                      cv2.INTER_LINEAR).reshape(n, 4, len(points), 3)
        k = ok.sum(2)
        return (v * ok[..., None]).sum(2) / np.maximum(k, 1)[..., None], k >= 2
    tip, ok1 = color(_TIP)
    card, ok2 = color(_IN)
    ok = ok1 & ok2
    differ = np.minimum(np.linalg.norm(tip - card, axis=2) / 25, 1) * ok
    if only is not None:                         # отдельные углы одной рамки
        return [float(differ[0, i]) for i in only]
    seen = ok.sum(1)
    return differ.sum(1) / np.maximum(seen, 1), seen


def _choose_sides(img, quad) -> Optional[Tuple[float, np.ndarray]]:
    width, center = _long(quad), quad.mean(axis=0)
    options = [_side_options(img, quad[k], quad[(k + 1) % 4], center, width) for k in range(4)]
    if not all(options):
        return None
    value = [[max(0.0, s[2] - BEYOND * max((o[2] for o in side if not o[4] and o[3] < s[3] - .016 * width), default=0.0))
              for s in side] for side in options]
    quads, values, real = [], [], []
    for pick in np.array(np.meshgrid(*[np.arange(len(s)) for s in options], indexing="ij")).reshape(4, -1).T:
        sides = [options[k][pick[k]] for k in range(4)]
        q = [_cross(*sides[k - 1][:2], *sides[k][:2]) for k in range(4)]
        if any(x is None for x in q):
            continue
        quads.append(np.array(q))
        values.append([value[k][pick[k]] for k in range(4)])
        real.append(sum(not s[4] for s in sides))
    if not quads:
        return None
    quads, values, real = np.array(quads), np.array(values), np.array(real)
    corners, seen = _corner_power(img, quads)
    score = (.65 * values.mean(1) + .35 * values.min(1) + CORNER * np.where(seen > 0, corners, .35))
    score = score * np.array([_shape(q) for q in quads])
    score[(real < 2) & ~((seen > 1) & (corners > .4))] = 0      # одни края снимка — это еще не карта
    k = int(score.argmax())
    return float(score[k]), quads[k]


def _candidates(small) -> List[np.ndarray]:
    """Грубые рамки: контуры по краям, яркости, цвету и отличию от фона по периметру; карта во весь кадр."""
    from .ocr_engine import _quad_beyond_border, _quad_from_contour, order_corners
    h, w = small.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (5, 5), 0)
    lab = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2LAB), (7, 7), 0)
    sat = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2HSV)[..., 1], (7, 7), 0)
    rim = np.concatenate([lab[:6].reshape(-1, 3), lab[-6:].reshape(-1, 3), lab[:, :6].reshape(-1, 3),
                          lab[:, -6:].reshape(-1, 3)]).astype(np.float32)
    away = np.linalg.norm(lab.astype(np.float32) - np.median(rim, axis=0), axis=2)
    masks = [cv2.dilate(cv2.Canny(gray, lo, hi), np.ones((3, 3), np.uint8)) for lo, hi in ((50, 150), (20, 80))]
    kernel = np.ones((9, 9), np.uint8)
    for channel in (gray, sat, lab[..., 1], lab[..., 2], np.clip(away * 2, 0, 255).astype(np.uint8)):
        _, m = cv2.threshold(channel, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        for mm in (m, 255 - m):
            mm = cv2.morphologyEx(mm, cv2.MORPH_CLOSE, kernel, iterations=2)
            masks.append(cv2.morphologyEx(mm, cv2.MORPH_OPEN, kernel))
    found = []
    for m in masks:
        contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        for c in sorted(contours, key=cv2.contourArea, reverse=True)[:3]:
            if cv2.contourArea(c) < .06 * h * w:
                continue
            for q in (_quad_from_contour(c), _quad_beyond_border(c, small.shape), cv2.boxPoints(cv2.minAreaRect(c))):
                if q is not None:
                    found.append(order_corners(np.float32(q)))
    for s in (1.0, .93, .85):
        for a, b in ((w * s, w * s / RATIO), (h * s * RATIO, h * s), (h * s / RATIO, h * s), (w * s, w * s * RATIO)):
            if a <= w * 1.03 and b <= h * 1.03 and a * b > .3 * w * h:
                found.append(np.float32([[-a, -b], [a, -b], [a, b], [-a, b]]) / 2 + [w / 2, h / 2])
    out = []
    for q in found:
        if _shape(q) >= .35 and all(np.abs(q - x).max() > .03 * _long(q) for x in out):
            out.append(np.float32(q))
    return out


def _tighten(img, quad) -> Optional[Tuple[float, np.ndarray]]:
    """Грубую рамку подвинуть к ближним сильным границам."""
    width, center = _long(quad), quad.mean(axis=0)
    lines = [best_line(img, quad[k], quad[(k + 1) % 4], center, .09 * width, max(.5, .014 * width), .09 * width, .05, exact=False)
             for k in range(4)]
    q = [_cross(*lines[k - 1][:2], *lines[k][:2]) for k in range(4)]
    if any(x is None for x in q):
        return None
    q = np.array(q)
    flat = q.astype(np.float32).reshape(-1, 1, 2)
    part = cv2.contourArea(flat) / img.shape[0] / img.shape[1]
    if part < .05 or not cv2.isContourConvex(flat) or _shape(q) < .3:
        return None
    power = np.array([l[2] for l in lines])
    return float((.6 * power.mean() + .4 * power.min()) * _shape(q) * min(1, .6 + part)), q


def align(img, quad, reach=.014) -> np.ndarray:
    """Точная подгонка сторон: не дальше reach ширины карты. Сторона на краю снимка остается на месте."""
    width, center = _long(quad), quad.mean(axis=0)
    h, w = img.shape[:2]
    lines = []
    for k in range(4):
        p, q = quad[k], quad[(k + 1) % 4]
        m = (p + q) / 2
        a, b, power = best_line(img, p, q, center, reach * width, max(.5, reach * width / 14), reach * width, .15)
        stay = power < .12 or min(m[0], m[1], w - 1 - m[0], h - 1 - m[1]) < 1.5
        lines.append((p, q) if stay else (a, b))
    q = [_cross(*lines[k - 1], *lines[k]) for k in range(4)]
    return quad if any(x is None for x in q) else np.array(q)


def _beyond_photo(img, quad) -> np.ndarray:
    """Одна сторона карты пришлась на край снимка. Проверить по пропорциям карты: может быть, она за краем
    (карта не поместилась в кадр) или пересекает его наискось."""
    h, w = img.shape[:2]
    m = (quad + np.roll(quad, -1, axis=0)) / 2
    gaps = np.stack([m[:, 0], m[:, 1], w - 1 - m[:, 0], h - 1 - m[:, 1]])
    on_edge = gaps.min(axis=0) < 2.5
    if on_edge.sum() != 1:
        return quad
    k = int(on_edge.argmax())
    edge = int(gaps[:, k].argmin())
    a, b, c, d = (quad[(k + i) % 4] for i in range(4))          # ab — сторона на краю, cd — напротив
    side, deep = np.linalg.norm(c - d), (np.linalg.norm(b - c) + np.linalg.norm(a - d)) / 2
    length = min(side * RATIO, side / RATIO, key=lambda v: abs(v - deep))
    new = np.array([d + (a - d) / max(np.linalg.norm(a - d), 1) * length, c + (b - c) / max(np.linalg.norm(b - c), 1) * length])
    beyond = [-new[:, 0], -new[:, 1], new[:, 0] - w + 1, new[:, 1] - h + 1][edge] / _long(quad)
    if not .015 < beyond.max() < .07 or beyond.min() < -.045:
        return quad
    if min(_corner_power(img, quad[None], (k, (k + 1) % 4))) > .5:
        return quad                                             # оба скругленных угла видны — карта в кадре
    if beyond.min() < -.004:                                    # наискось: виден ли на снимке кусок этой границы?
        dv, _offs, _n = _steps(img, *new, quad.mean(axis=0), 8, 2, 4, exact=True)
        shown = (np.linalg.norm(dv, axis=2).max(axis=1) > .35).sum()
        if shown < SAMPLES * .12:                               # нет — значит, этот конец стороны тоже у самого края
            new = np.where(beyond[:, None] < 0, np.array([a, b]), new)
    out = quad.copy()
    out[k], out[(k + 1) % 4] = new
    return out


def support(rgb: np.ndarray, quad) -> float:
    """Насколько четкая граница проходит точно по рамке — по самой слабой из сторон (0…1).
    Сторона, которой на снимке почти не видно, не в счет."""
    k = min(1.0, 1000 / max(rgb.shape[:2]))
    img = features(cv2.resize(rgb, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else rgb)
    quad = np.asarray(quad, float) * k
    h, w = img.shape[:2]
    center, powers = quad.mean(axis=0), []
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        at = p + ALONG[:, None] * (q - p)
        seen = ((at > 3) & (at < [w - 4, h - 4])).all(axis=1)
        if seen.mean() < .15:
            continue
        dv, offs, _n = _steps(img, p, q, center, 2, 1, 3)
        g = dv[seen][:, np.abs(offs) <= 2]
        powers.append(float(np.linalg.norm(g.mean(axis=0), axis=1).max()))
    return min(powers) if len(powers) >= 3 else 0.0


def find(rgb: np.ndarray) -> Tuple[Optional[np.ndarray], float]:
    """(углы tl, tr, br, bl или None, уверенность 0…1)."""
    k = SIZE / max(rgb.shape[:2])
    small = cv2.resize(rgb, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
    img = features(small)
    rough = sorted((t for t in (_tighten(img, q) for q in _candidates(small)) if t), key=lambda t: -t[0])
    starts = []
    for _score, q in rough:
        if all(np.abs(q - x).max() > .04 * _long(q) for x in starts):
            starts.append(q)
        if len(starts) == 4:
            break
    best, quad = 0.0, None
    for q in starts:
        chosen = _choose_sides(img, q)
        if chosen is None:
            continue
        part = cv2.contourArea(chosen[1].astype(np.float32).reshape(-1, 1, 2)) / img.shape[0] / img.shape[1]
        score = chosen[0] * min(1, .6 + part)
        if score > best:
            best, quad = score, chosen[1]
    if quad is None:
        return None, 0.0
    k2 = min(1.0, 1400 / max(rgb.shape[:2]))
    big = cv2.resize(rgb, None, fx=k2, fy=k2, interpolation=cv2.INTER_AREA) if k2 < 1 else rgb
    img = features(big)
    quad = align(img, align(img, quad * k2 / k, .024), .010)    # сначала пошире, потом точно
    quad = _beyond_photo(img, quad) / k2
    from .ocr_engine import order_corners
    return order_corners(quad.astype(np.float32)), best
