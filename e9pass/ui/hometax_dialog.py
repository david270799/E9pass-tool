"""«Открыть Chrome»: запуск отдельного Chrome с нужными вкладками и первая установка расширения в него."""

from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from .. import browser_bridge, hometax
from .extension_dialog import extension_dir
from .state import inbox_folder, set_inbox_folder
from .widgets import button, hbox, label, vbox, wrap_label

STEPS = (
    "Это отдельный Chrome для KICA, Хомтакса и nhis.or.kr: печать в нем сразу сохраняется в PDF, без окна печати. "
    "Ваш обычный Chrome не меняется. Один раз в него нужно поставить расширение E9pay:\n\n"
    "1. Нажмите «Открыть Chrome» — путь к папке расширения скопируется сам.\n"
    "2. В адресной строке наберите  chrome://extensions  и нажмите Enter.\n"
    "3. Справа вверху включите «Режим разработчика».\n"
    "4. «Загрузить распакованное расширение» → вставьте путь (Ctrl+V) в поле «Папка» → «Выбор папки».\n"
    "5. Обновите открытые страницы (F5).")
USE = ("Дальше: откройте клиента в программе и нажмите «Открыть Chrome». Вверху страницы появится полоска этапов — "
       "она сама ведет от заявки до страховки и пишет, когда нужны вы: согласие, подтверждение в RA, пароли.")


class SetupDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Открыть Chrome")
        self.setFixedWidth(680)
        path = str(extension_dir())
        self.setLayout(vbox(
            label("Первая настройка", h2=True), wrap_label(STEPS), label(path, dim=True), wrap_label(USE, muted=True),
            hbox(None, button("Отмена", on_click=self.reject),
                 button("Открыть Chrome", primary=True, on_click=self.accept)),
            spacing=14, margins=(20, 18, 20, 18)))

    def showEvent(self, event):
        super().showEvent(event)
        self.setMinimumHeight(self.layout().totalHeightForWidth(self.width()))  # иначе шаги обрезаются

    def accept(self):
        QGuiApplication.clipboard().setText(str(extension_dir()))
        super().accept()


def open_chrome(parent, client_id=None):
    folder = inbox_folder()
    if not folder or not Path(folder).is_dir():
        QMessageBox.information(parent, "Открыть Chrome", "Выберите общую папку документов — туда будут "
                                "сохраняться PDF, и оттуда их заберет кнопка «Забрать».")
        folder = QFileDialog.getExistingDirectory(parent, "Общая папка документов", "")
        if not folder:
            return
        set_inbox_folder(folder)
    if not hometax.is_running() and not hometax.extension_installed() and SetupDialog(parent).exec() != QDialog.Accepted:
        return
    try:
        browser_bridge.start_route(client_id)
        hometax.launch()
    except OSError as e:
        QMessageBox.warning(parent, "Открыть Chrome", str(e))
