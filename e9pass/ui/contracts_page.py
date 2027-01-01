"""Договоры → Excel: ФИО, дата рождения, телефон и e-mail из бланков E9PASS (서비스 신청서)."""

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFileDialog, QHeaderView, QMessageBox, QPushButton,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QWidget)

from .. import contract_docs, contracts, reconcile
from . import theme
from .widgets import (MONTHS_RU, BusyBar, CapitalsDelegate, DropZone, NoWheelComboBox, button, frame, hbox, label, open_path,
                      run_task, vbox, wrap_label)

# колонка таблицы → поле ContractData (None — только для показа)
COLUMNS = [("№", None, 44), ("Номер договора", "number", 165), ("ФИО", "full_name", 260), ("Дата рождения", "birth_date", 115),
           ("Телефон", "phone", 130), ("E-mail", "email", 170), ("Откуда", None, 125), ("Замечания", None, 110)]
EDITABLE = {1, 2, 3, 4, 5}
CHECK_COLUMNS = [("Номер договора", 165), ("Имя в Excel", 225), ("Дата рожд.", 95), ("Заявка", 100),
                 ("Клиент в программе", 270), ("Результат", 260)]
KIND_COLOR = {reconcile.OK: "#3DDC84", reconcile.NO_CONTRACT: "#FF6B6E", reconcile.NO_CLIENT: "#FF6B6E",
              reconcile.NOT_IN_EXCEL: theme.ACCENT, reconcile.DIFFERENT: theme.ACCENT, reconcile.NO_NUMBER: theme.MUTED}


def _table(columns, stretch):
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels([c[0] for c in columns])
    t.verticalHeader().hide()
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setShowGrid(False)
    t.setWordWrap(False)
    t.setTextElideMode(Qt.ElideRight)
    t.setStyleSheet("QTableWidget{border:none;}")
    t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for i, c in enumerate(columns):
        t.setColumnWidth(i, c[-1])
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return t


class Tile(QPushButton):
    """Итог сверки: число и подпись; нажать — оставить в таблице только эти строки."""

    def __init__(self, caption, color):
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.value = label("0")
        self.value.setStyleSheet(f"font-size:26px;font-weight:800;color:{color};")
        text = label(caption, muted=True)
        text.setMinimumWidth(10)
        for w in (self.value, text):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setLayout(vbox(self.value, text, spacing=0, margins=(14, 8, 8, 10)))
        self.setStyleSheet(f"QPushButton{{border:1px solid rgba(255,255,255,0.14);background:{theme.SURFACE};"
                           "border-radius:14px;min-height:76px;max-height:76px;padding:0;}QPushButton:hover{border-color:rgba(255,255,255,0.45);}"
                           f"QPushButton:checked{{border:2px solid {theme.TEXT};}}")


