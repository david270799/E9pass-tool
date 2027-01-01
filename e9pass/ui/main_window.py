"""Главное окно: боковое меню (шаги 1–3, типы документов) и экраны."""

import sys

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication, QButtonGroup, QFrame, QLabel, QMainWindow, QScrollArea, QStackedWidget, QWidget

from .. import config
from ..db import Database
from . import options, theme
from .client import ClientPage
from .contracts_page import ContractsPage
from .dashboard import DashboardPage
from .doctypes import DocTypesPage
from .intake import IntakePage
from .printing import PrintPage
from .reshoot_page import ReshootPage
from .settings_page import SettingsPage
from .training_page import TrainingPage
from .state import AppState
from .widgets import FullDropOverlay, button, hbox, label, vbox, wrap_label


def rounded_logo(size: int) -> QPixmap:
    src = QPixmap(str(config.assets_dir() / "logo.jpg"))
    if src.isNull():
        return QPixmap()
    src = src.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, size * 0.22, size * 0.22)
    p.setClipPath(path)
    p.drawPixmap(0, 0, src)
    p.end()
    return out


class MainWindow(QMainWindow):
    def __init__(self, db: Database):
        super().__init__()
        self.setWindowTitle("E9pay — документы клиентов")
        self.setWindowIcon(QIcon(str(config.assets_dir() / "logo.jpg")))
        self.resize(1440, 900)
        self.state = AppState(db)

        # --- боковое меню
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(248)
        logo = QLabel()
        logo.setPixmap(rounded_logo(44))
        brand_w = QWidget()
        brand = vbox(label("E9pay"), label("документы клиентов", dim=True), spacing=0)
        brand.itemAt(0).widget().setStyleSheet("font-weight:800;font-size:18px;")
        brand_w.setLayout(brand)
        self.nav = QButtonGroup(self)
        self.nav_buttons = {}
        # (ключ, текст, короткая подпись для свернутого меню)
        # карточка клиента открывается с главного экрана — своей вкладки у нее нет
        items = [("dashboard", "1   Импорт и реестр", "1"), ("intake", "      Приемка архивов", "⤓"),
                 ("print", "2   Печать отчетности", "2"),
                 ("reshoot", "◪   Плохие фото ID", "◪"),
                 ("doctypes", "☰   Типы документов", "☰"), ("training", "◎   Обучение OCR", "◎"),
                 ("contracts", "▦   Договоры → Excel", "▦"), ("settings", "⚙   Настройки", "⚙")]
        MORE = ("reshoot", "doctypes", "training", "contracts", "settings")  # в раскрывающемся списке «Ещё»
        self.nav_texts = {}
        nav_lay = vbox(spacing=4)
        for key, text, short in items:
            self.nav_texts[key] = (text, short)
            b = button(text)
            b.setObjectName("NavButton")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.show_page(k))
            self.nav.addButton(b)
            self.nav_buttons[key] = b
            nav_lay.addWidget(b)
            if key in MORE:
                b.setProperty("more", True)
            if key == "print":
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet("background:rgba(255,255,255,0.10);margin:10px 6px;")
                nav_lay.addWidget(line)
                self.more_btn = button("", on_click=lambda: self.set_more_open(not self.more_open))
                self.more_btn.setObjectName("NavButton")
                self.more_btn.setStyleSheet(f"QPushButton#NavButton{{color:{theme.MUTED};}}")
                nav_lay.addWidget(self.more_btn)
        self.more_items = [self.nav_buttons[k] for k in MORE]
        self.busy = wrap_label("", dim=True)
        self.folder_label = wrap_label(f"Офлайн-режим\n{config.data_dir()}", dim=True)
        # «Настройки» — последней строкой, после кнопок ниже
        nav_lay.removeWidget(self.nav_buttons["settings"])
        self.data_btn = button("▤   Данные клиентов", on_click=self.show_client_data)
        self.data_btn.setObjectName("NavButton")
        self.data_btn.setProperty("more", True)
        self.data_btn.setToolTip("Отдельное узкое окно поверх всех окон: ФИО, e-mail, телефон, ID, адрес — "
                                 "нажал на поле, и оно скопировано")
        nav_lay.addWidget(self.data_btn)
        self.more_items.append(self.data_btn)
        self.hometax_btn = button("⊕   Открыть Chrome", on_click=self.open_hometax)
        self.hometax_btn.setObjectName("NavButton")
        self.hometax_btn.setProperty("more", True)
        self.hometax_btn.setToolTip("Chrome с вкладками KICA, RA, Хомтакс и nhis.or.kr. Если открыт клиент — "
                                    "сразу начнет с него")
        nav_lay.addWidget(self.hometax_btn)
        self.more_items.append(self.hometax_btn)
        nav_lay.addWidget(self.nav_buttons["settings"])
        self.client_data = None
        self.ext_btn = button("🧩  Расширение Chrome", flat=True, on_click=self.show_extension)
        self.ext_btn.setStyleSheet(f"QPushButton{{color:{theme.MUTED};text-align:left;}}"
                                   f"QPushButton:hover{{color:{theme.ACCENT};}}")
        self.collapse_btn = button("«  Свернуть меню", flat=True, on_click=self.toggle_sidebar)
        self.collapse_btn.setStyleSheet(f"QPushButton{{color:{theme.DIM};text-align:left;}}"
                                        f"QPushButton:hover{{color:{theme.ACCENT};}}")
        self.side, self.brand_w = side, brand_w
        # на невысоком экране меню прокручивается, а не растягивает окно
        nav_host = QWidget()
        nav_lay.addStretch(1)
        nav_host.setLayout(nav_lay)
        self.nav_scroll = QScrollArea()
        self.nav_scroll.setWidgetResizable(True)
        self.nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav_scroll.setWidget(nav_host)
        self.side_lay = vbox(hbox(logo, brand_w, None, spacing=10, margins=(6, 0, 0, 18)), self.nav_scroll,
                             self.busy, self.folder_label, self.ext_btn, self.collapse_btn, spacing=6,
                             margins=(16, 22, 16, 16))
        side.setLayout(self.side_lay)

        # --- экраны
        self.stack = QStackedWidget()
        self.pages = {
            "dashboard": DashboardPage(self.state),
            "client": ClientPage(self.state),
            "doctypes": DocTypesPage(self.state),
            "print": PrintPage(self.state),
            "training": TrainingPage(self.state),
            "contracts": ContractsPage(self.state),
            "reshoot": ReshootPage(self.state),
            "settings": SettingsPage(self.state),
        }
        self.pages["intake"] = IntakePage(self.state, on_status=self.pages["dashboard"].set_import_status)
        for p in self.pages.values():
            self.stack.addWidget(p)

        root = QWidget()
        root.setLayout(hbox(side, self.stack, spacing=0))
        self.setCentralWidget(root)
        # Перетаскивание файлов в любое место окна
        self.drop_overlay = FullDropOverlay(root, self._drop_target)
        QApplication.instance().installEventFilter(self)

        self.state.navigate.connect(self.show_page)
        self.state.open_client.connect(self.open_client)
        self.state.busy_changed.connect(self.busy.setText)
        self.state.archives_dropped.connect(lambda _files: self.show_page("intake"))
        self.show_page("dashboard")
        from PySide6.QtCore import QSettings, QTimer
        self.settings = QSettings("E9pay", "E9pay")
        self.calendar_timer = QTimer(self)  # раз в минуту: не наступил ли новый месяц
        self.calendar_timer.timeout.connect(self.state.follow_calendar)
        self.calendar_timer.start(60_000)
        self.set_sidebar_collapsed(self.settings.value("sidebar_collapsed", False, type=bool))
        self.set_more_open(self.settings.value("more_open", False, type=bool))
        self.state.options_changed.connect(self.apply_options)
        self.apply_options()
        self.state.data_changed.connect(self.count_reshoot)
        self.count_reshoot()
        # синхронизация с другими компьютерами: при запуске, по кнопке «Обновить» и каждые 30 минут
        self.syncing = False
        self.state.sync_requested.connect(self.run_sync)
        self.state.route_changed.connect(self.on_route_changed, Qt.QueuedConnection)   # сигнал — из чужого потока
        self.sync_timer = QTimer(self)
        self.sync_timer.timeout.connect(lambda: self.run_sync(False))
        self.sync_timer.start(30 * 60_000)
        # сначала договоры с полоской расширения, потом синхронизация — чтобы разошлись уже чистые
        QTimer.singleShot(1500, self.clean_contracts)

    def clean_contracts(self):
        from .. import panel_clean
        from .widgets import run_task

        def done(rep):
            self.state.busy_changed.emit("")
            if rep:
                self.state.data_changed.emit()
                show_clean_result(self, rep)
            self.run_sync(False)
        run_task(panel_clean.clean_saved, self.state.db, on_done=done, on_fail=lambda _err: self.run_sync(False),
                 on_progress=self.state.busy_changed.emit)

    def run_sync(self, manual: bool):
        from pathlib import Path

        from PySide6.QtWidgets import QMessageBox

        from .. import sync
        from .state import sync_auto, sync_folder
        from .widgets import run_task
        folder = sync_folder()
        if self.syncing or (not manual and (not folder or not sync_auto())):
            return
        if not folder:
            if QMessageBox.question(self, "Синхронизация", "Общая папка для синхронизации не выбрана.\n"
                                    "Открыть Настройки?") == QMessageBox.Yes:
                self.open_folders()
            return
        self.syncing = True
        self.state.sync_status.emit("⟳ синхронизация…")

        def done(res):
            self.syncing = False
            from datetime import datetime
            self.state.sync_status.emit(f"🌐 синхронизировано в {datetime.now():%H:%M} · {res.summary()}")
            self.state.busy_changed.emit("")
            self.state.data_changed.emit()
            if manual or res.conflicts or res.errors:
                show_sync_result(self, res)

        def failed(err):
            self.syncing = False
            self.state.sync_status.emit("⚠ синхронизация не удалась — " + err.splitlines()[0][:80])
            self.state.busy_changed.emit("")
            if manual:
                QMessageBox.warning(self, "Синхронизация", err)

        run_task(sync.synchronize, self.state.db, Path(folder), on_done=done, on_fail=failed,
                 on_progress=self.state.busy_changed.emit)

    def open_folders(self):
        self.pages["settings"].open_tab("folders")
        self.show_page("settings")

    # что можно убрать из меню (Настройки → Что показывать)
    def _menu_options(self):
        return {self.nav_buttons["intake"]: "menu_intake", self.nav_buttons["print"]: "menu_print",
                self.nav_buttons["reshoot"]: "menu_reshoot", self.nav_buttons["training"]: "menu_training",
                self.nav_buttons["contracts"]: "menu_contracts", self.data_btn: "menu_data",
                self.hometax_btn: "menu_chrome", self.ext_btn: "menu_extension"}

    def apply_options(self):
        options.apply_to_scan()
        for b, key in self._menu_options().items():
            b.setVisible(options.on(key) and (self.more_open or b not in self.more_items))

    def count_reshoot(self):
        """«Плохие фото ID · 6» — сколько клиентов ждут."""
        n = sum(1 for c in self.state.db.all_clients() if c.bad_photo)
        text = "◪   Плохие фото ID" + (f" · {n}" if n else "")
        self.nav_texts["reshoot"] = (text, "◪")
        b = self.nav_buttons["reshoot"]
        b.setToolTip(text.strip()) if self.sidebar_collapsed else b.setText(text)

    def closeEvent(self, e):
        if self.client_data is not None:  # окно данных и значок закрываются вместе с программой
            self.client_data.bubble.close()
            self.client_data.close()
        super().closeEvent(e)

    def open_hometax(self):
        from .hometax_dialog import open_chrome
        open_chrome(self, self.last_client if self._current_key() == "client" else None)

    def show_client_data(self):
        from .client_data import ClientDataWindow
        if self.client_data is None:
            self.client_data = ClientDataWindow(self.state)
            self.client_data.setStyleSheet(theme.QSS)
            g = self.frameGeometry()
            self.client_data.move(g.right() - self.client_data.width() - 40, g.top() + 80)
        self.client_data.show_window()

    def show_extension(self):
        from .extension_dialog import ExtensionDialog
        ExtensionDialog(getattr(self, "bridge_port", None), self).exec()

    def toggle_sidebar(self):
        self.set_sidebar_collapsed(not self.sidebar_collapsed)
        self.settings.setValue("sidebar_collapsed", self.sidebar_collapsed)

    def set_sidebar_collapsed(self, collapsed: bool):
        """Свернутое меню: узкая полоса с логотипом и короткими подписями (полные — в подсказке)."""
        self.sidebar_collapsed = collapsed
        self.side.setFixedWidth(76 if collapsed else 248)
        self.brand_w.setVisible(not collapsed)
        self.folder_label.setVisible(not collapsed)
        self.busy.setVisible(not collapsed)
        for key, b in self.nav_buttons.items():
            text, short = self.nav_texts[key]
            b.setText(short if collapsed else text)
            b.setToolTip(text.strip() if collapsed else "")
            b.setStyleSheet("text-align:center;padding:10px 0;" if collapsed else "")
        self.collapse_btn.setText("»" if collapsed else "«  Свернуть меню")
        self.ext_btn.setText("🧩" if collapsed else "🧩  Расширение Chrome")
        self.data_btn.setText("▤" if collapsed else "▤   Данные клиентов")
        self.hometax_btn.setText("⊕" if collapsed else "⊕   Открыть Chrome")
        self.hometax_btn.setStyleSheet("text-align:center;padding:10px 0;" if collapsed else "")
        if hasattr(self, "more_open"):
            self.set_more_open(self.more_open)
        self.data_btn.setToolTip("Данные клиентов" if collapsed else self.data_btn.toolTip())
        self.data_btn.setStyleSheet("text-align:center;padding:10px 0;" if collapsed else "")
        self.ext_btn.setToolTip("Расширение Chrome" if collapsed else "")
        self.collapse_btn.setToolTip("Развернуть меню" if collapsed else "")
        self.side_lay.setContentsMargins(*((10, 22, 10, 16) if collapsed else (16, 22, 16, 16)))

    def _drop_target(self):
        """Что принимает текущий экран при перетаскивании: (заголовок, фильтр, обработчик)."""
        from ..archive import ARCHIVE_EXTENSIONS
        from .. import pdf_tools
        key = self._current_key()
        period = self.state.period
        if key in ("dashboard", "intake"):
            return (f"Отпустите, чтобы загрузить архивы в {period}",
                    lambda f: f.suffix.lower() in ARCHIVE_EXTENSIONS | {".e9pay"},
                    self._dropped_on_dashboard)
        if key == "contracts":
            from .. import contracts
            from .. import reconcile
            return ("Отпустите, чтобы прочитать договоры или список Excel",
                    lambda f: f.suffix.lower() in contracts.CONTRACT_EXTENSIONS | reconcile.EXTENSIONS,
                    self.pages["contracts"].add_files)
        if key == "reshoot":
            from ..ocr.ocr_engine import IMAGE_EXTENSIONS
            return ("Отпустите, чтобы разложить новые фото по клиентам",
                    lambda f: f.suffix.lower() in IMAGE_EXTENSIONS, self.pages["reshoot"].add_files)
        if key == "training":
            from .. import training
            return ("Отпустите, чтобы добавить фото карт в учебную базу",
                    lambda f: f.suffix.lower() in training.IMAGE_EXTENSIONS, self.pages["training"].add_files)
        if key == "client" and self.pages["client"].client_id:
            page = self.pages["client"]
            c = page.client()
            if c is None or not page.drop.isEnabled():
                return None
            return (f"Отпустите, чтобы добавить документы: {c.full_name or 'клиент'}",
                    lambda f: pdf_tools.real_extension(f) in pdf_tools.KNOWN_EXTENSIONS,
                    page.add_files)
        return None

    def _dropped_on_dashboard(self, files):
        """Архивы — на приемку, файлы .e9pay — прием клиентов от коллеги."""
        from .transfer_dialogs import import_package_flow
        archives = [f for f in files if f.suffix.lower() != ".e9pay"]
        if archives:
            self.state.archives_dropped.emit(archives)
        for f in files:
            if f.suffix.lower() == ".e9pay":
                import_package_flow(self, self.state, f)

    def eventFilter(self, obj, event):
        # Начало перетаскивания над любым виджетом окна — показываем подсветку на всё окно.
        if event.type() == QEvent.DragEnter and not self.drop_overlay.isVisible():
            if isinstance(obj, QWidget) and obj.window() is self and self.drop_overlay.begin(event.mimeData()):
                event.ignore()
                return True
        return super().eventFilter(obj, event)

    def set_more_open(self, opened: bool):
        """«Ещё»: редко нужные разделы (типы документов, обучение OCR, договоры, данные клиентов)."""
        self.more_open = opened
        self.settings.setValue("more_open", opened)
        for b in self.more_items:
            b.setVisible(opened)
        self.apply_options()
        collapsed = getattr(self, "sidebar_collapsed", False)
        self.more_btn.setText(("▾" if opened else "▸") if collapsed else
                              ("▾   Ещё" if opened else "▸   Ещё"))
        self.more_btn.setToolTip("Плохие фото ID, Типы документов, Договоры → Excel, Данные клиентов, Настройки")
        self.more_btn.setStyleSheet(f"QPushButton#NavButton{{color:{theme.MUTED};"
                                    + ("text-align:center;padding:10px 0;}" if collapsed else "}"))

    def show_page(self, key: str):
        if key == "folders":
            return self.open_folders()
        if key == "client" and not self.pages["client"].client_id:
            first = self.state.db.clients(self.state.period)
            if not first:
                self.nav_buttons.get(self._current_key(), self.nav_buttons["dashboard"]).setChecked(True)
                self.busy.setText("Сначала выберите клиента на дашборде")
                return
            self.pages["client"].open(first[0].id)
        page = self.pages[key]
        if hasattr(page, "refresh") and key in ("client", "print", "doctypes", "dashboard", "training", "reshoot", "contracts"):
            page.refresh()
        self.stack.setCurrentWidget(page)
        # карточка клиента — часть главного экрана: подсвечен «Импорт и реестр»
        self.nav_buttons.get(key, self.nav_buttons["dashboard"]).setChecked(True)
        if key in ("reshoot", "doctypes", "training", "contracts", "settings") and not self.more_open:
            self.set_more_open(True)

    def _current_key(self):
        cur = self.stack.currentWidget()
        return next((k for k, p in self.pages.items() if p is cur), "dashboard")

    def on_route_changed(self):
        self.state.data_changed.emit()
        self.state.busy_changed.emit("Маршрут в Chrome: документы клиента забраны")

    last_client = None                          # для расширения: кого предлагать первым

    def open_client(self, client_id: int):
        self.last_client = client_id
        page = self.pages["client"]
        # стрелки ходят по списку, из которого клиента открыли: он не меняется, пока карточка открыта
        keep = self._current_key() == "client" and client_id in page.order
        page.open(client_id, page.order if keep else self.state.shown_clients)
        self.show_page("client")


