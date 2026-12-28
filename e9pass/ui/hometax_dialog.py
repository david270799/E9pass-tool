"""«Хомтакс → PDF»: запуск отдельного Chrome и первая установка расширения в него."""

from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from .. import hometax
from .extension_dialog import extension_dir
from .state import inbox_folder, set_inbox_folder
from .widgets import button, hbox, label, vbox, wrap_label

STEPS = (
    "Это отдельный Chrome только для Хомтакса: печать в нем сразу сохраняется в PDF, без окна печати. "
    "Ваш обычный Chrome не меняется. Один раз в него нужно поставить расширение E9pay:\n\n"
    "1. Нажмите «Открыть Chrome» — путь к папке расширения скопируется сам.\n"
    "2. В адресной строке наберите  chrome://extensions  и нажмите Enter.\n"
    "3. Справа вверху включите «Режим разработчика».\n"
    "4. «Загрузить распакованное расширение» → вставьте путь (Ctrl+V) в поле «Папка» → «Выбор папки».\n"
    "5. Обновите страницу Хомтакса (F5).")
USE = ("Дальше для каждого клиента: войдите в Хомтакс → 지급명세서(원천징수 내역)등 조회 → 조회. Слева внизу "
       "появится панель E9pay: «Скачать отмеченные». Когда закончит — откройте клиента и нажмите «Забрать».")


class SetupDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Хомтакс → PDF")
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


def open_hometax(parent):
    folder = inbox_folder()
    if not folder or not Path(folder).is_dir():
        QMessageBox.information(parent, "Хомтакс → PDF", "Выберите общую папку документов — туда будут "
                                "сохраняться PDF, и оттуда их заберет кнопка «Забрать».")
        folder = QFileDialog.getExistingDirectory(parent, "Общая папка документов", "")
        if not folder:
            return
        set_inbox_folder(folder)
    running = hometax.is_running()
    if running and hometax.saving_folder() and Path(hometax.saving_folder()) != Path(folder):
        QMessageBox.warning(parent, "Хомтакс → PDF", "Общая папка изменилась. Закройте все окна Chrome для "
                            "Хомтакса и откройте его отсюда еще раз — иначе PDF попадут в прежнюю папку.")
        return
    if not running and not hometax.extension_installed() and SetupDialog(parent).exec() != QDialog.Accepted:
        return
    try:
        hometax.launch(Path(folder))
    except OSError as e:
        QMessageBox.warning(parent, "Хомтакс → PDF", str(e))
