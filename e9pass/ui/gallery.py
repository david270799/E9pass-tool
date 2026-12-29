"""Просмотр сканов ID-карт: крупно, с листанием ‹ › по клиентам и лентой внизу."""

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QDialog, QListView, QListWidget,
                               QListWidgetItem, QMessageBox, QWidget)

from .. import reshoot, rescan, services
from ..db import BUILTIN_A4, BUILTIN_FRONT
from ..ocr.ocr_engine import load_image
from .preview import ZoomView
from .widgets import SCAN_POOL, BusyBar, button, hbox, label, pil_to_pixmap, run_task, thumbnail, vbox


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
        # новая обработка: тумблер «Прежний / Новый» показывает, «Применить» — включает то, что показано
        self.versions = QButtonGroup(self)
        self.old_b, self.new_b = button("Прежний скан", chip=True), button("Новая обработка", chip=True)
        for n, b in enumerate((self.old_b, self.new_b)):
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            self.versions.addButton(b, n)
        self.versions.idClicked.connect(lambda n: self.show_version(bool(n)))
        self.version_note = label("", dim=True)
        self.version_note.setMinimumWidth(10)
        self.apply_b = button("Применить", primary=True, small=True, on_click=self.apply_shown)
        self.all_b = button("", small=True, on_click=self.apply_all)
        self.version_row = QWidget()
        self.version_row.setLayout(hbox(self.old_b, self.new_b, self.version_note, None, self.apply_b, self.all_b, spacing=8))
        self.busy = BusyBar()
        self.working = False
        self.closed = False
        for i in self.ids:
            it = QListWidgetItem()
            it.setToolTip(state.db.client(i).full_name)
            self.strip.addItem(it)
        self.strip.currentRowChanged.connect(self.go)
        self.setLayout(vbox(hbox(vbox(self.name, self.sub, spacing=2), None, self.place),
                            hbox(self.prev_b, self.view, self.next_b, spacing=12),
                            hbox(label("колесико — увеличить, двойной щелчок — целиком, ← → — листать", dim=True), None,
                                 self.bad, self.edit_b, button("Закрыть", primary=True, on_click=self.accept), spacing=14),
                            self.version_row, self.busy,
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
        if self.working:                         # идет замена сканов
            return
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
        self.shown_new = rescan.is_new(db, cid)
        self._show_picture(self._picture(cid), bool(scan))
        self._versions(cid)
        self.prev_b.setEnabled(self.index > 0)
        self.next_b.setEnabled(self.index < len(self.ids) - 1)
        self.bad.setChecked(bool(c.bad_photo))
        self.edit_b.setText("Исправить скан" if scan else "Сделать скан")
        self.edit_b.setEnabled(doc is not None)
        self.strip.blockSignals(True)
        self.strip.setCurrentRow(self.index)
        self.strip.blockSignals(False)
        self.strip.scrollToItem(self.strip.item(self.index), QAbstractItemView.PositionAtCenter)

    def _show_picture(self, picture, is_scan: bool):
        if picture is None:
            self.view.set_text("Фото ID нет")
            return
        img = picture if hasattr(picture, "thumbnail") else load_image(picture)
        img.thumbnail((2400, 2400))
        # скан — на белом листе с полем, как на печати: видны все края и скругленные углы
        self.view.set_pixmap(pil_to_pixmap(img), sheet=.08 if is_scan else 0, gap=.03)
        self.view.fit()

    # ------------------------------------------------------------ прежний / новый скан

    def _versions(self, cid):
        db = self.state.db
        now, kept, can = rescan.is_new(db, cid), rescan.previous_picture(db, cid), rescan.can_apply(db, cid)
        both = bool(kept) or can
        for w in (self.old_b, self.new_b, self.version_note):
            w.setVisible(both)
        (self.new_b if self.shown_new else self.old_b).setChecked(True)
        self.version_note.setText("сейчас используется этот" if self.shown_new == now else
                                  "так будет, если нажать «Применить»")
        self.apply_b.setVisible(both and self.shown_new != now)
        self.apply_b.setText("Применить" if self.shown_new else "Вернуть прежний")
        todo, back = self._todo(), rescan.restorable(db, self.ids)
        self.all_b.setText(f"Применить новую ко всем · {len(todo)}" if todo else f"Вернуть прежние всем · {len(back)}")
        self.all_b.setVisible(bool(todo or len(back) > 1))
        self.version_row.setVisible(both or bool(todo) or len(back) > 1)

    def _todo(self):
        db = self.state.db
        return [i for i in self.ids if rescan.can_apply(db, i)]

    def show_version(self, new: bool):
        """Показать прежний или новый скан — пока только посмотреть."""
        db, cid = self.state.db, self.ids[self.index]
        self.shown_new = new
        self._versions(cid)
        if new == rescan.is_new(db, cid):
            self._show_picture(self._picture(cid), True)
        elif rescan.previous_picture(db, cid):
            self._show_picture(rescan.previous_picture(db, cid), True)
        else:                                    # новой еще нет — посчитать в фоне
            self.version_note.setText("готовлю…")

            def done(img):
                if not self.closed and self.ids[self.index] == cid and self.shown_new == new and not self.working:
                    self._versions(cid)
                    self._show_picture(img, True)
            run_task(rescan.preview, db, cid, on_done=done, pool=SCAN_POOL)

    def _run(self, title, fn, *args, after=None):
        if self.working:
            return
        self.working = True
        self.version_row.setEnabled(False)
        self.edit_b.setEnabled(False)
        self.busy.start(title, "")

        def finish(res):
            self.working = False
            if self.closed:
                return
            self.busy.stop()
            self.version_row.setEnabled(True)
            self.waiting = list(range(len(self.ids)))      # миниатюры — заново
            self.timer.start(0)
            self.show_client()
            self.state.data_changed.emit()
            if after:
                after(res)
        run_task(fn, *args, on_done=finish, pool=SCAN_POOL, on_progress=self.busy.set_text,
                 on_fail=lambda err: (finish(None), QMessageBox.warning(self, "Скан", err)))

    def apply_shown(self):
        db, cid = self.state.db, self.ids[self.index]
        self._run("Меняю скан…", rescan.swap if rescan.previous_picture(db, cid) else rescan.apply, db, cid)

    def apply_all(self):
        db, todo = self.state.db, self._todo()
        back = rescan.restorable(db, self.ids)
        text = (f"Применить новую обработку к {len(todo)} сканам?\n\nПрежние сохранятся: вернуть можно для каждой карты "
                "или сразу для всех." if todo else f"Вернуть прежние сканы у {len(back)} клиентов?")
        text += "\n\nГде Master-PDF уже собран, он соберется заново. Если вы его уже отправляли или печатали — сделайте это еще раз."
        if QMessageBox.question(self, "Сканы ID-карт", text) != QMessageBox.Yes:
            return

        def after(res):
            if res and res["failed"]:
                names = "\n• ".join(db.client(i).full_name or "без имени" for i in res["failed"][:15])
                QMessageBox.warning(self, "Сканы ID-карт", f"Не получилось, осталось как было:\n• {names}")
        self._run("Новая обработка сканов…" if todo else "Возвращаю прежние…",
                  rescan.apply_many if todo else rescan.restore_many, db, todo or back, after=after)

    def done(self, result):
        self.closed = True
        super().done(result)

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
