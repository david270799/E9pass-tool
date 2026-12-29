"""«Настройки»: что показывать в программе, ID-карты, папки и синхронизация."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QFileDialog, QGridLayout, QLineEdit, QScrollArea, QSlider,
                               QStackedWidget, QWidget)

from .. import scan
from . import options
from .widgets import NoWheelComboBox, button, frame, hbox, label, vbox, wrap_label


def _scroll(*blocks) -> QScrollArea:
    host = QWidget()
    host.setLayout(vbox(*blocks, None, spacing=14, margins=(0, 0, 8, 0)))
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(host)
    return area


class SettingsPage(QWidget):
    TABS = (("view", "Что показывать"), ("id", "ID-карты"), ("folders", "Папки и синхронизация"))

    def __init__(self, state):
        super().__init__()
        self.setObjectName("Page")
        self.state = state
        self.switches = {}
        self.stack = QStackedWidget()
        self.stack.addWidget(_scroll(*(self._switches(k, columns=2) for k in ("menu", "home", "client")),
                                     hbox(button("Включить все", on_click=self.show_all), None)))
        self.stack.addWidget(_scroll(self._switches("scan", columns=1), self._start_values(), self._samples()))
        self.stack.addWidget(_scroll(self._inbox(), self._sync()))
        tabs = hbox(spacing=8)
        self.tab_group = QButtonGroup(self)
        self.tab_buttons = {}
        for i, (key, text) in enumerate(self.TABS):
            b = button(text, chip=True)
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.clicked.connect(lambda _=False, n=i: self.stack.setCurrentIndex(n))
            self.tab_group.addButton(b)
            self.tab_buttons[key] = b
            tabs.addWidget(b)
        tabs.addStretch(1)
        self.setLayout(vbox(label("Настройки", h1=True), tabs, self.stack, spacing=16, margins=(32, 24, 32, 20)))
        self._sync_info()
        state.sync_status.connect(lambda _t: self._sync_info())

    def open_tab(self, key: str):
        self.tab_buttons[key].click()

    # ------------------------------------------------------------ включатели

    def _switches(self, section: str, columns: int):
        title, note, items = options.SECTIONS[section]
        box, grid = frame("panel"), QGridLayout()
        grid.setHorizontalSpacing(28)
        grid.setVerticalSpacing(12)
        for i, (key, text, hint) in enumerate(items):
            cb = QCheckBox(text)
            cb.setChecked(options.on(key))
            cb.toggled.connect(lambda on, k=key: self._switched(k, on))
            self.switches[key] = cb
            cell = vbox(cb, spacing=2)
            if hint:
                h = wrap_label(hint, dim=True)
                h.setContentsMargins(32, 0, 0, 0)
                cell.addWidget(h)
            cell.addStretch(1)
            grid.addLayout(cell, i // columns, i % columns)
        for c in range(columns):
            grid.setColumnStretch(c, 1)
        head = vbox(label(title, h2=True), spacing=2)
        if note:
            head.addWidget(label(note, dim=True))
        box.setLayout(vbox(head, grid, spacing=12, margins=(18, 14, 18, 16)))
        return box

    def _switched(self, key, on):
        options.set_on(key, on)
        self.state.options_changed.emit()

    def show_all(self):
        for section in ("menu", "home", "client"):
            for key, _t, _h in options.SECTIONS[section][2]:
                self.switches[key].setChecked(True)

    # ------------------------------------------------------------ ID-карты

    def _start_values(self):
        d = options.scan_defaults()
        self.f_filter = NoWheelComboBox()
        for mode, text, _tip in scan.FILTERS:
            self.f_filter.addItem(text, mode)
        self.f_filter.setCurrentIndex(max(0, self.f_filter.findData(d["filter"])))
        self.f_filter.setFixedWidth(200)
        self.f_filter.currentIndexChanged.connect(lambda _i: options.set_scan_default("filter", self.f_filter.currentData()))

        def slider(key, top, text):
            s, t = QSlider(Qt.Horizontal), label("", dim=True)
            s.setRange(0, top)
            s.setFixedWidth(240)
            s.valueChanged.connect(lambda v: (t.setText(text.format(v)), options.set_scan_default(key, v)))
            s.setValue(d[key])
            t.setText(text.format(d[key]))
            return vbox(t, s, spacing=6)
        rounded = QCheckBox("Скруглять углы")
        rounded.setChecked(d["rounded"])
        rounded.toggled.connect(lambda on: options.set_scan_default("rounded", on))
        box = frame("panel")
        box.setLayout(vbox(
            vbox(label("С чего начинать новый скан", h2=True),
                 label("Для новых фото. У готовых сканов остаются свои значения.", dim=True), spacing=2),
            hbox(vbox(label("Стиль скана", dim=True), self.f_filter, spacing=6), slider("strength", 100, "Сила: {}"),
                 slider("margin", 30, "Поля на листе А4: {} мм"), vbox(label(" ", dim=True), rounded, spacing=6), None, spacing=28),
            spacing=12, margins=(18, 14, 18, 16)))
        return box

    def _samples(self):
        box = frame("panel")
        box.setLayout(vbox(
            label("Образцы для настройки обрезки", h2=True),
            wrap_label("Программа возьмет фото ID всех клиентов и закроет на них все данные: имя, номер, лицо, адрес, "
                       "печать. Останутся только край карты и стол рядом. Вы просмотрите каждое фото, лишние "
                       "уберете и сохраните ZIP. Сама программа никуда ничего не отправляет.", dim=True),
            hbox(button("Подготовить образцы…", primary=True, on_click=self.prepare_samples), None),
            spacing=10, margins=(18, 14, 18, 16)))
        return box

    def prepare_samples(self):
        from .samples_dialog import SamplesDialog
        SamplesDialog(self.state, self).exec()

    # ------------------------------------------------------------ папки

    def _inbox(self):
        """Общая папка, откуда «Забрать документы» в карточке клиента берет файлы."""
        from .state import inbox_folder
        self.inbox_label = label(inbox_folder() or "не выбрана", mono=True)
        self.inbox_label.setMinimumWidth(10)
        box = frame("panel")
        box.setLayout(hbox(vbox(label("Общая папка документов", h2=True),
                                wrap_label("Кнопка «Забрать» в карточке клиента забирает отсюда все файлы "
                                           "(перемещает, не копирует) и проверяет договор — тот ли это клиент.", dim=True),
                                self.inbox_label, spacing=4),
                           button("Выбрать папку…", on_click=self.choose_inbox), spacing=14, margins=(18, 14, 18, 16)))
        box.layout().setStretch(0, 1)
        return box

    def choose_inbox(self):
        from .state import inbox_folder, set_inbox_folder
        path = QFileDialog.getExistingDirectory(self, "Общая папка документов", inbox_folder())
        if path:
            set_inbox_folder(path)
            self.inbox_label.setText(path)

    def _sync(self):
        """Синхронизация между компьютерами через общую папку на сервере (только локальная сеть)."""
        from .. import config
        from .state import computer_label, sync_auto, sync_folder
        self.sync_path = QLineEdit(sync_folder())
        self.sync_path.setPlaceholderText("\\\\SERVER\\E9pay — общая папка на сервере")
        self.sync_name = QLineEdit(computer_label() or config.computer_name())
        self.sync_name.setToolTip("Как этот компьютер называется в синхронизации (видно, кто что изменил)")
        self.sync_auto = QCheckBox("При запуске и каждые 30 минут")
        self.sync_auto.setChecked(sync_auto())
        self.sync_info = label("", muted=True)
        self.sync_info.setMinimumWidth(10)
        box = frame("panel")
        box.setLayout(vbox(
            label("Синхронизация между компьютерами", h2=True),
            wrap_label("Общая папка на сервере — по ней компьютеры обмениваются клиентами, документами и моделью OCR "
                       "(только локальная сеть). Удаление — только на своем компьютере.", dim=True),
            hbox(self.sync_path, button("Выбрать…", on_click=self.choose_sync), spacing=8),
            hbox(vbox(label("Имя этого компьютера", dim=True), self.sync_name, spacing=4),
                 vbox(label("Автообновление", dim=True), self.sync_auto, spacing=4), spacing=20),
            hbox(self.sync_info, None, button("Сохранить", on_click=self.save_sync),
                 button("⟳ Синхронизировать сейчас", primary=True, on_click=self.sync_now), spacing=10),
            spacing=10, margins=(18, 14, 18, 16)))
        return box

    def _sync_info(self):
        from .. import sync
        last = self.state.db.meta("sync_last_local", "")
        pcs = sync.computers(self.state.db)
        self.sync_info.setText((f"Последняя синхронизация: {last}" if last else "Еще не синхронизировано")
                               + (f" · компьютеры: {', '.join(pcs)}" if pcs else ""))

    def choose_sync(self):
        path = QFileDialog.getExistingDirectory(self, "Общая папка на сервере", self.sync_path.text())
        if path:
            self.sync_path.setText(path)
            self.save_sync()

    def save_sync(self):
        from .. import config
        from .state import save_sync_settings
        save_sync_settings(self.sync_path.text().strip(), self.sync_name.text().strip(), self.sync_auto.isChecked())
        self.state.db.computer = config.computer_name()
        self.state.busy_changed.emit("Настройки синхронизации сохранены")

    def sync_now(self):
        self.save_sync()
        self.state.sync_requested.emit(True)
