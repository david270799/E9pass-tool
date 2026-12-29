"""Образцы фото ID со скрытыми данными: просмотреть каждое и сохранить ZIP."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QGridLayout, QLabel, QMessageBox, QScrollArea, QWidget

from .. import samples
from .widgets import BusyBar, button, frame, hbox, label, open_path, pil_to_pixmap, run_task, vbox, wrap_label


class SamplesDialog(QDialog):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setWindowTitle("Образцы со скрытыми данными")
        self.resize(1160, 820)
        self.items = []                       # (образец, галочка)
        self.busy = BusyBar()
        self.note = wrap_label("Проверьте каждое фото: не должно быть видно ни имени, ни номера, ни лица. "
                               "Если что-то видно — снимите галочку.", muted=True)
        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignTop)
        host = QWidget()
        host.setLayout(self.grid)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(host)
        self.save_b = button("Сохранить ZIP…", primary=True, on_click=self.save)
        self.save_b.setEnabled(False)
        self.setLayout(vbox(label("Образцы для настройки обрезки", h2=True), self.note, self.busy, area,
                            hbox(None, button("Закрыть", on_click=self.reject), self.save_b),
                            spacing=12, margins=(20, 16, 20, 16)))
        area.setSizePolicy(area.sizePolicy().horizontalPolicy(), area.sizePolicy().Policy.Expanding)
        self.busy.start("Закрываю данные на фото…", "")
        run_task(samples.collect, state.db, on_progress=self.busy.set_text, on_done=self.show_result, on_fail=self.failed)

    def failed(self, err):
        self.busy.stop()
        QMessageBox.warning(self, "Образцы", err)

    def show_result(self, res):
        self.busy.stop()
        for i, s in enumerate(res.samples):
            small = s.image.copy()
            small.thumbnail((520, 400))
            pic = QLabel()
            pic.setPixmap(pil_to_pixmap(small))
            pic.setScaledContents(True)
            pic.setFixedSize(260 if small.width >= small.height else round(200 * small.width / small.height),
                             round(260 * small.height / small.width) if small.width >= small.height else 200)
            cb = QCheckBox(f"{i + 1} · {'лицо' if s.info['side'] == 'front' else 'оборот'}")
            cb.setChecked(True)
            cb.toggled.connect(self._count)
            card = frame("card")
            card.setLayout(vbox(hbox(None, pic, None), None, cb, spacing=8, margins=(10, 10, 10, 10)))
            self.grid.addWidget(card, i // 4, i % 4)
            self.items.append((s, cb))
        for col in range(4):
            self.grid.setColumnStretch(col, 1)
        self.grid.setRowStretch(len(res.samples) // 4 + 1, 1)
        if res.skipped:
            self.note.setText(self.note.text() + f" Не вошло: {res.skipped} — карта на них не нашлась. "
                              "Выровняйте такие фото в редакторе скана, тогда они тоже попадут сюда.")
        if not res.samples:
            self.note.setText("Подходящих фото ID нет.")
        self._count()

    def _count(self):
        n = sum(cb.isChecked() for _s, cb in self.items)
        self.save_b.setText(f"Сохранить ZIP · {n}")
        self.save_b.setEnabled(n > 0)

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить образцы", str(Path.home() / "Downloads" / "id_obrazcy.zip"),
                                              "ZIP (*.zip)")
        if path:
            samples.save_zip([s for s, cb in self.items if cb.isChecked()], Path(path))
            self.accept()
            open_path(Path(path).parent)