INSTANCE_KEY = "E9pay-single-instance"


def single_instance(app):
    """Одна копия программы. Если E9pay уже запущена — просим ее показать окно и возвращаем None.
    Иначе возвращаем сервер, который будет принимать такие просьбы от следующих запусков."""
    import getpass

    from PySide6.QtNetwork import QLocalServer, QLocalSocket

    key = f"{INSTANCE_KEY}-{getpass.getuser()}"
    sock = QLocalSocket()
    sock.connectToServer(key)
    if sock.waitForConnected(500):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(key)  # остаток после аварийного завершения
    server = QLocalServer(app)
    server.listen(key)
    return server


def bring_to_front(win):
    """Показать окно поверх остальных (в том числе свернутое)."""
    if win.isMinimized():
        win.showNormal()
    win.show()
    win.raise_()
    win.activateWindow()
    QApplication.alert(win)  # если Windows не дает вывести окно вперед — мигает значок на панели задач


def main():
    import logging
    logging.basicConfig(filename=str(config.data_dir() / "e9pay.log"), level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("e9pay").info("запуск E9pay")
    if sys.platform == "win32":
        try:  # свой значок на панели задач: клик сворачивает / разворачивает именно это окно
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("E9pay.App")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("E9pay")
    server = single_instance(app)
    if server is None:
        logging.getLogger("e9pay").info("E9pay уже открыта — показываю ее окно")
        return 0
    app.setStyleSheet(theme.QSS)
    from .state import computer_label
    config.set_computer_name(computer_label())  # имя компьютера для синхронизации — до открытия базы
    db = Database()
    win = MainWindow(db)
    win.setWindowFlags(Qt.Window | Qt.WindowTitleHint | Qt.WindowSystemMenuHint
                       | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)

    def on_second_launch():
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.readAll()
            conn.disconnectFromServer()
        bring_to_front(win)

    server.newConnection.connect(on_second_launch)
    win.show()
    # связь с расширением Chrome (только 127.0.0.1, только наше расширение)
    from .. import browser_bridge
    from .extension_dialog import temp_number
    from .state import inbox_folder
    win.bridge_port = browser_bridge.start(db, get_period=lambda: win.state.period, get_temp=temp_number,
                                           get_inbox=inbox_folder, get_current=lambda: win.last_client,
                                           on_change=win.state.route_changed.emit)
    sys.exit(app.exec())


def show_clean_result(parent, rep):
    """Что сделано с договорами, в которые расширение напечатало свою полоску."""
    from PySide6.QtWidgets import QMessageBox

    def names(items):
        return "\n• ".join(items[:15]) + (f"\n… и еще {len(items) - 15}" if len(items) > 15 else "")
    lines = []
    if rep.cleaned:
        lines.append(f"Из договоров убрана полоска E9pay, клиентов: {len(rep.cleaned)}\n• {names(rep.cleaned)}\n\n"
                     "Прежние файлы лежат в папке клиента, в подпапке «old».")
    if rep.masters:
        lines.append(f"Master-PDF собран заново, клиентов: {len(rep.masters)}. Если вы уже отправляли по ним ZIP или "
                     f"печатали — сделайте это еще раз:\n• {names(rep.masters)}")
    if rep.failed:
        lines.append(f"⚠ Не получилось, проверьте сами:\n• {names(rep.failed)}")
    QMessageBox.information(parent, "Договоры", "\n\n".join(lines))


def show_sync_result(parent, res):
    """Итог синхронизации: что отправлено и получено, конфликты и ошибки."""
    from PySide6.QtWidgets import QMessageBox

    lines = [f"⬆ Отправлено клиентов: {res.sent_clients}, файлов: {res.sent_files}",
             f"⬇ Получено: новых клиентов {len(res.new_clients)}, изменено {len(res.updated_clients)}, "
             f"файлов {res.received_files}"]
    if res.models:
        lines.append("🧠 Новая модель OCR: " + ", ".join(res.models))
    if res.computers:
        lines.append("Компьютеры в общей папке: " + ", ".join(sorted(res.computers)))
    if res.conflicts:
        lines.append("\n⚠ Изменено на обоих компьютерах — осталось более позднее:\n• " + "\n• ".join(res.conflicts[:15]))
    if res.errors:
        lines.append("\n⚠ Не удалось:\n• " + "\n• ".join(res.errors[:10]))
    lines.append("\nУдаления не передаются: удаленное у тебя у других остается.")
    QMessageBox.information(parent, "Синхронизация", "\n".join(lines))
