"""Просмотр сканов ID-карт: крупно, с листанием ‹ › по клиентам и лентой внизу."""

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QDialog, QListView, QListWidget, QListWidgetItem

from .. import reshoot, services
from ..db import BUILTIN_A4, BUILTIN_FRONT
from ..ocr.ocr_engine import load_image
from .preview import ZoomView
from .widgets import button, hbox, label, pil_to_pixmap, thumbnail, vbox


def front_photo(db, client_id):
    """Исходное фото лица (документ) или None."""
    return next((d for d in db.documents_of_type(client_id, BUILTIN_FRONT) if not d.is_processed_scan and d.path.exists()), None)


def scan_image(db, client_id):
    """Готовый скан лица (картинка карты) или None."""
    c = db.client(client_id)
    if not c or not any(d.path.exists() for d in db.documents_of_type(client_id, BUILTIN_A4)):
        return None
    png = c.folder / services.SCANS / "ID_front_scan.png"
    return png if png.exists() else None


def edit_scan(state, client_id, doc, parent) -> bool:
    """Открыть редактор скана; True — скан сохранен."""
    from .scan_editor import ScanEditor
    if not ScanEditor(state, client_id, doc, parent).exec():
        return False
    reshoot.scan_ready(state.db, client_id, doc.id)
    state.data_changed.emit()
    state.busy_changed.emit("Скан сохранен")
    return True


class ScanGallery(QDialog):
    def __init__(self, state, client_ids, current=None, title="ID-карты", parent=None):
        super().__init__(parent)
        self.state, self.ids = state, list(client_ids)
        self.setWindowTitle(title)
        self.resize(1120, 860)
        self.index = self.ids.index(current) if current in self.ids else 0

        self.name = label("", h2=True)
        self.name.setStyleSheet("font-size:20px;font-weight:800;")
        self.sub = label("", muted=True)
        self.place = label("", muted=True)
        big = ("QPushButton{font-size:30px;font-weight:700;min-width:56px;max-width:56px;min-height:120px;"
               "padding:0 0 6px 0;}")
        self.prev_b = button("‹", on_click=lambda: self.go(self.index - 1))
        self.next_b = button("›", on_click=lambda: self.go(self.index + 1))
        for b, tip in ((self.prev_b, "Предыдущий (←)"), (self.next_b, "Следующий (→)")):
            b.setStyleSheet(big)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
        self.view = ZoomView()
        self.view.setFocusPolicy(Qt.NoFocus)
        self.bad = QCheckBox("Плохое фото")
        self.bad.setToolTip("Клиент попадет в список «Кому переснять»")
        self.bad.setFocusPolicy(Qt.NoFocus)
        self.bad.clicked.connect(self.set_bad)
        self.edit_b = button("Исправить скан", on_click=self.edit)
        self.strip = QListWidget()
        self.strip.setViewMode(QListView.IconMode)
        self.strip.setFlow(QListView.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListView.Static)
        self.strip.setIconSize(QSize(104, 66))
        self.strip.setGridSize(QSize(116, 76))
        self.strip.setFixedHeight(100)
        self.strip.setSelectionMode(QAbstractItemView.SingleSelection)
        self.strip.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.strip.setFocusPolicy(Qt.NoFocus)
        self.strip.setStyleSheet("QListWidget{border:none;background:transparent;}"
                                 "QListWidget::item{border:2px solid transparent;border-radius:8px;}"
                                 "QListWidget::item:selected{border:2px solid #F5C518;background:transparent;}")
        for i in self.ids:
            it = QListWidgetItem()
            it.setToolTip(state.db.client(i).full_name)
            self.strip.addItem(it)
        self.strip.currentRowChanged.connect(self.go)
        self.setLayout(vbox(hbox(vbox(self.name, self.sub, spacing=2), None, self.place),
                            hbox(self.prev_b, self.view, self.next_b, spacing=12),
                            hbox(label("колесико — увеличить, двойной щелчок — целиком, ← → — листать", dim=True), None,
                                 self.bad, self.edit_b, button("Закрыть", primary=True, on_click=self.accept), spacing=14),
                            self.strip, spacing=12, margins=(20, 16, 20, 12)))
        self.strip.setVisible(len(self.ids) > 1)
        self.waiting = list(range(len(self.ids)))   # миниатюры — по одной, чтобы окно открылось сразу
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._load_next)
        self.timer.start(0)
        self.show_client()

    def _load_next(self):
        if not self.waiting:
            self.timer.stop()
            return
        self._load(self.waiting.pop(0))

    def _load(self, i):
        path = self._picture(self.ids[i])
        pm = thumbnail(path, 208) if path else None
        icon = QIcon()
        for mode in (QIcon.Normal, QIcon.Selected) if pm else ():      # выбранная — той же картинкой, без синевы
            icon.addPixmap(pm, mode)
        self.strip.item(i).setIcon(icon)

    def _picture(self, client_id):
        doc = front_photo(self.state.db, client_id)
        return scan_image(self.state.db, client_id) or (doc.path if doc else None)

    def go(self, index: int):
        if 0 <= index < len(self.ids) and index != self.index:
            self.index = index
            self.show_client()

    def show_client(self):
        db, cid = self.state.db, self.ids[self.index]
        c, doc, scan = db.client(cid), front_photo(db, cid), scan_image(db, cid)
        self.name.setText(c.full_name or "(без имени)")
        self.sub.setText((c.arc_number or "номер не указан")
                         + ("" if scan else " · скана еще нет — это исходное фото" if doc else ""))
        self.sub.setStyleSheet("" if scan else "color:#F5C518;")
        self.place.setText(f"{self.index + 1} из {len(self.ids)}")
        path = self._picture(cid)
        if path:
            img = load_image(path)
            img.thumbnail((2400, 2400))
            # скан — на белом листе с полем, как на печати: видны все края и скругленные углы
            self.view.set_pixmap(pil_to_pixmap(img), sheet=.08 if scan else 0, gap=.03)
            self.view.fit()
        else:
            self.view.set_text("Фото ID нет")
        self.prev_b.setEnabled(self.index > 0)
        self.next_b.setEnabled(self.index < len(self.ids) - 1)
        self.bad.setChecked(bool(c.bad_photo))
        self.edit_b.setText("Исправить скан" if scan else "Сделать скан")
        self.edit_b.setEnabled(doc is not None)
        self.strip.blockSignals(True)
        self.strip.setCurrentRow(self.index)
        self.strip.blockSignals(False)
        self.strip.scrollToItem(self.strip.item(self.index), QAbstractItemView.PositionAtCenter)

    def set_bad(self, on):
        cid = self.ids[self.index]
        self.state.db.update_client(cid, bad_photo=int(on))
        if not on:
            reshoot.discard(self.state.db, cid)
        self.state.data_changed.emit()

    def edit(self):
        cid = self.ids[self.index]
        if edit_scan(self.state, cid, front_photo(self.state.db, cid), self):
            self._load(self.index)
            self.show_client()

    def keyPressEvent(self, e):
        step = {Qt.Key_Left: -1, Qt.Key_PageUp: -1, Qt.Key_Right: 1, Qt.Key_PageDown: 1}.get(e.key())
        if step:
            self.go(self.index + step)
        else:
            super().keyPressEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        self.view.fit()
