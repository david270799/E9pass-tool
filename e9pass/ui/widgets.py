"""Общие виджеты и фоновые задачи."""

import traceback
from pathlib import Path
from typing import Callable, Iterable, List, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRunnable, QSize, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import (QDesktopServices, QGuiApplication, QImage, QKeyEvent, QKeySequence, QPixmap,
                           QValidator)
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLayout, QProgressBar,
                               QPushButton, QSizePolicy, QStyledItemDelegate, QVBoxLayout, QWidget)

from . import theme

MONTHS_RU = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь",
             "Октябрь", "Ноябрь", "Декабрь"]

STATUS_LABELS = {"ready": "Готов", "review": "Проверить", "new": "Новый", "importing": "Импорт…"}


def breakable(text: str) -> str:
    """Длинный e-mail без пробелов: разрешить перенос перед «@» и после . _ - в имени (пробел нулевой ширины),
    чтобы адрес не обрезался; домен (gmail.com) не разрывается."""
    out = []
    for word in text.split(" "):
        local, at, domain = word.partition("@")
        if at:
            for ch in "._-":
                local = local.replace(ch, ch + "\u200b")
            word = local + "\u200b@" + domain
        out.append(word)
    return " ".join(out)


def label(text: str = "", **props) -> QLabel:
    w = QLabel(text)
    for k, v in props.items():
        w.setProperty(k, v)
    return w


def wrap_label(text: str = "", **props) -> QLabel:
    w = label(text, **props)
    w.setWordWrap(True)
    return w


def button(text: str, primary: bool = False, on_click: Optional[Callable] = None, **props) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    if primary:
        b.setProperty("primary", True)
    for k, v in props.items():
        b.setProperty(k, v)
    if on_click:
        b.clicked.connect(on_click)
    return b


def frame(prop: str = "panel") -> QFrame:
    f = QFrame()
    f.setProperty(prop, True)
    return f


def hbox(*widgets, spacing: int = 10, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QLayout):
            lay.addLayout(w)
        else:
            lay.addWidget(w)
    return lay


def vbox(*widgets, spacing: int = 10, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QLayout):
            lay.addLayout(w)
        else:
            lay.addWidget(w)
    return lay