class ContractsPage(QWidget):
    def __init__(self, state):
        super().__init__()
        self.setObjectName("Page")
        self.state = state
        self.rows = []          # ContractData — в порядке добавления
        self.hashes = set()     # повторно тот же файл не читаем
        self.running = False
        self.list, self.list_name, self.result, self.shown = [], "", None, []

        self.stats = label("", muted=True)
        self.stats.setMinimumWidth(10)
        self.export_b = button("Скачать Excel", primary=True, on_click=self.export)
        self.export_b.setToolTip("Номер договора, ФИО, дата рождения, телефон, e-mail. Этот файл можно загрузить кнопкой "
                                 "«Импорт реестра» на главном экране — телефоны и e-mail попадут в карточки клиентов")
        self.clear_b = button("Очистить список", on_click=self.clear)
        self.result_b = button("Скачать результат в Excel", primary=True, on_click=self.export_result)
        self.tab_group, self.tabs = QButtonGroup(self), []
        for i, text in enumerate(("Договоры", "Сверка с Excel")):
            b = button(text, chip=True)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, n=i: self.open_tab(n))
            self.tab_group.addButton(b, i)
            self.tabs.append(b)
        self.busy = BusyBar()
        self.stack = QStackedWidget()
        self.stack.addWidget(self._contracts_tab())
        self.stack.addWidget(self._check_tab())
        head = hbox(vbox(label("Договоры → Excel", h1=True), self.stats, spacing=2), self.clear_b, self.export_b,
                    self.result_b, spacing=12)
        head.setStretch(0, 1)
        root = vbox(head, hbox(*self.tabs, None, spacing=8), self.busy, self.stack, spacing=14, margins=(32, 24, 32, 20))
        root.setStretch(3, 1)
        self.setLayout(root)
        self.fill_months()
        self.open_tab(0)
        self.refresh()

    def _month_combo(self):
        c = NoWheelComboBox()
        c.setFixedWidth(240)
        return c

    def _contracts_tab(self):
        self.month = self._month_combo()
        self.take_b = button("Взять договоры", primary=True, on_click=self.take)
        cards = frame("panel")
        note = wrap_label("договоры, которые уже загружены в программу", dim=True)
        line = hbox(vbox(label("Из карточек клиентов", h2=True), note, spacing=2), label("Месяц", dim=True), self.month,
                    self.take_b, spacing=10, margins=(16, 12, 16, 12))
        line.setStretch(0, 1)
        cards.setLayout(line)
        drop = DropZone("Или перетащите файлы", "PDF или фото бланка · можно папку целиком", contracts.CONTRACT_EXTENSIONS,
                        "Договоры (*.pdf *.jpg *.jpeg *.png)", compact=True)
        drop.files_dropped.connect(self.add_files)
        self.table = _table(COLUMNS, 2)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setItemDelegateForColumn(2, CapitalsDelegate(self.table))     # ФИО — большими буквами
        self.table.itemChanged.connect(self._edited)
        self.empty = label("Возьмите договоры из карточек или перетащите файлы.", muted=True)
        return self._page(cards, drop, self._panel(self.table, self.empty))

    def _check_tab(self):
        self.check_month = self._month_combo()
        self.check_month.activated.connect(lambda _i: self.compare())
        self.list_title, self.list_note = label("Список с сайта RA", h2=True), wrap_label("", dim=True)
        self.list_b = button("Выбрать Excel…", primary=True, on_click=self.choose_list)
        top = frame("panel")
        line = hbox(vbox(self.list_title, self.list_note, spacing=2), label("Сверить с", dim=True), self.check_month,
                    self.list_b, spacing=10, margins=(16, 12, 16, 12))
        line.setStretch(0, 1)
        top.setLayout(line)
        self.kind, self.tiles, self.tile_group = "", {}, QButtonGroup(self)
        tiles = hbox(spacing=10)
        for key, text in (("", "все"), *reconcile.TITLES.items()):
            t = Tile(text, KIND_COLOR.get(key, theme.TEXT))
            t.clicked.connect(lambda _=False, k=key: self._show_kind(k))
            self.tile_group.addButton(t)
            self.tiles[key] = t
            tiles.addWidget(t)
        self.check_table = _table(CHECK_COLUMNS, 4)
        self.check_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.check_table.cellDoubleClicked.connect(self._open_client)
        self.check_empty = label("Выберите Excel со списком заявок или перетащите его в окно.", muted=True)
        self.tiles_row = QWidget()
        self.tiles_row.setLayout(tiles)
        return self._page(top, self.tiles_row, self._panel(self.check_table, self.check_empty))

    @staticmethod
    def _panel(table, empty):
        empty.setAlignment(Qt.AlignCenter)
        box = frame("panel")
        box.setLayout(vbox(table, empty, spacing=0, margins=(10, 10, 10, 10)))
        return box

    @staticmethod
    def _page(*parts):
        w, lay = QWidget(), vbox(*parts, spacing=14)
        lay.setStretch(len(parts) - 1, 1)        # лишнее место — таблице, а не надписям
        w.setLayout(lay)
        return w

    # ------------------------------------------------------------ вкладки и месяцы
    def open_tab(self, n: int):
        self.tabs[n].setChecked(True)
        self.stack.setCurrentIndex(n)
        for w in (self.clear_b, self.export_b):
            w.setVisible(n == 0)
        self.result_b.setVisible(n == 1)
        self._stats()

    def fill_months(self):
        db = self.state.db
        periods = [p for p in db.periods() if p]
        for combo in (self.month, self.check_month):
            chosen = combo.currentData() if combo.count() else self.state.period
            combo.blockSignals(True)
            combo.clear()
            for p in periods:
                y, m = p.split("-")
                combo.addItem(f"{MONTHS_RU[int(m) - 1]} {y} · {contract_docs.count(db, p)}", p)
            combo.addItem("Все месяцы", "")
            i = combo.findData(chosen)
            combo.setCurrentIndex(i if i >= 0 else 0)
            combo.setToolTip("Число — сколько договоров в карточках этого месяца")
            combo.blockSignals(False)

    def showEvent(self, e):
        super().showEvent(e)
        self.fill_months()

    # ------------------------------------------------------------ договоры из карточек
    def take(self):
        if self.running:
            return

        def done(rows):
            have = {r.doc_id for r in self.rows if r.doc_id}
            new = [r for r in rows if r.doc_id not in have]
            self.rows += new
            self.refresh()
            if not new:
                QMessageBox.information(self, "Договоры", "В карточках этого месяца нет договоров." if not rows else
                                        "Все договоры этого месяца уже в списке.")
        self._run("Беру договоры из карточек…", contract_docs.of_month, self.state.db, self.month.currentData(), on_done=done)

    def _run(self, title, fn, *args, on_done):
        self.running = True
        self.busy.start(title, "")
        self._set_enabled(False)

        def finish(res, err=""):
            self.running = False
            self.busy.stop()
            self._set_enabled(True)
            self._stats()
            QMessageBox.warning(self, "Договоры", err) if err else on_done(res)
        run_task(fn, *args, on_done=finish, on_fail=lambda err: finish(None, err), on_progress=self.busy.set_text)

    # ------------------------------------------------------------ сверка
    def choose_list(self):
        path, _ = QFileDialog.getOpenFileName(self, "Список заявок", "", "Excel (*.xls *.xlsx *.xlsm *.htm *.html)")
        if path:
            self.load_list(Path(path))

    def load_list(self, path: Path):
        if self.running:
            return
        self.open_tab(1)
        try:
            self.list = reconcile.read_list(path)
        except reconcile.ListError as e:
            QMessageBox.warning(self, "Сверка с Excel", str(e))
            return
        self.list_name = path.name
        self.compare()

    def compare(self):
        if not self.list or self.running:
            return

        def done(res):
            self.result = res
            self._show_kind("")
        self._run("Сверяю…", reconcile.compare, self.state.db, self.list, self.check_month.currentData(), on_done=done)

    def _show_kind(self, kind):
        self.kind = kind
        self.tiles[kind].setChecked(True)
        lines = self.result.lines if self.result else []
        counts = self.result.counts() if self.result else {}
        for key, t in self.tiles.items():
            t.value.setText(str(counts.get(key, 0) if key else len(lines)))
        self.shown = [x for x in lines if not kind or x.kind == kind]
        t = self.check_table
        t.setRowCount(len(self.shown))
        for r, x in enumerate(self.shown):
            for c, text in enumerate((x.number, x.excel_name or "—", x.birth, ".".join(reversed(x.when.split("-"))) or "—", x.client or "—", x.text)):
                it = QTableWidgetItem(text)
                it.setToolTip(text + ("\nДвойной щелчок — открыть карточку" if x.client_id else ""))
                if c == 5:
                    it.setForeground(QColor(KIND_COLOR[x.kind]))
                t.setItem(r, c, it)
        self._stats()

    def _open_client(self, row, _col):
        if row < len(self.shown) and self.shown[row].client_id:
            self.state.open_client.emit(self.shown[row].client_id)

    def export_result(self):
        if not self.result:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Куда сохранить результат", f"Сверка_{date.today():%Y-%m-%d}.xlsx",
                                              "Excel (*.xlsx)")
        if not path:
            return
        try:
            reconcile.export(self.result.lines, Path(path))
        except PermissionError:
            QMessageBox.warning(self, "Ошибка", "Файл открыт в Excel. Закройте его и повторите.")
            return
        open_path(Path(path))

    def _stats(self):
        ready = self.result is not None
        self.result_b.setEnabled(ready and not self.running)
        self.check_table.setVisible(ready)
        self.tiles_row.setVisible(ready)
        self.check_empty.setVisible(not ready)
        self.list_b.setText("Другой Excel…" if ready else "Выбрать Excel…")
        self.list_title.setText(f"{self.list_name} · заявок: {len(self.list)}" if ready else "Список с сайта RA")
        self.list_note.setText("сверка по номеру договора (신청번호)" + ("" if ready else
                               "; подходит файл прямо с сайта, .xls или .xlsx"))
        self.tabs[0].setText(f"Договоры · {len(self.rows)}" if self.rows else "Договоры")
        bad = sum(1 for x in self.rows if x.problems)
        first = self.stack.currentIndex() == 0
        self.stats.setText((f"договоров: {len(self.rows)}" + (f" · с замечаниями: {bad}" if bad else "") if self.rows else
                            "договоров пока нет") if first else "кого не хватает в программе и кого нет в списке")
        self.stats.setStyleSheet(f"color:{theme.ACCENT};" if bad and first else "")
        self.export_b.setEnabled(bool(self.rows) and not self.running)

    # ------------------------------------------------------------ добавление
    def add_files(self, files):
        if self.running:
            QMessageBox.information(self, "Договоры", "Подождите — предыдущие файлы еще читаются.")
            return
        lists = [Path(f) for f in files if Path(f).suffix.lower() in reconcile.EXTENSIONS]
        if lists:                                # Excel — это список для сверки
            self.load_list(lists[0])
            return
        self.open_tab(0)
        new, skipped = [], 0
        for f in files:
            f = Path(f)
            if f.suffix.lower() not in contracts.CONTRACT_EXTENSIONS:
                continue
            h = contracts.file_hash(f)
            if h in self.hashes:
                skipped += 1
                continue
            self.hashes.add(h)
            new.append(f)
        if skipped:
            self.state.busy_changed.emit(f"Договоры: повторы пропущены — {skipped}")
        if not new:
            if skipped:
                QMessageBox.information(self, "Договоры", f"Эти файлы уже в списке (повторов: {skipped}).")
            return
        self.running = True
        self.busy.start("Читаю договоры…", f"0 из {len(new)}")
        self._set_enabled(False)

        def done(rows):
            self.running = False
            self.busy.stop()
            self._set_enabled(True)
            self.state.busy_changed.emit("")
            self.rows += rows
            self.refresh()
            bad = [r for r in rows if r.problems]
            if bad:
                QMessageBox.information(self, "Договоры", f"Прочитано: {len(rows)}. С замечаниями: {len(bad)} — "
                                        "они подсвечены в таблице, данные можно вписать вручную.")

        def failed(err):
            self.running = False
            self.busy.stop()
            self._set_enabled(True)
            QMessageBox.warning(self, "Договоры", err)

        run_task(contracts.read_contracts, new, on_done=done, on_fail=failed,
                 on_progress=lambda m: (self.busy.set_text(m), self.state.busy_changed.emit(m)))

    def _set_enabled(self, on: bool):
        for w in (self.export_b, self.clear_b, self.take_b, self.list_b, self.check_month, self.month):
            w.setEnabled(on)

    def clear(self):
        if self.rows and QMessageBox.question(self, "Очистить", f"Убрать из списка все договоры ({len(self.rows)})?\n"
                                              "Сами файлы не удаляются.") != QMessageBox.Yes:
            return
        self.rows, self.hashes = [], set()
        self.refresh()

    # ------------------------------------------------------------ таблица
    def refresh(self):
        numbers = [x.number for x in self.rows if x.number]
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            remarks = list(row.problems) + (["номер повторяется"] if numbers.count(row.number) > 1 else [])
            values = [str(r + 1), row.number, row.full_name, row.birth_date, row.phone, row.email,
                      "карточка клиента" if row.doc_id else row.file, ", ".join(remarks)]
            for c, text in enumerate(values):
                it = QTableWidgetItem(text)
                if c not in EDITABLE:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if c == 6:
                    it.setToolTip(f"{row.file}\nпрочитано: {row.source}" if row.source else row.file)
                if c == 7 and remarks:
                    it.setForeground(Qt.yellow)
                    it.setToolTip(text)
                if c in EDITABLE and not text:
                    it.setToolTip("Пусто — двойной щелчок, чтобы вписать")
                self.table.setItem(r, c, it)
        self.table.blockSignals(False)
        self.table.setVisible(bool(self.rows))
        self.empty.setVisible(not self.rows)
        self._stats()

    def _edited(self, item):
        field = COLUMNS[item.column()][1]
        if not field or item.row() >= len(self.rows):
            return
        text = " ".join(item.text().split())
        if field == "full_name":
            text = text.upper()
        elif field == "email":
            text = text.lower()
        elif field == "phone":
            text = contracts.normalize_mobile(text) or text
        elif field == "birth_date":
            text = contracts.normalize_birth(text) or text
        elif field == "number":
            text = contracts.normalize_number(text) or text
        row = self.rows[item.row()]
        setattr(row, field, text)
        doc = contract_docs.find_doc(self.state.db, row) if field == "number" else None
        if doc and (not text or contracts.normalize_number(text)):
            contract_docs.set_number(self.state.db, doc, text)      # запомнить и для сверки, и для печати
        self.refresh()

    # ------------------------------------------------------------ экспорт
    def export(self):
        if not self.rows:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Куда сохранить Excel", f"Договоры_{date.today():%Y-%m-%d}.xlsx",
                                              "Excel (*.xlsx)")
        if not path:
            return
        try:
            contracts.export_contracts(self.rows, Path(path))
        except PermissionError:
            QMessageBox.warning(self, "Ошибка", "Файл открыт в Excel. Закройте его и повторите.")
            return
        QMessageBox.information(self, "Готово", f"Сохранено: {path}\nСтрок: {len(self.rows)}")
