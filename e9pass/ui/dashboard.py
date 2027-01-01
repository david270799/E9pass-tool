"""Шаг 1: дашборд периода — архивы, счетчики, карточки клиентов, экспорт реестра."""

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QLabel, QFileDialog, QFrame, QGridLayout, QLineEdit, QMessageBox,
                               QProgressBar, QScrollArea, QWidget)

from .. import services
from ..archive import ARCHIVE_EXTENSIONS
from ..db import BUILTIN_A4, BUILTIN_BACK, BUILTIN_BANK, BUILTIN_FRONT
from . import options, theme
from .widgets import (MONTHS_RU, STAGE_COLOR, DropZone, FlowLayout, NoWheelComboBox, StageButton, button, chip, clear_layout, frame,
                      hbox, label, run_task, stat_tile, vbox, wrap_label)


def local_date(utc_text: str, with_time: bool = False) -> str:
    """created_at из SQLite (UTC) -> местная дата."""
    from datetime import datetime, timezone
    try:
        dt = datetime.strptime(utc_text[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone()
    except (TypeError, ValueError):
        return utc_text or "—"
    return dt.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")


CARD_MIME = "application/x-e9pay-client"  # перетаскивание карточки на другое место
FLAG_RED = "#E5484D"    # плохое качество фото
FLAG_ORANGE = "#F59E0B"  # не зарегистрирован (уголок «!»)


class ClientCard(QFrame):
    def __init__(self, state, client, docs, rule_names, selected=False, on_select=None, copies=(), where=None,
                 selecting=None, on_drop=None):
        super().__init__()
        self.state, self.client_id = state, client.id
        self.on_drop = on_drop          # перетащили другую карточку на эту — встать на ее место
        self._press = None
        self._dragged = False
        self.setAcceptDrops(on_drop is not None)
        self.selecting = selecting or (lambda: False)  # идет выбор галочками — нажатие выбирает, а не открывает
        self.setProperty("card", True)
        self.flags = (bool(client.bad_photo), bool(client.not_registered))
        self.corner = None
        if client.not_registered:  # не зарегистрирован — оранжевый уголок «!» справа сверху
            self.corner = QLabel("!", self)
            self.corner.setAlignment(Qt.AlignCenter)
            self.corner.setFixedSize(26, 24)
            self.corner.setToolTip("Не зарегистрирован")
            self.corner.setStyleSheet(f"background:{FLAG_ORANGE};color:#121212;font-weight:900;font-size:14px;"
                                      "border-top-right-radius:14px;border-bottom-left-radius:10px;")
        self.setCursor(Qt.PointingHandCursor)
        name = label(client.full_name or "(без имени)")
        name.setStyleSheet("font-weight:700;font-size:15px;")
        rm = button("✕", flat=True, on_click=self.delete)
        rm.setFixedSize(28, 28)
        rm.setToolTip("Удалить клиента со всеми данными")
        rm.setStyleSheet(f"QPushButton{{color:{theme.DIM};font-size:14px;min-height:0;padding:0;}}"
                         f"QPushButton:hover{{color:{theme.ACCENT};}}")
        self.check = QCheckBox()
        self.check.setChecked(selected)
        self.check.setToolTip("Отметить — для передачи коллеге")
        if on_select:
            self.check.toggled.connect(lambda v: on_select(client.id, v))
        self.check.toggled.connect(self._mark_selected)
        self._frame(selected)
        warn_icon = QLabel("⚠")
        warn_icon.setStyleSheet(f"color:{theme.ACCENT};font-size:16px;")
        warn_icon.setCursor(Qt.WhatsThisCursor)
        warn_icon.setToolTip("Проверьте:\n• " + "\n• ".join(client.warnings) if client.warnings else "")
        # скрываем, а не setVisible(True): виджет без родителя показался бы маленьким окном
        if not client.warnings:
            warn_icon.hide()
        # синхронизация: 🌐 — клиент есть на всех компьютерах, 🖥 — только на этом
        sync_icon = QLabel("🌐" if where and where[0] == "all" else "🖥")
        sync_icon.setStyleSheet("font-size:15px;")
        sync_icon.setToolTip(where[1] if where else "")
        if where is None:
            sync_icon.hide()
        top = hbox(self.check, sync_icon, name, None, warn_icon, StageButton(client.stage, self.set_stage), rm,
                   spacing=8)
        arc = label(client.arc_number or "—", mono=True)
        arc.setMinimumWidth(arc.sizeHint().width())  # номер ARC всегда целиком
        # гражданство и дату рождения на карточке не показываем — дата видна по номеру ARC
        contact = " · ".join(x for x in (client.phone, client.email) if x)
        info = label(contact, muted=True)
        info.setMinimumWidth(10)
        addr = label(client.registered_address or "Адрес не распознан")
        addr.setStyleSheet(f"font-size:12.5px;color:{theme.MUTED if client.registered_address else theme.ACCENT};")
        addr.setMinimumWidth(10)
        self.setMinimumWidth(10)
        name.setMinimumWidth(10)
        types = {d.doc_type for d in docs}
        chips = FlowLayout(6)
        for code, text in ((BUILTIN_FRONT, "ID лицо"), (BUILTIN_BACK, "ID оборот"), (BUILTIN_BANK, "통장")):
            if code == BUILTIN_BANK and code not in types:
                text = "통장 · не обязателен"
            ch = chip(text, "ok" if code in types else "missing")
            ch.setToolTip(f"{text}: {'есть' if code in types else 'нет — не было в архиве'}")
            chips.addWidget(ch)
        extra = [rule_names.get(t, t) for t in types
                 if t and t not in (BUILTIN_FRONT, BUILTIN_BACK, BUILTIN_BANK, BUILTIN_A4)]
        for t in sorted(extra)[:3]:
            ch = chip(t)
            ch.setToolTip(f"Документ «{t}» добавлен")
            chips.addWidget(ch)
        if any(d.password_status == "locked" for d in docs):
            chips.addWidget(chip("PDF с паролем", "warn"))
        if client.master_pdf:
            ch = chip("Master-PDF собран")
            ch.setToolTip("Все документы клиента уже склеены в один PDF по очереди из «Типов документов»")
            chips.addWidget(ch)
        if client.printed:
            chips.addWidget(chip("напечатан"))
        if copies:  # тот же ARC в другом месяце: импорт телефонов / правки могли уйти туда
            ch = chip("⚠ копия в " + ", ".join(copies), "warn")
            ch.setToolTip("Клиент с этим же номером ARC есть еще в месяце: " + ", ".join(copies)
                          + ".\nЛишнюю запись можно удалить (✕) или перенести (галочка → «Перенести в месяц»).")
            chips.addWidget(ch)
        added = label(f"добавлен {local_date(client.created_at)}", dim=True)
        added.setToolTip(f"Дата добавления в программу: {local_date(client.created_at, with_time=True)}")
        # справа отступ больше, если есть уголок «!» — он не закрывает ✕
        lay = vbox(top, hbox(arc, info, None, spacing=14), addr, added, chips, spacing=6,
                   margins=(16, 14, 30 if client.not_registered else 16, 14))
        if client.warnings:
            self.setToolTip("Проверьте: " + "; ".join(client.warnings))
        self.setLayout(lay)

    def _mark_selected(self, on: bool):
        self._frame(on)

    def _frame(self, selected: bool):
        """Рамка: выбран — желтая (важнее всего), плохое фото — красная.
        «Не зарегистрирован» — оранжевый уголок «!» справа сверху (см. resizeEvent)."""
        bad, _not_reg = self.flags
        color = theme.ACCENT if selected else (FLAG_RED if bad else "")
        self.setStyleSheet(f"QFrame[card='true']{{border:2px solid {color};}}" if color else "")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.corner is not None:
            self.corner.move(self.width() - self.corner.width(), 0)
            self.corner.raise_()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press, self._dragged = e.position().toPoint(), False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        # зажал карточку и потянул — перетаскивание на другое место в списке
        if (self._press is None or not (e.buttons() & Qt.LeftButton) or self.on_drop is None
                or (e.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance()):
            return
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QDrag
        self._dragged, self._press = True, None
        mime = QMimeData()
        mime.setData(CARD_MIME, str(self.client_id).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = self.grab()
        drag.setPixmap(pm.scaledToWidth(min(pm.width(), 320), Qt.SmoothTransformation))
        drag.setHotSpot(e.position().toPoint() * (min(pm.width(), 320) / max(pm.width(), 1)))
        drag.exec(Qt.MoveAction)

    def _drag_id(self, e):
        if not e.mimeData().hasFormat(CARD_MIME):
            return None
        cid = int(bytes(e.mimeData().data(CARD_MIME)).decode())
        return cid if cid != self.client_id else None

    def dragEnterEvent(self, e):
        if self._drag_id(e) is not None:
            e.acceptProposedAction()
            self.setStyleSheet(f"QFrame[card='true']{{border:2px dashed {theme.ACCENT};}}")

    def dragLeaveEvent(self, e):
        self._frame(self.check.isChecked())

    def dropEvent(self, e):
        cid = self._drag_id(e)
        self._frame(self.check.isChecked())
        if cid is not None:
            e.acceptProposedAction()
            self.on_drop(cid, self.client_id)

    def mouseReleaseEvent(self, e):
        if self._dragged:  # это было перетаскивание, а не нажатие
            self._dragged = False
            return
        if self.selecting():
            self.check.toggle()  # выбор начат: нажатие по карточке отмечает / снимает, а не открывает
            return
        self.state.open_client.emit(self.client_id)

    def set_stage(self, stage):
        self.state.db.update_client(self.client_id, stage=stage)
        self.state.data_changed.emit()

    def delete(self):
        from .client import confirm_delete_client
        c = self.state.db.client(self.client_id)
        if c and confirm_delete_client(self, c):
            services.delete_client_everything(self.state.db, c.id)
            self.state.data_changed.emit()


class DashboardPage(QWidget):
    def __init__(self, state):
        super().__init__()
        self.setObjectName("Page")
        self.state = state
        self.filter = "all"

        self.month_label = label("", h1=True)
        self.period_label = label("", mono=True)
        self.period_label.setStyleSheet("font-weight:800;font-size:16px;padding:0 6px;")
        prev_b = button("‹", flat=True, on_click=lambda: self._shift(-1))
        next_b = button("›", flat=True, on_click=lambda: self._shift(1))
        prev_b.setToolTip("Предыдущий месяц")
        next_b.setToolTip("Следующий месяц")
        switcher = QFrame()
        switcher.setObjectName("Switcher")
        switcher.setStyleSheet(f"QFrame#Switcher{{border:1px solid {theme.TEXT};border-radius:12px;}}")
        switcher.setLayout(hbox(prev_b, self.period_label, next_b, spacing=0, margins=(4, 2, 4, 2)))

        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по ФИО или ARC")
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(self.refresh)
        self.sync_b = button("⟳ Обновить", on_click=lambda: self.state.sync_requested.emit(True))
        self.sync_b.setToolTip("Синхронизировать с другими компьютерами через общую папку (Настройки)")
        self.sync_label = label("", dim=True)
        self.sync_label.setMinimumWidth(10)  # длинный итог не раздвигает шапку (полный текст — в подсказке)
        state.sync_status.connect(lambda t: (self.sync_label.setText(t), self.sync_label.setToolTip(t)))
        self.export_b = export_b = button("Экспорт реестра", primary=True, on_click=self.export_registry)
        export_b.setToolTip("Excel: ФИО, ARC, дата рождения, гражданство, адрес, телефон, e-mail (без банка).\n"
                            "Только отмеченные галочкой клиенты; если не отмечен никто — все клиенты месяца.")
        new_b = button("＋ Новый клиент", on_click=self.new_client)
        new_b.setToolTip("Карточка без архива: потом перетащите в нее фото лица и оборота ID и 통장 — "
                         "программа распознает их как при приемке архива")
        self.import_b = import_b = button("Импорт реестра", on_click=self.import_registry)
        import_b.setToolTip("Загрузить Excel реестра обратно: телефоны, e-mail и исправленные адреса — "
                            "программа сама найдет клиентов по ARC или ФИО")

        drop = DropZone("Перетащите архивы .zip / .rar", "в любое место окна или нажмите здесь · один архив = один клиент",
                        ARCHIVE_EXTENSIONS, "Архивы (*.zip *.rar)")
        drop.files_dropped.connect(self.state.archives_dropped.emit)
        self.t_clients = stat_tile("0", "клиентов в периоде")
        self.t_received = stat_tile("0", "получено")
        self.t_progress = stat_tile("0", "в процессе")
        self.t_collected = stat_tile("0", "собрано")
        self.t_done = stat_tile("0", "готово")
        for t, stage in ((self.t_received, "received"), (self.t_progress, "progress"),
                         (self.t_collected, "collected"), (self.t_done, "done")):
            t.value_label.setStyleSheet(f"font-size:28px;font-weight:800;color:{STAGE_COLOR[stage]};")
        tiles = QGridLayout()
        tiles.setSpacing(14)
        tiles.addWidget(drop, 0, 0)
        for i, t in enumerate((self.t_clients, self.t_received, self.t_progress, self.t_collected, self.t_done), start=1):
            tiles.addWidget(t, 0, i)
        tiles.setColumnStretch(0, 3)
        self.tiles = tiles

        # полоса прогресса приемки
        self.import_bar = frame("panel")
        self.import_text = label("", muted=True)
        self.import_progress = QProgressBar()
        self.import_progress.setTextVisible(False)
        open_intake = button("Открыть приемку →", flat=True, on_click=lambda: self.state.navigate.emit("intake"))
        open_intake.setStyleSheet(f"color:{theme.ACCENT};font-weight:700;")
        t = label("Импорт")
        t.setStyleSheet(f"color:{theme.ACCENT};font-weight:700;")
        self.import_bar.setLayout(hbox(t, self.import_text, self.import_progress, open_intake, spacing=14,
                                       margins=(16, 8, 16, 8)))
        self.import_bar.hide()

        self.filter_group = QButtonGroup(self)
        self.filter_buttons = {}
        filters = hbox(spacing=8)
        for key in ("all", "received", "progress", "collected", "done", "warn"):
            b = button("", chip=True)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self._set_filter(k))
            self.filter_group.addButton(b)
            self.filter_buttons[key] = b
            filters.addWidget(b)
        self.filter_buttons["all"].setChecked(True)
        filters.addStretch(1)
        # фильтр по документу: есть он у клиента или нет (вместе с этапом и поиском)
        self.doc_combo = NoWheelComboBox()
        self.doc_combo.setMinimumWidth(210)
        self.doc_combo.currentIndexChanged.connect(self._doc_chosen)
        self.doc_group, self.doc_buttons = QButtonGroup(self), {}
        doc_lay = hbox(label("Документ", dim=True), self.doc_combo, spacing=8)
        for key in ("yes", "no"):
            b = button("", chip=True)
            b.setCheckable(True)
            b.clicked.connect(self.refresh)
            self.doc_group.addButton(b)
            self.doc_buttons[key] = b
            doc_lay.addWidget(b)
        self.doc_buttons["no"].setChecked(True)
        self.doc_reset = button("Сбросить", flat=True, on_click=lambda: self.doc_combo.setCurrentIndex(0))
        doc_lay.addWidget(self.doc_reset)
        doc_lay.addStretch(1)
        self.doc_row = QWidget()
        self.doc_row.setLayout(doc_lay)
        # выбор клиентов и передача коллеге
        self.selected = set()
        self.sel_label = label("", muted=True)
        self.btn_select_all = button("Выбрать всех", chip=True, on_click=self.select_all)
        self.btn_clear = button("Снять", chip=True, on_click=self.clear_selection)
        self.btn_move = button("Перенести в месяц…", chip=True, on_click=self.move_clients)
        self.btn_move.setToolTip("Отмеченных клиентов — в другой месяц (например, не успели закончить в этом): "
                                 "вместе с документами и Master-PDF")
        self.btn_send = button("Передать клиентов…", chip=True, on_click=self.send_clients)
        self.btn_send.setToolTip("Сохранить отмеченных клиентов в файл .e9pay для другого сотрудника")
        self.btn_receive = button("Принять клиентов…", chip=True, on_click=self.receive_clients)
        self.btn_receive.setToolTip("Открыть файл .e9pay от коллеги (или перетащите его в окно)")
        for wdg in (self.sel_label, self.btn_select_all, self.btn_move, self.btn_clear):
            filters.addWidget(wdg)

        self.grid = QGridLayout()
        self.grid.setSpacing(14)
        self.grid.setAlignment(Qt.AlignTop)
        grid_host = QWidget()
        grid_host.setLayout(self.grid)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(grid_host)
        self.empty = label("В этом месяце пока нет клиентов. Перетащите архивы в зону выше.", muted=True)
        self.empty.setAlignment(Qt.AlignCenter)

        self.zip_b = zip_all = button("Экспорт в ZIP (все клиенты)", on_click=self.export_zip_all)
        zip_all.setToolTip("ZIP по каждому клиенту: только отмеченные галочкой, если не отмечен никто — все")
        # передача коллеге — внизу: строка фильтров с этапами иначе не помещается
        footer = hbox(self.btn_send, self.btn_receive, None, zip_all)

        # строка синхронизации — под названием месяца, чтобы шапка не стала шире
        root = vbox(hbox(switcher, vbox(self.month_label, self.sync_label, spacing=0), None, self.sync_b, self.search,
                         new_b, import_b, export_b, spacing=14),
                    tiles, self.import_bar, filters, self.doc_row, self.empty, scroll, footer,
                    spacing=16, margins=(32, 24, 32, 20))
        self.setLayout(root)
        state.period_changed.connect(lambda _: (self.selected.clear(), self.refresh()))
        state.data_changed.connect(self.refresh)
        state.options_changed.connect(self.apply_options)
        self.apply_options()
        self.refresh()

    def apply_options(self):
        """Что убрано в «Настройках»."""
        show = options.on("home_tiles")
        for i, t in enumerate((self.t_clients, self.t_received, self.t_progress, self.t_collected, self.t_done), start=1):
            t.setVisible(show)
            self.tiles.setColumnStretch(i, 2 if show else 0)
        self.tiles.setHorizontalSpacing(14 if show else 0)
        self.import_b.setVisible(options.on("home_import"))
        self.doc_row.setVisible(options.on("home_docs"))
        if not options.on("home_docs"):
            self.doc_combo.setCurrentIndex(0)
        for b in (self.btn_send, self.btn_receive):
            b.setVisible(options.on("home_transfer"))

    # ------------------------------------------------------------ выбор и передача

    def _toggle(self, client_id, value):
        (self.selected.add if value else self.selected.discard)(client_id)
        self._update_selection()

    def _update_selection(self):
        ids = {c.id for c in self.state.db.clients(self.state.period)}
        self.selected &= ids
        n = len(self.selected)
        self.sel_label.setText(f"Отмечено: {n}" if n else "")
        self.export_b.setText(f"Экспорт реестра ({n} отмечено)" if n else "Экспорт реестра")
        self.zip_b.setText(f"Экспорт в ZIP ({n} отмечено)" if n else "Экспорт в ZIP (все клиенты)")
        self.btn_clear.setVisible(bool(n))
        self.btn_move.setVisible(bool(n))
        self.btn_move.setText(f"Перенести в месяц ({n})…" if n else "Перенести в месяц…")
        self.btn_send.setEnabled(bool(n))
        self.btn_send.setText(f"Передать клиентов ({n})…" if n else "Передать клиентов…")
        self.btn_send.setProperty("primary", bool(n))
        self.btn_send.style().unpolish(self.btn_send)
        self.btn_send.style().polish(self.btn_send)

    def select_all(self):
        self.selected = {c.id for c in self.state.db.clients(self.state.period)}
        self.refresh()

    def move_clients(self):
        ids = [c.id for c in self.state.db.clients(self.state.period) if c.id in self.selected]
        if not ids:
            return
        target = choose_month(self, self.state.period, len(ids))
        if not target:
            return
        res = services.move_clients(self.state.db, ids, target)
        self.selected.clear()
        self.state.data_changed.emit()
        y, m = target.split("-")
        title = f"{MONTHS_RU[int(m) - 1]} {y}"
        msg = f"Перенесено в {title}: {len(res.moved)}"
        if res.failed:
            msg += "\n\nНе перенесены (остались в этом месяце):\n• " + "\n• ".join(res.failed)
        box = QMessageBox(self)
        box.setWindowTitle("Перенос клиентов")
        box.setText(msg)
        go = box.addButton(f"Открыть {title}", QMessageBox.AcceptRole) if res.moved else None
        box.addButton("OK", QMessageBox.RejectRole)
        box.exec()
        if go is not None and box.clickedButton() == go:
            self.state.set_period(target)

    def move_card(self, moved_id: int, target_id: int):
        """Карточку перетащили на другую: она встает на ее место, остальные сдвигаются."""
        order = [c.id for c in self.state.db.clients(self.state.period)]
        if moved_id not in order or target_id not in order:
            return
        target_pos = order.index(target_id)
        order.remove(moved_id)
        order.insert(target_pos, moved_id)
        self.state.db.set_order(order)
        self.refresh()

    def clear_selection(self):
        self.selected.clear()
        self.refresh()

    def send_clients(self):
        from .transfer_dialogs import export_clients_flow
        ids = [c.id for c in self.state.db.clients(self.state.period) if c.id in self.selected]
        export_clients_flow(self, self.state, ids)

    def receive_clients(self):
        from .transfer_dialogs import choose_and_import
        choose_and_import(self, self.state)

    def _shift(self, months):
        from .state import shift_period
        self.state.set_period(shift_period(self.state.period, months))

    @staticmethod
    def _where(c, presence, pcs):
        """Значок синхронизации: ('all' | 'local', подсказка) или None, если синхронизация выключена."""
        if not pcs:
            return None
        has = presence.get(c.uid, []) if c.uid else []
        if len(pcs) > 1 and set(pcs) <= set(has):
            return "all", "Есть у всех: " + ", ".join(sorted(has))
        if not has:
            return "local", "Только у тебя — появится у других после «Обновить»"
        return "local", "Только у тебя (у других удален или еще не получен) · есть на: " + ", ".join(sorted(has))

    def _by_document(self, clients):
        """Оставить клиентов, у которых выбранный документ есть (или которым его не хватает)."""
        rules = [(r.doc_name, r.code) for r in self.state.db.rules()]
        have = [(self.doc_combo.itemText(i), self.doc_combo.itemData(i)) for i in range(1, self.doc_combo.count())]
        if rules != have:                        # типы документов поменяли в «Типах документов»
            chosen = self.doc_combo.currentData()
            self.doc_combo.blockSignals(True)
            self.doc_combo.clear()
            self.doc_combo.addItem("Любой", "")
            for name, code in rules:
                self.doc_combo.addItem(name, code)
            self.doc_combo.setCurrentIndex(max(0, self.doc_combo.findData(chosen)))
            self.doc_combo.blockSignals(False)
        code = self.doc_combo.currentData()
        for w in (*self.doc_buttons.values(), self.doc_reset):
            w.setVisible(bool(code))
        if not code:
            return clients
        with_doc = {c.id for c in clients if any(d.doc_type == code and d.path.exists() for d in self.state.db.documents(c.id))}
        self.doc_buttons["yes"].setText(f"Есть · {len(with_doc)}")
        self.doc_buttons["no"].setText(f"Нет · {len(clients) - len(with_doc)}")
        want = self.doc_buttons["yes"].isChecked()
        return [c for c in clients if (c.id in with_doc) == want]

    def _doc_chosen(self, _i):
        self.refresh()

    def _set_filter(self, key):
        self.filter = key
        self.refresh()

    def set_import_status(self, text: str, done: int, total: int):
        self.import_bar.setVisible(bool(text))
        self.import_text.setText(text)
        self.import_progress.setMaximum(max(total, 1))
        self.import_progress.setValue(done)

    def refresh(self):
        p = self.state.period
        y, m = p.split("-")
        self.month_label.setText(f"{MONTHS_RU[int(m) - 1]} {y}")
        self.period_label.setText(p)
        db = self.state.db
        clients = db.clients(p)
        groups = {"all": clients, "warn": [c for c in clients if c.warnings or c.bad_photo or c.not_registered]}
        for stage in ("received", "progress", "collected", "done"):
            groups[stage] = [c for c in clients if c.stage == stage]
        self.t_clients.value_label.setText(str(len(clients)))
        self.t_received.value_label.setText(str(len(groups["received"])))
        self.t_progress.value_label.setText(str(len(groups["progress"])))
        self.t_collected.value_label.setText(str(len(groups["collected"])))
        self.t_done.value_label.setText(str(len(groups["done"])))
        for key, text in (("all", "Все"), ("received", "Получен"), ("progress", "В процессе"),
                          ("collected", "Собрано"), ("done", "Готово"),
                          ("warn", "⚠ Замечания")):
            self.filter_buttons[key].setText(f"{text} · {len(groups[key])}")
        shown = groups.get(self.filter, clients)
        q = self.search.text().strip().lower()
        if q:
            shown = [c for c in shown if q in c.full_name.lower() or q in c.arc_number]
        shown = self._by_document(shown)
        self.state.shown_clients = [c.id for c in shown]
        clear_layout(self.grid)
        names = db.rule_names()
        from .. import sync
        from .state import sync_folder
        syncing_on = bool(sync_folder())
        presence, pcs = (sync.presence(db), sync.computers(db)) if syncing_on else ({}, [])
        self.sync_b.setVisible(syncing_on)
        if syncing_on and not self.sync_label.text():
            last = db.meta("sync_last_local", "")
            self.sync_label.setText(f"🌐 синхронизировано {last}" if last else "еще не синхронизировано")
        arc_periods = {}
        for x in db.all_clients():
            digits = re.sub(r"\D", "", x.arc_number or "")
            if len(digits) == 13:
                arc_periods.setdefault(digits, set()).add(x.batch_period)
        for i, c in enumerate(shown):
            copies = sorted(arc_periods.get(re.sub(r"\D", "", c.arc_number or ""), set()) - {p})
            self.grid.addWidget(ClientCard(self.state, c, db.documents(c.id), names, c.id in self.selected,
                                           self._toggle, copies, self._where(c, presence, pcs),
                                           selecting=lambda: bool(self.selected), on_drop=self.move_card),
                                i // 3, i % 3)
        for col in range(3):
            self.grid.setColumnStretch(col, 1)
        self.empty.setText("В этом месяце пока нет клиентов. Перетащите архивы в зону выше." if not clients else
                           "С такими условиями клиентов нет.")
        self.empty.setVisible(not shown)
        self._update_selection()

    # ------------------------------------------------------------ экспорт

    def export_registry(self):
        clients = self.state.db.clients(self.state.period)
        if self.selected:  # только отмеченные галочкой
            clients = [c for c in clients if c.id in self.selected]
        if not clients:
            QMessageBox.information(self, "Нет данных", "В этом месяце нет клиентов.")
            return
        from datetime import datetime
        # дата и время в имени: каждый экспорт — новый файл, прежний не перезаписывается
        name = f"REESTR_{self.state.period}_{datetime.now():%Y-%m-%d_%H-%M}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Куда сохранить реестр", name, "Excel (*.xlsx)")
        if not path:
            return
        try:
            services.export_registry(clients, Path(path))
        except PermissionError:
            QMessageBox.warning(self, "Ошибка", "Файл открыт в Excel. Закройте его и повторите.")
            return
        QMessageBox.information(self, "Готово", f"Реестр сохранен:\n{path}\n\nКлиентов в реестре: {len(clients)}")

    def new_client(self):
        cid = services.create_manual_client(self.state.db, self.state.period)
        self.state.data_changed.emit()
        self.state.open_client.emit(cid)

    def import_registry(self):
        path, _ = QFileDialog.getOpenFileName(self, "Excel с телефонами и e-mail", "", "Excel (*.xlsx *.xlsm)")
        if not path:
            return
        try:
            res = services.import_registry_contacts(self.state.db, Path(path), period=self.state.period)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Ошибка", f"Не удалось прочитать файл: {e}")
            return
        self.state.data_changed.emit()
        msg = (f"Строк с данными: {res.rows}\nОбновлено клиентов: {len(res.updated)}"
               f"\nИз них с новым адресом: {res.addresses_changed}")
        if res.unmatched:
            msg += "\n\nНе найдены (проверьте ARC или ФИО):\n• " + "\n• ".join(res.unmatched[:30])
        QMessageBox.information(self, "Импорт реестра", msg)

    def export_zip_all(self):
        clients = self.state.db.clients(self.state.period)
        if self.selected:  # только отмеченные галочкой
            clients = [c for c in clients if c.id in self.selected]
        if not clients:
            return
        folder = QFileDialog.getExistingDirectory(self, "Куда сохранить ZIP-архивы")
        if not folder:
            return
        db = self.state.db

        def job(progress):
            out = []
            for i, c in enumerate(clients, start=1):
                progress(f"ZIP {i}/{len(clients)}: {c.full_name}")
                out.append(services.export_client_zip(db, c.id, Path(folder)))
                services.mark_done(db, [c.id])
            return out

        self.state.busy_changed.emit("Экспорт ZIP…")
        run_task(job, on_progress=self.state.busy_changed.emit,
                 on_done=lambda res: (self.state.busy_changed.emit(""), self.state.data_changed.emit(),
                                      QMessageBox.information(self, "Готово",
                                                              f"Создано архивов: {len(res)}\n{folder}")),
                 on_fail=lambda err: (self.state.busy_changed.emit(""),
                                      QMessageBox.warning(self, "Ошибка", err)))


def choose_month(parent, current: str, count: int) -> str:
    """Окно выбора месяца для переноса: по умолчанию — следующий за текущим."""
    from PySide6.QtWidgets import QComboBox, QDialog

    from .state import shift_period

    dlg = QDialog(parent)
    dlg.setWindowTitle("Перенести в месяц")
    combo = QComboBox()
    for k in range(-12, 13):
        p = shift_period(current, k)
        if p == current:
            continue
        y, m = p.split("-")
        combo.addItem(f"{MONTHS_RU[int(m) - 1]} {y}   ({p})", p)
    combo.setCurrentIndex(combo.findData(shift_period(current, 1)))
    ok = button("Перенести", primary=True, on_click=dlg.accept)
    cancel = button("Отмена", on_click=dlg.reject)
    y, m = current.split("-")
    dlg.setLayout(vbox(label(f"Клиентов: {count} · сейчас в месяце {MONTHS_RU[int(m) - 1]} {y}", h2=True),
                       label("Куда перенести:", muted=True), combo,
                       wrap_label("Папки клиентов с документами и Master-PDF переедут в выбранный месяц. "
                                  "Этапы и отметки сохранятся.", dim=True),
                       hbox(None, cancel, ok), spacing=10, margins=(20, 18, 20, 16)))
    dlg.setMinimumWidth(440)
    return combo.currentData() if dlg.exec() == QDialog.Accepted else ""
