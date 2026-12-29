"""Редактор скана: 4 угла (perspective crop), стиль, предпросмотр листа А4."""

import math

import numpy as np
from PIL import Image
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QGraphicsEllipseItem, QGraphicsItem,
                               QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsPolygonItem, QGraphicsScene,
                               QGraphicsView, QLabel, QLineEdit, QMessageBox, QSlider, QToolButton, QWidget)

from .. import scan, services
from ..db import BUILTIN_A4, BUILTIN_BACK, BUILTIN_FRONT
from ..ocr.card_finder import features
from ..ocr.ocr_engine import find_card_corners, load_image
from . import options, theme
from .widgets import SCAN_POOL, button, capitals, frame, hbox, label, pil_to_pixmap, run_task, vbox, wrap_label

WORK_SIZE = 1600
PREVIEW = 640           # ширина карты в предпросмотре


STICK = 26        # на сколько пикселей экрана надо потянуть за край фото, чтобы начать дорисовку


class Handle(QGraphicsEllipseItem):
    """Точка угла (0–3) или стороны (4–7): размер на экране постоянный при любом увеличении."""

    def __init__(self, view, index):
        radius = 9 if index < 4 else 7
        super().__init__(-radius, -radius, 2 * radius, 2 * radius)
        self.view, self.index = view, index
        self.setBrush(QBrush(QColor(theme.ACCENT if index < 4 else "#FFFFFF")))
        self.setPen(QPen(QColor("#121212"), 3))
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
                      | QGraphicsItem.ItemIgnoresTransformations)
        self.setCursor(Qt.SizeAllCursor)
        self.setZValue(10 if index < 4 else 9)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and not self.view.placing:
            return self.view.dragged(self.index, value)
        return super().itemChange(change, value)

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self.view.grabbed(self.index)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.view.released(self.index, bool(e.modifiers() & Qt.ControlModifier))


class Loupe(QWidget):
    """Лупа рядом с точкой: увеличенное место под ней, рамка и перекрестие."""

    SIZE, POWER = 200, 3.0

    def __init__(self, view):
        super().__init__(view.viewport())
        self.view = view
        self.at = QPointF()
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def show_at(self, scene_pos):
        self.at = scene_pos
        p, port = self.view.mapFromScene(scene_pos), self.view.viewport().rect()
        x = p.x() + 34 if p.x() + 34 + self.SIZE < port.width() else p.x() - 34 - self.SIZE
        y = p.y() - 34 - self.SIZE if p.y() - 34 - self.SIZE > 0 else p.y() + 34
        self.move(max(0, min(x, port.width() - self.SIZE)), max(0, min(y, port.height() - self.SIZE)))
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        circle = QPainterPath()
        circle.addEllipse(QRectF(2, 2, self.SIZE - 4, self.SIZE - 4))
        p.setClipPath(circle)
        p.fillRect(self.rect(), QColor("#0E0E0E"))
        k = max(self.view.transform().m11() * self.POWER, 1.5)
        p.save()
        p.translate(self.SIZE / 2, self.SIZE / 2)
        p.scale(k, k)
        p.translate(-self.at)
        r = self.SIZE / 2 / k + 1                # только видимый кусок, а не все фото
        part = QRectF(self.at.x() - r, self.at.y() - r, 2 * r, 2 * r).intersected(self.view.photo)
        p.drawPixmap(part, self.view.pix_item.pixmap(), part)
        if not self.view.fill_path.isEmpty():
            p.fillPath(self.view.fill_path, QColor(61, 220, 132, 150))
        pen = QPen(QColor(theme.ACCENT), 2)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.drawPolygon(self.view.poly.polygon())
        p.restore()
        p.setClipping(False)
        c = self.SIZE / 2
        p.setPen(QPen(QColor(255, 255, 255, 170), 1))
        for a, b in ((c - 16, c - 5), (c + 5, c + 16)):
            p.drawLine(QPointF(a, c), QPointF(b, c))
            p.drawLine(QPointF(c, a), QPointF(c, b))
        p.setPen(QPen(QColor(theme.ACCENT), 3))
        p.drawEllipse(QRectF(2, 2, self.SIZE - 4, self.SIZE - 4))