def clear_layout(layout: QLayout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()  # сразу убрать с экрана, удаление — позже
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


class FlowLayout(QLayout):
    """Элементы в строку с переносом (для чипов)."""

    def __init__(self, spacing: int = 6):
        super().__init__()
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        return size

    def _do_layout(self, rect, test_only):
        x, y, line_h = rect.x(), rect.y(), 0
        for it in self._items:
            hint = it.sizeHint()
            if x + hint.width() > rect.right() and line_h > 0:
                x = rect.x()
                y += line_h + self._spacing
                line_h = 0
            if not test_only:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()


def repolish(w: QWidget):
    w.style().unpolish(w)
    w.style().polish(w)


def badge(status: str, text: Optional[str] = None) -> QLabel:
    text = text or STATUS_LABELS.get(status, status)
    w = QLabel(text)
    if status == "ready":
        css = f"background:{theme.ACCENT};color:#121212;"
    elif status == "review":
        css = f"border:1.5px solid {theme.ACCENT};color:{theme.ACCENT};"
    else:
        css = f"border:1px solid {theme.TEXT};color:{theme.TEXT};"
    w.setStyleSheet(css + "border-radius:10px;padding:2px 10px;font-size:12px;font-weight:700;")
    w.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return w


# Этапы клиента: свой цвет у каждого (порядок — как идет работа)
STAGE_TEXT = {"received": "Получен", "progress": "В процессе", "collected": "Собрано", "done": "Готово"}
STAGE_COLOR = {"received": "#F5C518", "progress": "#4DA3FF", "collected": "#C39BFF", "done": "#3DDC84"}
STAGE_HINT = {"received": "архив принят, карточка создана",
              "progress": "идет работа: добавлены документы или изменены данные",
              "collected": "документы Хомтакса и страховка получены, еще не экспортирован",
              "done": "экспортирован в ZIP"}


def _stage_css(stage: str) -> str:
    return (f"background:{STAGE_COLOR.get(stage, theme.DIM)};color:#121212;border:none;border-radius:10px;"
            "padding:2px 10px;font-size:12px;font-weight:800;")


def stage_pill(stage: str) -> QLabel:
    w = QLabel(STAGE_TEXT.get(stage, stage))
    w.setStyleSheet(_stage_css(stage))
    w.setToolTip(STAGE_HINT.get(stage, ""))
    w.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return w


class StageButton(QPushButton):
    """Плашка этапа: меняется сама, а по нажатию — меню, чтобы поставить этап вручную."""

    def __init__(self, stage: str, on_change: Callable[[str], None]):
        super().__init__(STAGE_TEXT.get(stage, stage) + "  ▾")
        from PySide6.QtWidgets import QMenu

        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(f"QPushButton{{{_stage_css(stage)}min-height:0;}}")
        self.setToolTip(f"{STAGE_HINT.get(stage, '')}\nНажмите, чтобы сменить вручную")
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        menu = QMenu(self)
        for key, text in STAGE_TEXT.items():
            act = menu.addAction(f"●  {text}" + ("   ✓" if key == stage else ""))
            act.triggered.connect(lambda _=False, k=key: on_change(k))
        self.setMenu(menu)
        self.setStyleSheet(self.styleSheet() + "QPushButton::menu-indicator{width:0;}")


def chip(text: str, state: str = "ok") -> QLabel:
    w = QLabel(text)
    if state == "ok":
        css = f"border:1px solid {theme.TEXT};color:{theme.TEXT};"
    elif state == "warn":
        css = f"border:1.5px solid {theme.ACCENT};color:{theme.ACCENT};"
    else:  # missing
        css = f"border:1px dashed #5C5C5C;color:{theme.DIM};"
    w.setStyleSheet(css + "border-radius:6px;padding:2px 7px;font-size:11.5px;")
    w.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return w


def type_tag(text: str, unknown: bool = False) -> QLabel:
    w = QLabel(text)
    if unknown:
        css = f"border:1.5px solid {theme.ACCENT};color:{theme.ACCENT};"
    else:
        css = "background:#FFFFFF;color:#121212;"
    w.setStyleSheet(css + "border-radius:6px;padding:3px 8px;font-size:12px;font-weight:700;")
    w.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return w


def stat_tile(value: str, caption: str, accent: bool = False):
    f = frame("panel")
    v = QLabel(value)
    v.setStyleSheet(f"font-size:28px;font-weight:800;color:{theme.ACCENT if accent else theme.TEXT};")
    c = label(caption, muted=True)
    f.setLayout(vbox(v, c, spacing=2, margins=(18, 14, 18, 14)))
    f.value_label = v
    return f


def open_path(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def pil_to_pixmap(img) -> QPixmap:
    img = img.convert("RGB")
    data = img.tobytes("raw", "RGB")
    qimg = QImage(data, img.width, img.height, 3 * img.width, QImage.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


def thumbnail(path, size: int = 120) -> Optional[QPixmap]:
    """Миниатюра картинки или первой страницы PDF."""
    path = Path(path)
    try:
        if path.suffix.lower() == ".pdf":
            import pymupdf
            with pymupdf.open(path) as doc:
                if doc.needs_pass or not doc.page_count:
                    return None
                page = doc[0]
                zoom = size / max(page.rect.width, page.rect.height)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
                qimg = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                return QPixmap.fromImage(qimg.copy())
        from ..ocr.ocr_engine import load_image
        img = load_image(path)
        img.thumbnail((size, size))
        return pil_to_pixmap(img)
    except Exception:  # noqa: BLE001
        return None


class _Capitals(QValidator):
    """Буквы сразу большие, что бы ни было с Caps Lock. Русские остаются русскими — видно, что раскладка не та."""

    @staticmethod
    def big(text: str) -> str:
        return "".join(u if len(u := ch.upper()) == 1 else ch for ch in text)

    def validate(self, text, pos):
        return QValidator.Acceptable, self.big(text), pos

    def eventFilter(self, edit, e):
        # буква становится большой еще до ввода: если менять уже введенный текст, перестает работать Ctrl+Z
        if e.type() == QEvent.KeyPress:
            if e.matches(QKeySequence.Paste):
                text = QGuiApplication.clipboard().text()
                if text and not edit.isReadOnly():
                    edit.insert(self.big(" ".join(text.split())))
                    return True
            elif e.text() != self.big(e.text()):
                QApplication.sendEvent(edit, QKeyEvent(e.type(), e.key(), e.modifiers(), self.big(e.text()),
                                                       e.isAutoRepeat(), e.count()))
                return True
        return super().eventFilter(edit, e)

    @classmethod
    def on(cls, edit):
        check = cls(edit)
        edit.setValidator(check)
        edit.installEventFilter(check)
        return check


def capitals(edit):
    """Поле ФИО или гражданства: только большие буквы (ввод, вставка, отмена Ctrl+Z работают как обычно)."""
    text = _Capitals.on(edit).big(edit.text())
    if text != edit.text():
        edit.setText(text)
    return edit


class CapitalsDelegate(QStyledItemDelegate):
    """То же для колонки таблицы."""

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        _Capitals.on(editor)
        return editor


class NoWheelComboBox(QComboBox):
    """Выпадающий список, который не меняет значение при прокрутке колесом мыши над ним."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, e):
        e.ignore()  # прокрутку получает список документов, а не этот комбобокс


class BusyBar(QFrame):
    """Заметная полоса «идет обработка» с бегущим индикатором и текстом шага."""

    def __init__(self):
        super().__init__()
        self.setObjectName("BusyBar")
        self.setStyleSheet(f"QFrame#BusyBar{{border:1.5px solid {theme.ACCENT};border-radius:10px;"
                           f"background:#1d1a0c;}}")
        self.title = QLabel("Идет обработка…")
        self.title.setStyleSheet(f"color:{theme.ACCENT};font-weight:800;")
        self.text = QLabel("")
        self.text.setStyleSheet(f"color:{theme.TEXT};")
        self.text.setMinimumWidth(10)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)  # бегущая полоса
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.setLayout(vbox(hbox(self.title, self.text, None, spacing=10), self.bar, spacing=6,
                            margins=(14, 10, 14, 10)))
        self.hide()

    def start(self, title: str, text: str = ""):
        self.title.setText(title)
        self.text.setText(text)
        self.show()

    def set_text(self, text: str):
        self.text.setText(text)

    def stop(self):
        self.hide()


class DropZone(QFrame):
    """Зона перетаскивания файлов; по клику открывает выбор файлов."""

    files_dropped = Signal(list)

    def __init__(self, title: str, subtitle: str, extensions: Iterable[str], dialog_filter: str,
                 compact: bool = False, accept_fn: Optional[Callable[[Path], bool]] = None):
        super().__init__()
        self.setProperty("drop", True)
        self.extensions = {e.lower() for e in extensions}
        self.accept_fn = accept_fn or (lambda f: f.suffix.lower() in self.extensions)
        self.dialog_filter = dialog_filter
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        icon = QLabel("+" if compact else "⬆")
        icon.setAlignment(Qt.AlignCenter)
        icon.setFixedSize(40, 40)
        icon.setStyleSheet(f"background:{theme.ACCENT};color:#121212;border-radius:10px;font-size:20px;font-weight:800;")
        t = label(title)
        t.setStyleSheet("font-weight:700;font-size:15px;")
        t.setWordWrap(True)                      # в узком окне — в две строки, а не шире окна
        s = label(subtitle, dim=True)
        s.setWordWrap(True)
        lay = hbox(icon, vbox(t, s, spacing=2), spacing=14, margins=(16, 12, 16, 12))
        lay.setStretch(1, 1)  # подпись во всю ширину: переносится, только если зона узкая
        self.setLayout(lay)
        self.setMinimumHeight(72)

    def _accepts(self, urls) -> List[Path]:
        out = []
        for u in urls:
            p = Path(u.toLocalFile())
            if p.is_dir():
                out += [f for f in sorted(p.iterdir()) if f.is_file() and self.accept_fn(f)]
            elif p.is_file() and self.accept_fn(p):
                out.append(p)
        return out

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and self._accepts(e.mimeData().urls()):
            e.acceptProposedAction()
            self.setProperty("hover", True)
            repolish(self)

    def dragLeaveEvent(self, e):
        self.setProperty("hover", False)
        repolish(self)

    def dropEvent(self, e):
        self.setProperty("hover", False)
        repolish(self)
        files = self._accepts(e.mimeData().urls())
        if files:
            self.files_dropped.emit(files)

    def mousePressEvent(self, e):
        files, _ = QFileDialog.getOpenFileNames(self, "Выберите файлы", "", self.dialog_filter)
        if files:
            self.files_dropped.emit([Path(f) for f in files])


# ---------------------------------------------------------------- фоновые задачи

class _Signals(QObject):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)


class Task(QRunnable):
    """fn(progress=callable) выполняется в фоне; результат приходит сигналом done."""

    def __init__(self, fn: Callable, *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = _Signals()

    def run(self):
        try:
            result = self.fn(*self.args, progress=self.signals.progress.emit, **self.kwargs)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.signals.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.signals.done.emit(result)


# Тяжелые задачи (OCR) — строго по одной, чтобы не перегружать компьютер.
HEAVY_POOL = QThreadPool()
HEAVY_POOL.setMaxThreadCount(1)
# Предпросмотр и сохранение скана: свой поток, чтобы редактор не ждал, пока идет распознавание.
SCAN_POOL = QThreadPool()
SCAN_POOL.setMaxThreadCount(1)
# Ссылки на запущенные задачи: иначе Python удалит объект сигналов раньше,
# чем окно получит результат.
_RUNNING = set()


def run_task(fn: Callable, *args, on_done=None, on_fail=None, on_progress=None, pool=None, **kwargs) -> Task:
    task = Task(fn, *args, **kwargs)
    task.setAutoDelete(False)
    _RUNNING.add(task)
    if on_done:
        task.signals.done.connect(on_done)
    if on_fail:
        task.signals.failed.connect(on_fail)
    if on_progress:
        task.signals.progress.connect(on_progress)
    # отпускаем ссылку последним обработчиком
    task.signals.done.connect(lambda _r: _RUNNING.discard(task))
    task.signals.failed.connect(lambda _e: _RUNNING.discard(task))
    (pool or HEAVY_POOL).start(task)
    return task


# ---------------------------------------------------------------- перетаскивание на весь экран

def collect_files(urls) -> List[Path]:
    """Файлы из перетаскивания; папки раскрываются (без вложенных)."""
    out = []
    for u in urls:
        p = Path(u.toLocalFile())
        if p.is_dir():
            out += [f for f in sorted(p.iterdir()) if f.is_file()]
        elif p.is_file():
            out.append(p)
    return out


class FullDropOverlay(QWidget):
    """Подсветка на всё окно при перетаскивании файлов.

    target() возвращает (заголовок, фильтр файлов, обработчик) для текущего экрана или None.
    """

    def __init__(self, parent: QWidget, target: Callable):
        super().__init__(parent)
        self.target = target
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.title, self.hint, self.ok = "", "", True
        # Страховка: если перетаскивание отменили (Esc, увели за окно) и Qt не прислал «уход» —
        # подсветка сама исчезает, когда перестают приходить движения.
        from PySide6.QtCore import QTimer
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.setInterval(700)
        self._watchdog.timeout.connect(self._check_still_dragging)
        self.hide()

    def _check_still_dragging(self):
        from PySide6.QtGui import QCursor, QGuiApplication
        inside = self.rect().contains(self.mapFromGlobal(QCursor.pos()))
        buttons = QGuiApplication.mouseButtons()
        if not inside or not (buttons & Qt.LeftButton):
            self.hide()
        else:
            self._watchdog.start()

    def hideEvent(self, e):
        self._watchdog.stop()
        super().hideEvent(e)

    def begin(self, mime) -> bool:
        spec = self.target()
        if not spec or not mime.hasUrls():
            return False
        title, accepts, _handler = spec
        files = collect_files(mime.urls())
        good = [f for f in files if accepts(f)]
        self.ok = bool(good)
        self.title = title if self.ok else "Эти файлы сюда не подходят"
        self.hint = (f"Файлов: {len(good)}" + (f" · пропущено: {len(files) - len(good)}" if len(good) < len(files)
                                                else "")) if self.ok else "Отпустите — ничего не будет добавлено"
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.update()
        self._watchdog.start()
        return True

    def paintEvent(self, _e):
        from PySide6.QtGui import QColor, QFont, QPainter, QPen

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(18, 18, 18, 238))
        color = QColor(theme.ACCENT if self.ok else "#8C8C8C")
        pen = QPen(color, 4, Qt.DashLine)
        p.setPen(pen)
        r = self.rect().adjusted(24, 24, -24, -24)
        p.drawRoundedRect(r, 24, 24)
        p.fillRect(r.adjusted(4, r.height() // 2 - 90, -4, -(r.height() // 2 - 90)), QColor(18, 18, 18))
        f = QFont(self.font())
        f.setPointSize(26)
        f.setBold(True)
        p.setFont(f)
        p.drawText(r.adjusted(0, -40, 0, -40), Qt.AlignCenter, self.title)
        f.setPointSize(14)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(r.adjusted(0, 50, 0, 50), Qt.AlignCenter, self.hint)
        p.end()

    def dragEnterEvent(self, e):
        e.acceptProposedAction()
        self._watchdog.start()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()
        self._watchdog.start()

    def dragLeaveEvent(self, e):
        # подсветка закрывает все окно, поэтому уход с нее = файл увели из программы
        self.hide()

    def mousePressEvent(self, e):
        self.hide()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.hide()

    def dropEvent(self, e):
        self.hide()
        spec = self.target()
        if not spec:
            return
        _title, accepts, handler = spec
        files = [f for f in collect_files(e.mimeData().urls()) if accepts(f)]
        if files:
            e.acceptProposedAction()
            handler(files)
