"""«Плохие фото ID»: кому переснять (и список в Excel), новые фото пачкой, выравнивание."""

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QGridLayout, QHeaderView, QLabel, QMessageBox,
                               QScrollArea, QTableWidget, QTableWidgetItem, QWidget)

from .. import reshoot
from ..ocr.ocr_engine import IMAGE_EXTENSIONS
from . import theme
from .gallery import ScanGallery, scan_image
from .widgets import (BusyBar, DropZone, NoWheelComboBox, button, clear_layout, frame, hbox, label, open_path, run_task,
                      thumbnail, vbox, wrap_label)

GREEN = "#3DDC84"


def _caps(text, color):
    w = label(text, caps=True)
    w.setStyleSheet(f"color:{color};font-size:12px;font-weight:700;letter-spacing:1px;")
    return w


class ReshootPage(QWidget):
    def __init__(self, state):
        super().__init__()
        self.setObjectName("Page")
        self.state = state
        self.ready = []                       # клиенты, у которых скан сделан сейчас

        self.title = label("Кому переснять", h2=True)
        self.export_b = button("Экспорт в Excel", primary=True, on_click=self.export)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["ФИО", "Номер ID", "Телефон", "Статус"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setStyleSheet("QTableWidget{border:none;}")
        head = self.table.horizontalHeader()
        head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 140), (2, 125), (3, 118)):
            self.table.setColumnWidth(c, w)
        self.table.cellDoubleClicked.connect(lambda r, _c: self.state.open_client.emit(
            self.table.item(r, 0).data(Qt.UserRole)))
        left = frame("panel")
        left.setLayout(vbox(hbox(self.title, None, self.export_b),
                            wrap_label("Все, у кого в карточке стоит «Плохое фото», за все месяцы. Двойной щелчок — "
                                       "открыть карточку. В Excel: ФИО, номер ID, телефон.", dim=True),
                            self.table, spacing=10, margins=(18, 16, 18, 16)))

        self.drop = DropZone("Перетащите сюда все новые фото сразу",
                             "от всех клиентов вперемешку — номер ID программа прочитает сама, на этом компьютере",
                             IMAGE_EXTENSIONS, "Фото (*.jpg *.jpeg *.png *.heic *.webp *.bmp)")
        self.drop.files_dropped.connect(self.add_files)
        self.busy = BusyBar()
        self.list = vbox(spacing=8)
        host = QWidget()
        host.setLayout(self.list)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(host)
        right = frame("panel")
        right.setLayout(vbox(label("Новые фото", h2=True), self.drop, self.busy, area, spacing=10,
                             margins=(18, 16, 18, 16)))
        body = QGridLayout()
        body.setSpacing(16)
        for col, w in enumerate((left, right)):
            w.setMinimumWidth(10)
            body.addWidget(w, 0, col)
            body.setColumnStretch(col, 1)
        self.gallery_b = button("Просмотр всех ID-карт", on_click=self.show_gallery)
        self.setLayout(vbox(hbox(label("Плохие фото ID", h1=True), None, self.gallery_b), body, spacing=16, margins=(32, 24, 32, 20)))
        state.data_changed.connect(lambda: self.isVisible() and self.refresh())

    # ------------------------------------------------------------ отрисовка

    def refresh(self):
        db = self.state.db
        month = db.clients(self.state.period)
        self.gallery_b.setText(f"Просмотр всех ID-карт · {len(month)}")
        self.gallery_b.setToolTip(f"Сканы всех клиентов месяца {self.state.period} — листать кнопками ‹ ›")
        self.gallery_b.setEnabled(bool(month))
        clients = reshoot.flagged(db)
        waiting = {c.id: reshoot.pending(db, c.id) for c in clients}
        self.title.setText(f"Кому переснять · {len(clients)}" if clients else "Кому переснять")
        self.export_b.setEnabled(bool(clients))
        self.table.setRowCount(len(clients))
        for r, c in enumerate(clients):
            for col, text in enumerate((c.full_name or "(без имени)", c.arc_number, c.phone)):
                it = QTableWidgetItem(text)
                it.setData(Qt.UserRole, c.id)
                it.setToolTip(f"{text}\n{c.batch_period}" if col == 0 else text)
                self.table.setItem(r, col, it)
            pill = QLabel("выровнять" if waiting[c.id] else "ждет фото")
            pill.setStyleSheet((f"background:{theme.ACCENT};color:#121212;border:none;" if waiting[c.id] else
                                f"border:1px solid {theme.DIM};color:{theme.MUTED};")
                               + "border-radius:10px;padding:2px 10px;font-size:12px;font-weight:700;")
            cell = QWidget()
            cell.setLayout(hbox(pill, None, margins=(4, 0, 0, 0)))
            self.table.setCellWidget(r, 3, cell)
            self.table.setRowHeight(r, 46)

        clear_layout(self.list)
        align = [c for c in clients if waiting[c.id]]
        lost = reshoot.unknown(db)
        if align:
            self.list.addWidget(_caps(f"НУЖНО ВЫРОВНЯТЬ · {len(align)}", theme.ACCENT))
        for c in align:
            self.list.addWidget(self._align_row(c, waiting[c.id]))
        if lost:
            self.list.addWidget(_caps(f"НЕ УЗНАЛ, ЧЬЕ · {len(lost)}", theme.MUTED))
        for x in lost:
            self.list.addWidget(self._lost_row(x, clients))
        ready = [c for c in map(db.client, self.ready) if c and not c.bad_photo]
        if ready:
            self.list.addWidget(_caps(f"СКАН ГОТОВ · {len(ready)}", GREEN))
        for c in ready:
            png = scan_image(db, c.id)
            self.list.addWidget(self._row([png] if png else [], c.full_name,
                                          "отметка «Плохое фото» снята, старые фото удалены",
                                          on_photo=lambda _p, i=c.id: self.show_gallery(i)))
        if not (align or lost or ready):
            self.list.addWidget(wrap_label("Когда клиенты пришлют новые фото — перетащите их сюда все вместе. "
                                           "Программа разложит их по клиентам и заменит старые.", muted=True))
        self.list.addStretch(1)

    def _row(self, photos, title, note, *actions, warn=False, on_photo=None):
        pics = hbox(spacing=6)
        for p in photos:
            pm, pic = thumbnail(p, 78), QLabel()
            pic.setFixedSize(80, 54)
            pic.setAlignment(Qt.AlignCenter)
            if pm:
                pic.setPixmap(pm.scaled(78, 52, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            pic.setCursor(Qt.PointingHandCursor)
            pic.setToolTip("Посмотреть крупно")
            pic.mousePressEvent = lambda _e, f=p: (on_photo or self.preview)(f)
            pics.addWidget(pic)
        name = wrap_label(title)
        name.setStyleSheet("font-weight:700;")
        text = wrap_label(note, dim=True)
        if warn:
            text.setStyleSheet(f"color:{theme.ACCENT};font-size:12px;")
        box = frame("card")
        lay = hbox(pics, vbox(None, name, text, None, spacing=2), *actions, spacing=12, margins=(12, 9, 12, 9))
        lay.setStretch(1, 1)
        box.setLayout(lay)
        return box

    def _align_row(self, c, info):
        docs = {d.id: d for d in self.state.db.documents(c.id)}
        new = [k for k in ("front", "back") if info[k] in docs]
        words = {"front": "лицо", "back": "оборот"}
        note = f"{c.arc_number} · новое: {' и '.join(words[k] for k in new)}"
        check = [k for k in info["check"] if k in new]
        if check:
            note += f" · проверьте, его ли это {' и '.join(words[k] for k in check)}"
        back = button("↶", small=True, on_click=lambda: self.undo(c.id))
        back.setToolTip("Это не его фото: вернуть старые, новые — в «Не узнал, чье»")
        go = button("Выровнять" if "front" in new else "Проверить", primary=True, small=True,
                    on_click=lambda: self.align(c.id))
        return self._row([docs[info[k]].path for k in new], c.full_name or "(без имени)", note, back, go, warn=bool(check))

    def _lost_row(self, x, clients):
        who = NoWheelComboBox()
        who.setFixedWidth(190)
        who.addItem("Чье это фото?", None)
        ids = [c.id for c in clients]
        if x.get("suggest") and x["suggest"] not in ids:
            c = self.state.db.client(x["suggest"])
            if c:
                who.addItem(c.full_name, c.id)
        for c in clients:
            who.addItem(f"{c.full_name or '(без имени)'} · {c.arc_number}", c.id)
        who.activated.connect(lambda _i: who.currentData() and self.give(x["file"], who.currentData()))
        drop = button("✕", small=True, on_click=lambda: self.forget(x))
        drop.setToolTip("Убрать из списка (ваш исходный файл останется)")
        return self._row([Path(x["file"])], x["name"], x["why"], who, drop)

    # ------------------------------------------------------------ действия

    def add_files(self, files):
        if not self.drop.isEnabled():
            return
        self.drop.setEnabled(False)
        self.busy.start("Читаю номера ID…", "")

        def done(res):
            self.drop.setEnabled(True)
            self.busy.stop()
            self.state.busy_changed.emit(f"Новые фото: клиентов узнано {res.placed}, не узнано фото {res.lost}")
            self.state.data_changed.emit()

        def failed(err):
            self.drop.setEnabled(True)
            self.busy.stop()
            QMessageBox.warning(self, "Новые фото", err)
        run_task(reshoot.distribute, self.state.db, files, on_progress=self.busy.set_text, on_done=done, on_fail=failed)

    def align(self, client_id):
        """Лицо — редактор скана; оборот — крупно с адресом. После этого клиент уходит из списка."""
        from .back_viewer import BackViewer
        from .scan_editor import ScanEditor
        db = self.state.db
        info = reshoot.pending(db, client_id)
        docs = {d.id: d for d in db.documents(client_id)}
        front, back = docs.get(info["front"]), docs.get(info["back"])
        if front and not ScanEditor(self.state, client_id, front, self).exec():
            return
        if back and not BackViewer(self.state, client_id, back, self).exec():
            if not front:
                return
        reshoot.finish(db, client_id)
        self.ready = [client_id] + [i for i in self.ready if i != client_id]
        self.state.data_changed.emit()

    def show_gallery(self, current=None):
        """Сканы всех клиентов выбранного месяца."""
        ids = [c.id for c in self.state.db.clients(self.state.period)]
        if current and current not in ids:       # клиент другого месяца
            ids = [current]
        if ids:
            ScanGallery(self.state, ids, current or None, f"ID-карты · {self.state.period}", self).exec()

    def undo(self, client_id):
        reshoot.undo(self.state.db, client_id)
        self.state.data_changed.emit()

    def give(self, file, client_id):
        reshoot.assign_unknown(self.state.db, file, client_id)
        self.state.data_changed.emit()

    def forget(self, x):
        reshoot.forget(self.state.db, x["file"])
        self.refresh()

    def preview(self, path):
        from .preview import show_preview
        show_preview(path, "Фото ID", self)

    def export(self):
        clients = reshoot.flagged(self.state.db)
        path, _ = QFileDialog.getSaveFileName(self, "Список для пересъемки",
                                              f"Переснять_ID_{date.today():%Y-%m-%d}.xlsx", "Excel (*.xlsx)")
        if path:
            try:
                reshoot.export_list(clients, Path(path))
            except OSError as e:
                QMessageBox.warning(self, "Экспорт", f"Файл не сохранился (возможно, открыт в Excel):\n{e}")
                return
            open_path(path)
