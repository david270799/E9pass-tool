"""Окно «Проверка точности OCR»: сколько полей читается верно, где ошибки, отчет для разработчика."""

from pathlib import Path

from PySide6.QtWidgets import QButtonGroup, QDialog, QFileDialog, QGridLayout, QMessageBox

from .. import ocr_quality as quality
from .widgets import BusyBar, button, frame, hbox, label, open_path, run_task, vbox, wrap_label

SIZES = ((60, "60 карт"), (150, "150 карт"), (0, "Все карты"))
COLORS = {quality.OK: "#3DDC84", quality.NEAR: "#F5C518", quality.WRONG: "#FF6B6E", quality.EMPTY: "#8C8C8C"}


class QualityDialog(QDialog):
    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store, self.running, self.cancelled = store, False, False
        self.show_mistakes = False               # «Показать карты с ошибками» — после закрытия окна
        self.setWindowTitle("Проверка точности OCR")
        self.resize(820, 620)
        self.result = quality.load_last(store)

        self.sizes = QButtonGroup(self)
        chips = hbox(spacing=8)
        total = len(quality.pick(store))
        for i, (n, text) in enumerate(SIZES):
            b = button(text if n else f"{text} · {total}", chip=True)
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setProperty("n", n)
            self.sizes.addButton(b, i)
            chips.addWidget(b)
        chips.addStretch(1)
        self.start_b = button("Проверить", primary=True, on_click=self.start)
        self.start_b.setEnabled(total > 0)
        self.stop_b = button("Остановить", on_click=self.stop)
        self.stop_b.hide()
        chips.addWidget(self.stop_b)
        chips.addWidget(self.start_b)
        self.busy = BusyBar()
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(10)
        self.box = frame("panel")
        self.note = wrap_label("", muted=True)
        self.box.setLayout(vbox(self.grid, self.note, spacing=12, margins=(18, 14, 18, 16)))
        self.mistakes_b = button("Показать карты с ошибками", on_click=self.to_mistakes)
        self.report_b = button("Сохранить отчет…", on_click=self.save_report)
        self.report_b.setToolTip("Без личных данных: только счет ошибок, какие буквы путаются и условия съемки")
        self.setLayout(vbox(
            label("Проверка точности OCR", h2=True),
            wrap_label("Программа заново прочитает проверенные карты — так же, как при приемке, — и сравнит с правильными "
                       "ответами. Сначала берутся карты, которые не участвовали в обучении.", muted=True),
            chips, self.busy, self.box, None,
            hbox(self.mistakes_b, self.report_b, None, button("Закрыть", on_click=self.reject)),
            spacing=12, margins=(20, 16, 20, 16)))
        self.draw()

    def draw(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        r = self.result
        for b in (self.mistakes_b, self.report_b):
            b.setEnabled(bool(r) and not self.running)
        if not r:
            self.note.setText("Проверки еще не было.")
            return
        for c, text in enumerate(("", "верно", "ошибка в 1–2 знаках", "прочитано неверно", "не прочитано")):
            self.grid.addWidget(label(text, dim=True), 0, c)
        for row, (f, title) in enumerate(quality.FIELDS.items(), 1):
            s = r["score"].get(f)
            if not s:
                continue
            self.grid.addWidget(label(f"{title} · {s['total']}"), row, 0)
            for c, state in enumerate((quality.OK, quality.NEAR, quality.WRONG, quality.EMPTY), 1):
                w = label(f"{s[state] * 100 / s['total']:.0f}%" + (f"  ({s[state]})" if state != quality.OK else ""))
                w.setStyleSheet(f"color:{COLORS[state]};font-weight:{800 if state == quality.OK else 600};"
                                f"font-size:{20 if state == quality.OK else 14}px;")
                self.grid.addWidget(w, row, c)
        self.grid.setColumnStretch(5, 1)
        lines = [f"Проверено карт: {len(r['cards'])} · {r['date'].replace('T', ' ')[:16]}"]
        if r.get("compare"):
            c = r["compare"]
            part = [f"{t} {c['trained'][f][quality.OK] * 100 // c['trained'][f]['total']}% / "
                    f"{c['stock'][f][quality.OK] * 100 // c['stock'][f]['total']}%"
                    for f, t in quality.FIELDS.items() if c["trained"].get(f) and c["stock"].get(f)]
            lines.append("Дообученная модель / стандартная: " + " · ".join(part))
        past = quality.history()[:-1]
        if past:
            h = past[-1]
            lines.append(f"Прошлая проверка ({h['date'][:10]}, карт {h['cards']}): "
                         + " · ".join(f"{quality.FIELDS[f]} {v * 100:.0f}%" for f, v in h["ok"].items()))
        self.note.setText("\n".join(lines))

    def start(self):
        self.running, self.cancelled = True, False
        self.start_b.hide()
        self.stop_b.show()
        self.busy.start("Читаю карты", "")
        self.draw()

        def done(result):
            self.result = result
            self._finish()

        def failed(err):
            self._finish()
            QMessageBox.warning(self, "Проверка точности", err)
        run_task(quality.run, self.store, self.sizes.checkedButton().property("n"), cancel=lambda: self.cancelled,
                 on_done=done, on_fail=failed, on_progress=self.busy.set_text)

    def _finish(self):
        self.running = False
        self.busy.stop()
        self.stop_b.hide()
        self.start_b.show()
        self.draw()

    def stop(self):
        self.cancelled = True
        self.busy.set_text("останавливаю…")

    def to_mistakes(self):
        self.show_mistakes = True
        self.accept()

    def save_report(self):
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить отчет", str(Path.home() / "Downloads" / "ocr_otchet.txt"),
                                              "Текст (*.txt)")
        if path:
            Path(path).write_text(quality.report(self.store, self.result), encoding="utf-8")
            open_path(Path(path).parent)

    def reject(self):
        self.cancelled = True
        super().reject()