class CropView(QGraphicsView):
    """Фото с 4 точками углов и 4 точками сторон. Колесико — увеличить/уменьшить под курсором,
    перетаскивание фона — сдвиг, двойной щелчок — вписать целиком, стрелки — сдвинуть выбранную точку.

    За край фото точка сама не уходит. Если потянуть дальше — недостающий край (зеленый) дорисует программа."""

    MAX_ZOOM = 12.0

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.zoom = 1.0
        self.pix_item = None
        self.poly = self.fill_item = None
        self.fill_path = QPainterPath()
        self.handles = []
        self.points = []            # углы рамки (tl, tr, br, bl)
        self.photo = QRectF()
        self.edges = None
        self.placing = False        # точки расставляет программа, а не мышь
        self.active = None
        self.start = None
        self.held = False           # точку тянут мышью
        self.setViewportUpdateMode(QGraphicsView.MinimalViewportUpdate)
        self.loupe_on, self.magnet, self.sides, self.fill = (options.on(k) for k in (
            "scan_loupe", "scan_magnet", "scan_sides", "scan_fill"))
        self.loupe = Loupe(self)
        self.loupe_timer = QTimer(self)
        self.loupe_timer.setSingleShot(True)
        self.loupe_timer.timeout.connect(self.loupe.hide)
        self.changed = lambda: None

    def set_image(self, pil_img, corners):
        scene = self.scene()
        scene.clear()
        self.loupe.hide()
        self.active = None
        self.pix_item = QGraphicsPixmapItem(pil_to_pixmap(pil_img))
        self.pix_item.setCacheMode(QGraphicsItem.DeviceCoordinateCache)     # не масштабировать фото при каждом движении
        scene.addItem(self.pix_item)
        self.photo = QRectF(0, 0, pil_img.width, pil_img.height)
        self.edges = features(np.array(pil_img.convert("RGB")))
        room = max(pil_img.size) * 0.05 if self.fill else 0      # место за краем фото
        scene.setSceneRect(self.photo.adjusted(-room, -room, room, room))
        self.fill_item = QGraphicsPathItem()
        self.fill_item.setPen(QPen(Qt.NoPen))
        self.fill_item.setBrush(QBrush(QColor(61, 220, 132, 170)))
        scene.addItem(self.fill_item)
        self.poly = QGraphicsPolygonItem()
        pen = QPen(QColor(theme.ACCENT), 2)
        pen.setCosmetic(True)  # толщина линии не растет при увеличении
        self.poly.setPen(pen)
        self.poly.setBrush(QBrush(QColor(245, 197, 24, 30)))
        scene.addItem(self.poly)
        self.handles = [Handle(self, i) for i in range(8 if self.sides else 4)]
        for h in self.handles:
            scene.addItem(h)
        self.points = [QPointF(x, y) for x, y in corners]
        self.points = [self._limit(i, p, 0) for i, p in enumerate(self.points)]
        self._place()
        self.fit()

    def fit(self):
        self.zoom = 1.0
        self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)

    def wheelEvent(self, e):
        if not self.pix_item:
            return
        step = 1.25 if e.angleDelta().y() > 0 else 1 / 1.25
        new = min(self.MAX_ZOOM, max(1.0, self.zoom * step))
        if new == 1.0:
            self.fit()
        elif new != self.zoom:
            self.scale(new / self.zoom, new / self.zoom)
            self.zoom = new
        e.accept()

    def mouseDoubleClickEvent(self, e):
        if self.itemAt(e.position().toPoint()) in self.handles:
            return super().mouseDoubleClickEvent(e)
        self.fit()

    def corners(self):
        return [(p.x(), p.y()) for p in self.points]

    def outside(self) -> bool:
        """Рамка вышла за край фото — часть карты будет дорисована."""
        return not self.fill_path.isEmpty()

    # ------------------------------------------------------------ точки

    def _limit(self, i, p, stick):
        """За край фото точка не выходит; если потянуть дальше stick — выходит, но не больше 5% стороны карты."""
        t = self.points
        room = (0, 0)
        if self.fill and len(t) == 4:
            side = lambda a, b: math.hypot(t[a].x() - t[b].x(), t[a].y() - t[b].y())
            room = (max(side(0, 1), side(3, 2)) * scan.MAX_FILL, max(side(0, 3), side(1, 2)) * scan.MAX_FILL)

        def axis(v, hi, r):
            over = -v if v < 0 else v - hi if v > hi else 0
            if not over:
                return v
            over = min(over, r) if over * self.transform().m11() > stick else 0
            return -over if v < 0 else hi + over
        return QPointF(axis(p.x(), self.photo.width(), room[0]), axis(p.y(), self.photo.height(), room[1]))

    def _middle(self, i):
        a, b = self.points[i], self.points[(i + 1) % 4]
        return QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)

    def _place(self):
        """Расставить точки и рамку по self.points."""
        self.placing = True
        for h in self.handles:
            h.setPos(self.points[h.index] if h.index < 4 else self._middle(h.index - 4))
        self.placing = False
        frame_ = QPolygonF(self.points)
        self.poly.setPolygon(frame_)
        path, inside = QPainterPath(), QPainterPath()
        path.addPolygon(frame_)
        path.closeSubpath()
        inside.addRect(self.photo)
        self.fill_path = path.subtracted(inside) if self.fill else QPainterPath()
        self.fill_item.setPath(self.fill_path)
        if self.loupe.isVisible() and self.active is not None:
            self.loupe.show_at(self.handles[self.active].pos())
        self.changed()

    def _move_side(self, i, start, delta):
        """Сторона i (между углами i и i+1) сдвигается сама вдоль соседних сторон — те не поворачиваются."""
        a, b, before, after = (start[k % 4] for k in (i, i + 1, i + 3, i + 2))
        xy = lambda q: (q.x(), q.y())
        a2, b2 = a + delta, b + delta
        p = scan.intersect(xy(a2), xy(b2), xy(before), xy(a))
        q = scan.intersect(xy(a2), xy(b2), xy(after), xy(b))
        return (QPointF(*p) if p is not None else a2), (QPointF(*q) if q is not None else b2)

    def grabbed(self, index):
        self.active = index
        self.start = (list(self.points), QPointF(self.handles[index].pos()))
        self.held = True
        self.setFocus()
        if self.loupe_on:
            self.loupe_timer.stop()
            self.loupe.show_at(self.handles[index].pos())

    def dragged(self, index, pos):
        """Мышь тянет точку в pos → где ей стоять."""
        if index < 4:
            self.points[index] = self._limit(index, pos, STICK)
        elif self.start:
            i, (start, origin) = index - 4, self.start
            a, b = start[i], start[(i + 1) % 4]
            d, length = b - a, math.hypot(b.x() - a.x(), b.y() - a.y()) or 1
            n = QPointF(-d.y() / length, d.x() / length)      # только поперек стороны
            move = pos - origin
            k = move.x() * n.x() + move.y() * n.y()
            p, q = self._move_side(i, start, QPointF(n.x() * k, n.y() * k))
            self.points[i], self.points[(i + 1) % 4] = self._limit(i, p, STICK), self._limit(i + 1, q, STICK)
        self._place()
        return self.handles[index].pos()

    def released(self, index, free=False):
        self.loupe.hide()
        self.held = False
        if self.magnet and not free:
            self.snap([index] if index < 4 else [index - 4, (index - 3) % 4])
        else:
            self.changed()

    def snap(self, corners, beyond=False):
        """Магнит: точка рядом с краем карты встает точно на него. beyond — и угол за краем фото тоже
        (по видимым сторонам); мышью поставленный на край угол магнит наружу не утягивает."""
        radius = min(max(14 / self.transform().m11(), 5), 30)
        for i in corners:
            p = self.points[i]
            if not beyond and (not self.photo.contains(p) or min(p.x(), p.y(), self.photo.width() - p.x(),
                                                            self.photo.height() - p.y()) < 1):
                continue                          # угол за краем фото — там карты не видно
            found = scan.snap_corner(self.edges, self.corners(), i, radius)
            if found:
                self.points[i] = self._limit(i, QPointF(*found), 0)
        self._place()

    def keyPressEvent(self, e):
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if step is None or self.active is None:
            return super().keyPressEvent(e)
        k = 10 if e.modifiers() & Qt.ShiftModifier else 1
        d = QPointF(step[0] * k, step[1] * k)
        i = self.active
        if i < 4:
            self.points[i] = self._limit(i, self.points[i] + d, 0)
        else:
            i -= 4
            p, q = self._move_side(i, list(self.points), d)
            self.points[i], self.points[(i + 1) % 4] = self._limit(i, p, 0), self._limit(i + 1, q, 0)
        if self.loupe_on:
            self.loupe.show_at(self.handles[self.active].pos())
            self.loupe_timer.start(1200)
        self._place()
        e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.pix_item and self.zoom == 1.0:
            self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)


def render_preview(photo, corners, mode, strength, rounded, margin, with_styles, outside, progress=None):
    """Предпросмотр на уменьшенной копии фото — в фоновом потоке: (картинка, образцы стилей, обрезан ли текст)."""
    raw = scan.cut_card(photo, corners, limit=PREVIEW)
    styles = {}
    if with_styles:
        small = raw.copy()
        small.thumbnail((232, 148))
        styles = {code: scan.apply_filter(small, code, strength) for code, _name, _tip in scan.FILTERS}
    card = scan.apply_filter(raw, mode, strength)
    if rounded:
        card = scan.round_corners(card)
    if margin is not None:
        picture = scan.a4_page(card, margin, dpi=54)        # 446 точек на экранные 220 — четко и на крупном масштабе
    else:
        card.thumbnail((600, 380))
        picture = card
    return picture, styles, outside and scan.text_is_cut(photo, corners)


class ScanEditor(QDialog):
    def __init__(self, state, client_id, doc, parent=None):
        super().__init__(parent)
        self.state, self.client_id, self.doc = state, client_id, doc
        self.is_front = doc.doc_type == BUILTIN_FRONT
        self.setWindowTitle("Редактор скана")
        self.resize(1300, 880)
        self.rotation = 0
        self.closed = False
        self.result_path = None
        self.original = load_image(doc.path)

        client = state.db.client(client_id)
        title = label("Редактор скана", h2=True)
        sub = label(f"{doc.path.name} · {'ID лицо' if self.is_front else 'ID оборот'}", muted=True)

        # ФИО и ARC крупно — сверить с картой и сразу исправить ошибку OCR
        self.client = client
        self.name_edit = capitals(QLineEdit(client.full_name))
        self.name_edit.setPlaceholderText("ФИО латиницей, как на карте")
        self.name_edit.setStyleSheet("font-size:22px;font-weight:700;letter-spacing:1px;padding:6px 10px;")
        self.arc_edit = QLineEdit(client.arc_number)
        self.arc_edit.setPlaceholderText("Номер ARC")
        self.arc_edit.setFixedWidth(230)
        self.arc_edit.setStyleSheet("font-size:20px;font-family:Consolas,monospace;padding:6px 10px;")
        # для оборота вместо ФИО — адрес регистрации
        self.addr_edit = QLineEdit(client.registered_address)
        self.addr_edit.setPlaceholderText("Адрес регистрации (체류지), как на обороте карты")
        self.addr_edit.setStyleSheet("font-size:19px;font-weight:600;padding:6px 10px;")
        if self.is_front:
            check = vbox(label("ПРОВЕРЬТЕ ПО КАРТЕ: ФИО И НОМЕР (OCR, МОЖНО ИСПРАВИТЬ)", caps=True),
                         hbox(self.name_edit, self.arc_edit, spacing=10), spacing=6)
        else:
            check = vbox(label("ПРОВЕРЬТЕ ПО КАРТЕ: АДРЕС (OCR, МОЖНО ИСПРАВИТЬ)", caps=True),
                         self.addr_edit, spacing=6)

        self.view = CropView()
        self.view.changed = self._schedule_preview
        auto_b = button("Найти углы автоматически", on_click=self.auto_corners)
        rot_b = button("Повернуть 90°", on_click=self.rotate)
        reset_b = button("Сбросить", on_click=self.reset_corners)
        hint = wrap_label("Потяните желтые точки к углам карты" + (", белые — двигают всю сторону" if self.view.sides
                                                                   else "") +
                          " · стрелки — на 1 пиксель · колесико — увеличить, двойной щелчок — целиком", muted=True)
        # рамка вышла за край фото: что будет дорисовано и можно ли
        self.fill_note = wrap_label("")
        self.fill_note.hide()
        self.bad_b = button("Отметить «Плохое фото»", small=True, on_click=self.mark_bad)
        self.bad_b.hide()
        left = vbox(hint, self.view, hbox(self.fill_note, self.bad_b, spacing=12),
                    hbox(auto_b, rot_b, reset_b, None), spacing=10)

        # фильтр
        self.filter_group = QButtonGroup(self)
        styles = hbox(spacing=5)
        for i, (mode, text, tip) in enumerate(scan.FILTERS):
            b = QToolButton()                    # образец — сама карта в этом стиле
            b.setText(text)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setProperty("mode", mode)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(72, 45))
            b.setFixedSize(81, 74)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QToolButton{font-size:12px;font-weight:600;border:1.5px solid rgba(255,255,255,0.16);"
                            "border-radius:8px;padding:3px 0 2px 0;background:#141414;}"
                            "QToolButton:hover{border-color:rgba(255,255,255,0.5);}"
                            f"QToolButton:checked{{border-color:{theme.ACCENT};color:{theme.ACCENT};}}")
            self.filter_group.addButton(b, i)
            styles.addWidget(b)
        styles.addStretch(1)
        self._choose_style(scan.FILTER_ENHANCE)
        self.filter_group.buttonClicked.connect(lambda _b: self._schedule_preview())
        self.rounded = QCheckBox("Скруглить углы (фон в углах станет белым)")
        self.rounded.setChecked(True)
        self.rounded.setToolTip("Углы ID-карты закруглены: точки можно ставить на «острые» углы — "
                                "то, что за закруглением (стол, фон), закрашивается белым")
        self.rounded.toggled.connect(self._schedule_preview)
        self.strength = QSlider(Qt.Horizontal)
        self.strength.setRange(0, 100)
        self.strength.setValue(50)
        self.strength.valueChanged.connect(self._schedule_preview)
        self.margin = QSlider(Qt.Horizontal)
        self.margin.setRange(0, 30)
        self.margin.setValue(10)
        self.margin_label = label("Поля слева и справа: 10 мм", dim=True)
        self.margin.valueChanged.connect(lambda v: (self.margin_label.setText(f"Поля слева и справа: {v} мм"),
                                                    self._schedule_preview()))
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedSize(220, 311)
        self.preview.setStyleSheet("background:#FFFFFF;border-radius:3px;")

        right = vbox(label("1 · СТИЛЬ СКАНА", caps=True), styles,
                     label("Сила", dim=True), self.strength, self.rounded, spacing=10)
        if self.is_front:
            right.addSpacing(10)
            right.addWidget(label("2 · ЛИСТ А4 (ТОЛЬКО ЛИЦО)", caps=True))
            right.addLayout(hbox(self.preview, None))
            right.addWidget(self.margin_label)
            right.addWidget(self.margin)
            right.addWidget(wrap_label("Карта растянута на всю ширину листа и стоит по центру.", dim=True))
        else:
            right.addSpacing(10)
            right.addWidget(label("ПРЕДПРОСМОТР", caps=True))
            self.preview.setFixedSize(300, 190)
            self.preview.setStyleSheet("background:#0E0E0E;border-radius:6px;")
            right.addLayout(hbox(self.preview, None))
        right.addStretch(1)
        self.apply_b = button("Применить и сохранить", primary=True, on_click=self.apply)
        right.addLayout(hbox(button("Отмена", on_click=self.reject),
                             self.apply_b))
        right.addWidget(wrap_label("Оригинал не изменяется — создается обработанная копия", dim=True))
        rw = frame("panel")
        rw.setLayout(right)
        right.setContentsMargins(18, 16, 18, 16)
        rw.setFixedWidth(380)

        self.setLayout(vbox(hbox(title, sub, None, spacing=14), check, hbox(left, rw, spacing=16),
                            spacing=12, margins=(20, 16, 20, 16)))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)
        self.rendering = self.again = False      # предпросмотр считается; за это время что-то изменилось
        self.saving = False
        self.timer.timeout.connect(self.update_preview)
        start = options.scan_defaults()
        self._choose_style(start["filter"])
        self.strength.setValue(start["strength"])
        self.margin.setValue(start["margin"])
        self.rounded.setChecked(start["rounded"])
        # скан уже сохраняли — открыть с теми же углами, поворотом, фильтром и полями
        saved = services.scan_settings(client, "ID_front" if self.is_front else "ID_back", doc.path)
        if saved:
            self.rotation = int(saved.get("rotate", 0)) % 360
            self._choose_style(saved.get("filter"))
            self.strength.setValue(int(saved.get("strength", 50)))
            self.margin.setValue(int(round(float(saved.get("margin", 10)))))
            self.rounded.setChecked(bool(saved.get("rounded", True)))
            self._load_work_image(saved.get("corners"), original_coords=True)
        else:
            self._load_work_image()
        self.initial = self._state() if saved and self._has_result() else None

    # ------------------------------------------------------------ изображение

    def _load_work_image(self, corners=None, original_coords=False):
        img = self.original.rotate(self.rotation, expand=True) if self.rotation else self.original
        self.scale = min(1.0, WORK_SIZE / max(img.size))
        self.work = img.resize((round(img.width * self.scale), round(img.height * self.scale)), reducing_gap=2.0) \
            if self.scale < 1 else img
        if corners is not None and original_coords:
            corners = [(x * self.scale, y * self.scale) for x, y in corners]
        found = False
        if corners is None:
            pts = find_card_corners(self.work)
            found = pts is not None
            corners = pts.tolist() if found else self._default_corners()
        k = min(1.0, 1000 / max(self.work.size))
        self.mini = self.work.resize((round(self.work.width * k), round(self.work.height * k)), Image.BILINEAR) \
            if k < 1 else self.work
        self.view.set_image(self.work, corners)
        if found and self.view.magnet:
            self.view.snap(range(4), beyond=True)
        self.update_preview()

    def _default_corners(self):
        w, h = self.work.size
        mx, my = w * 0.08, h * 0.08
        return [(mx, my), (w - mx, my), (w - mx, h - my), (mx, h - my)]

    def auto_corners(self):
        pts = find_card_corners(self.work)
        if pts is None:
            QMessageBox.information(self, "Углы", "Карту не удалось найти автоматически — поставьте углы вручную.")
            return
        self._load_work_image()

    def reset_corners(self):
        self._load_work_image(self._default_corners())

    def rotate(self):
        self.rotation = (self.rotation + 90) % 360
        self._load_work_image()

    def _choose_style(self, mode):
        """Стиль по коду; прежних «Контраст» и «Чистый скан» больше нет — вместо них «Улучшить»."""
        found = {b.property("mode"): b for b in self.filter_group.buttons()}
        found.get(mode, found[scan.FILTER_ENHANCE]).setChecked(True)

    def _filter(self):
        return self.filter_group.checkedButton().property("mode")

    def _schedule_preview(self):
        if not self.timer.isActive():
            self.timer.start()

    def update_preview(self):
        """Считает в фоне. Пока считается, новые движения не копятся: берется только последнее положение."""
        if not self.view.handles or self.saving:
            return
        if self.rendering:
            self.again = True
            return
        self.rendering, self.again = True, False
        k = self.mini.width / self.work.width
        run_task(render_preview, self.mini, [(x * k, y * k) for x, y in self.view.corners()], self._filter(),
                 self.strength.value(), self.rounded.isChecked(), self.margin.value() if self.is_front else None,
                 not self.view.held, self.view.outside(), on_done=self._show_preview,
                 on_fail=lambda _err: self._show_preview(None), pool=SCAN_POOL)

    def _show_preview(self, result):
        self.rendering = False
        if self.closed:
            return
        if result:
            picture, styles, cut = result
            pm = pil_to_pixmap(picture)
            pm = pm.scaled(self.preview.size() * self.devicePixelRatioF(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(self.devicePixelRatioF())
            self.preview.setPixmap(pm)
            for b in self.filter_group.buttons():
                if b.property("mode") in styles:
                    b.setIcon(QIcon(pil_to_pixmap(styles[b.property("mode")])))
            self._note_fill(self.view.outside(), cut)
        if self.again:
            self.update_preview()

    def _note_fill(self, outside, cut):
        self.fill_note.setText("⚠ У края фото обрезаны буквы. Дорисовать их нельзя — нужно новое фото."
                               if cut else "Зеленый край программа дорисует узором карты.")
        self.fill_note.setStyleSheet(f"color:{theme.ACCENT if cut else '#3DDC84'};")
        self.fill_note.setVisible(outside)
        self.bad_b.setVisible(outside and cut and not self.client.bad_photo)

    def mark_bad(self):
        self.state.db.update_client(self.client_id, bad_photo=1)
        self.client = self.state.db.client(self.client_id)
        self.bad_b.hide()
        self.state.data_changed.emit()

    def save_profile(self) -> bool:
        """Записывает исправленные ФИО и ARC (лицо) или адрес (оборот). True — если что-то изменилось."""
        changes = {}
        if self.is_front:
            name, arc = self.name_edit.text().strip(), self.arc_edit.text().strip()
            if name and name != self.client.full_name.upper():
                changes["full_name"] = name
            if arc and arc != self.client.arc_number:
                changes["arc_number"] = arc
        else:
            addr = " ".join(self.addr_edit.text().split())
            if addr and addr != self.client.registered_address:
                changes["registered_address"] = addr
        if changes:
            services.set_client_fields(self.state.db, self.client_id, **changes)
        return bool(changes)

    def done(self, result):
        # исправленные ФИО / адрес сохраняются и при «Отмена» — отменяется только обработка скана
        if self.save_profile() and result != QDialog.Accepted:
            self.state.data_changed.emit()
        self.closed = True
        super().done(result)

    def _state(self):
        """Что влияет на сам скан (ФИО/ARC — нет): углы, поворот, фильтр, сила, поля А4, скругление."""
        return (tuple((round(x), round(y)) for x, y in self.view.corners()), self.rotation, self._filter(),
                self.strength.value(), self.margin.value() if self.is_front else 0, self.rounded.isChecked())

    def _has_result(self) -> bool:
        docs = self.state.db.documents(self.client_id)
        if self.is_front:
            return any(d.doc_type == BUILTIN_A4 and d.path.exists() for d in docs)
        return any(d.doc_type == BUILTIN_BACK and d.is_processed_scan and d.path.exists() for d in docs)

    def apply(self):
        if self.initial is not None and self._state() == self.initial:
            # скан не трогали (исправили только ФИО / номер / адрес) — новый файл не создаем
            self.accept()
            return
        if self.saving:
            return
        corners = [(x / self.scale, y / self.scale) for x, y in self.view.corners()]
        db, cid, path = self.state.db, self.client_id, self.doc.path
        style = dict(rotate=self.rotation, rounded=self.rounded.isChecked())
        args = (corners, self._filter(), self.strength.value())
        front, margin = self.is_front, self.margin.value()

        def save(progress=None):
            out = services.make_id_a4(db, cid, path, *args, margin, manual=True, **style) if front else \
                services.save_back_scan(db, cid, path, *args, **style)
            db.update_client(cid, master_pdf="")            # Master-PDF нужно пересобрать
            services.mark_changed(db, cid)
            return out
        self.saving = True
        self.apply_b.setText("Сохраняю…")
        self.setEnabled(False)
        run_task(save, on_done=self._saved, on_fail=self._not_saved, pool=SCAN_POOL)

    def _saved(self, path):
        self.saving, self.result_path = False, path
        self.setEnabled(True)
        self.accept()

    def _not_saved(self, err):
        self.saving = False
        self.setEnabled(True)
        self.apply_b.setText("Применить и сохранить")
        QMessageBox.warning(self, "Скан не сохранен", err)

    def closeEvent(self, e):
        if self.saving:                          # дождаться записи файла
            e.ignore()
        else:
            super().closeEvent(e)

    def reject(self):
        if not self.saving:
            super().reject()
