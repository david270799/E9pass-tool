"""Сверка договоров со списком заявок из Excel (сайт RA, «사용자 조회») по номеру договора.

Файл с сайта — часто не настоящий Excel, а веб-страница с расширением .xls; читаются все виды.
Имена в списке скрыты («k ***** h»), поэтому дополнительно сверяются дата рождения и крайние буквы имени.
"""

import re
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Dict, List

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from . import contract_docs, contracts
from .contracts import ContractData
from .db import Database

EXTENSIONS = {".xls", ".xlsx", ".xlsm", ".html", ".htm"}
OK, NO_CONTRACT, NO_CLIENT, NOT_IN_EXCEL, DIFFERENT, NO_NUMBER = (
    "ok", "no_contract", "no_client", "not_in_excel", "different", "no_number")
TITLES = {OK: "совпали", NO_CONTRACT: "нет договора", NO_CLIENT: "нет клиента", NOT_IN_EXCEL: "нет в Excel",
          DIFFERENT: "данные отличаются", NO_NUMBER: "без номера"}
_HEADERS = {"number": ("신청번호", "номер договора"), "birth": ("생년월일", "дата рождения"),
            "name": ("이름", "성명", "фио"), "when": ("신청일", "дата заявки"), "state": ("상태",)}


class ListError(Exception):
    """Понятная человеку причина, почему файл не подошел."""


@dataclass
class Row:
    number: str = ""
    name: str = ""
    birth: str = ""
    when: str = ""
    state: str = ""


@dataclass
class Line:
    kind: str
    text: str
    number: str = ""
    excel_name: str = ""
    birth: str = ""
    when: str = ""
    client: str = ""
    client_id: int = 0


@dataclass
class Result:
    lines: List[Line] = field(default_factory=list)

    def counts(self) -> Dict[str, int]:
        return {k: sum(x.kind == k for x in self.lines) for k in TITLES}


# ------------------------------------------------------------ чтение файла

class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.cell, self.frames = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            self.cell = []
        elif tag == "frame":
            self.frames.append(dict(attrs).get("src") or "")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.rows[-1].append(" ".join("".join(self.cell).split()))
            self.cell = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def _decode(raw: bytes) -> str:
    for code in ("utf-8-sig", "cp949", "utf-16"):
        try:
            return raw.decode(code)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _html_rows(path: Path, inner: bool = False) -> List[list]:
    page = _Tables()
    page.feed(_decode(path.read_bytes()))
    if any(len(r) > 2 for r in page.rows) or inner:
        return page.rows
    for src in page.frames:                     # Excel сохранил таблицу отдельно, в папке «….files» рядом
        sheet = path.parent / urllib.parse.unquote(src)
        if "sheet" in sheet.name.lower() and sheet.exists():
            return _html_rows(sheet, inner=True)
    if page.frames:
        raise ListError("В этом файле нет самой таблицы: Excel сохранил ее отдельно, в папке «….files» рядом с файлом.\n\n"
                        "Откройте файл в Excel и сохраните как «Книга Excel (.xlsx)» — или возьмите файл прямо с сайта.")
    return page.rows


def _rows(path: Path) -> List[list]:
    head = path.read_bytes()[:8]
    if head.startswith(b"PK"):
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            return [list(r) for s in book.worksheets for r in s.iter_rows(values_only=True)]
        finally:
            book.close()
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        import xlrd
        book = xlrd.open_workbook(str(path))
        return [s.row_values(r) for s in book.sheets() for r in range(s.nrows)]
    return _html_rows(path)


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def read_list(path: Path) -> List[Row]:
    """Заявки из файла. ListError — если таблицы или колонки с номером нет."""
    try:
        table = [[_text(v) for v in r] for r in _rows(Path(path))]
    except ListError:
        raise
    except Exception as e:  # noqa: BLE001 — поврежден, с паролем, другой формат
        raise ListError("Файл не читается как Excel. Возможно, он поврежден или с паролем.") from e
    start, cols = -1, {}
    for i, row in enumerate(table):
        low = [v.lower() for v in row]
        found = {k: next((c for c, v in enumerate(low) if any(w in v for w in words)), None) for k, words in _HEADERS.items()}
        if found["number"] is not None and sum(bool(v) for v in row) > 1:
            start, cols = i, {k: v for k, v in found.items() if v is not None}
            break
    if start < 0:
        raise ListError("В файле нет колонки с номером договора («신청번호»).")
    out = []
    for row in table[start + 1:]:
        get = lambda k: row[cols[k]] if k in cols and cols[k] < len(row) else ""
        birth = re.sub(r"\D", "", get("birth"))
        birth = birth[2:] if len(birth) == 8 else birth.zfill(6) if birth else ""      # 010203 Excel хранит как 10203
        r = Row(contracts.normalize_number(get("number")), get("name"), birth, get("when")[:10], get("state"))
        if r.number or r.birth or r.name:
            out.append(r)
    if not out:
        raise ListError("В файле есть заголовки, но нет ни одной заявки.")
    return out


# ------------------------------------------------------------ сверка

def _letters(name: str) -> str:
    return re.sub(r"[^a-z]", "", (name or "").lower())


def same_name(masked: str, full: str) -> bool:
    """«k ***** h» и KARIMOV … ANVAROVICH: крайние буквы совпадают. Нечего сравнивать — не спорим."""
    a, b = _letters(masked), _letters(full)
    if not a or not b:
        return True
    return a == b if "*" not in masked else a[0] == b[0] and a[-1] == b[-1]


def _birth(c) -> str:
    return c.birth_date or re.sub(r"\D", "", c.arc_number or "")[:6]


def compare(db: Database, rows: List[Row], period: str, engine=None,
            progress: Callable[[str], None] = lambda _t: None) -> Result:
    """Список из Excel против договоров в карточках месяца ('' — всех месяцев)."""
    progress("Читаю договоры")
    mine = contract_docs.of_month(db, period, engine, progress)
    everyone = {c.id: c for c in db.all_clients()}
    by_number: Dict[str, List[ContractData]] = {}
    for d in mine:
        if d.number:
            by_number.setdefault(d.number, []).append(d)
    by_client: Dict[int, List[ContractData]] = {}
    for d in mine:
        by_client.setdefault(d.client_id, []).append(d)
    res, used, mentioned, seen = Result(), set(), set(), set()

    def add(kind, text, row: Row, c=None, name=""):
        res.lines.append(Line(kind, text, row.number, row.name, row.birth or (_birth(c) if c else ""), row.when,
                              name or (c.full_name if c else ""), c.id if c else 0))

    def month(c):
        return "" if not period or c.batch_period == period else f" (месяц {c.batch_period})"

    def check(row, data, c, where=""):
        wrong = []
        birth = data.birth_date or _birth(c)
        if row.birth and birth and row.birth != birth:
            wrong.append(f"дата рождения: в договоре {birth}")
        if not same_name(row.name, data.full_name or c.full_name):
            wrong.append("имя не сходится")
        if len({x.client_id for x in by_number.get(row.number, [])}) > 1:
            wrong.append("этот номер у двух клиентов")
        add(DIFFERENT if wrong else OK, "; ".join(wrong) or "совпал" + where, row, c)

    for row in rows:
        if not row.number:
            hint = [c for c in everyone.values() if row.birth and _birth(c) == row.birth and same_name(row.name, c.full_name)]
            add(NO_NUMBER, "в Excel нет номера договора", row, hint[0] if len(hint) == 1 else None)
            continue
        if row.number in seen:
            continue
        seen.add(row.number)
        found = by_number.get(row.number)
        if found:
            used.update(x.doc_id for x in found)
            mentioned.update(x.client_id for x in found)
            check(row, found[0], everyone[found[0].client_id])
            continue
        alike = [c for c in everyone.values() if row.birth and _birth(c) == row.birth and same_name(row.name, c.full_name)]
        elsewhere = next(((c, d) for c in alike if month(c) for doc in contract_docs.docs_of(db, c.id)
                          for d in [contract_docs.read(db, doc, ocr=True, engine=engine)] if d.number == row.number), None)
        if elsewhere:
            check(row, elsewhere[1], elsewhere[0], month(elsewhere[0]))
            continue
        here = [c for c in alike if not month(c)] or alike
        if not here:
            add(NO_CLIENT, "клиента нет в программе", row)
            continue
        mentioned.update(c.id for c in here)
        if len(here) > 1:
            add(NO_CONTRACT, "договора нет; подходят несколько клиентов", row, name=" / ".join(c.full_name for c in here[:3]))
            continue
        c, own = here[0], by_client.get(here[0].id, [])
        blank = [d for d in own if not d.number]
        if blank:
            used.add(blank[0].doc_id)
            add(NO_NUMBER, "договор есть, номер в нем не прочитан", row, c)
        else:
            add(NO_CONTRACT, ("у клиента договор с другим номером" if own else "клиент есть, договора нет") + month(c), row, c)
    for d in mine:
        if d.doc_id in used:
            continue
        used.add(d.doc_id)
        c = everyone[d.client_id]
        row = Row(d.number, "", d.birth_date)
        add(NOT_IN_EXCEL if d.number else NO_NUMBER, "нет в Excel" if d.number else "в договоре не прочитан номер", row, c)
    for c in contract_docs.clients_in(db, period):
        if c.id not in by_client and c.id not in mentioned:
            add(NO_CONTRACT, "договора нет, в Excel тоже нет", Row(), c)
    order = (NO_CONTRACT, NO_CLIENT, DIFFERENT, NOT_IN_EXCEL, NO_NUMBER, OK)
    res.lines.sort(key=lambda x: (order.index(x.kind), not x.number, x.number))
    return res


def export(lines: List[Line], out_path: Path) -> Path:
    book = Workbook()
    sheet = book.active
    sheet.title = "Сверка"
    sheet.append(["Результат", "Пояснение", "Номер договора", "Имя в Excel", "Дата рождения", "Дата заявки", "Клиент в программе"])
    colors = {OK: "C9F2D9", NO_CONTRACT: "FBD0D1", NO_CLIENT: "FBD0D1", NOT_IN_EXCEL: "FCEFB4", DIFFERENT: "FCEFB4"}
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="F5C518")
    for x in lines:
        sheet.append([TITLES[x.kind], x.text, x.number, x.excel_name, x.birth, x.when, x.client])
        for cell in sheet[sheet.max_row]:
            cell.number_format = "@"
        if x.kind in colors:
            sheet.cell(sheet.max_row, 1).fill = PatternFill("solid", fgColor=colors[x.kind])
    for col, width in zip("ABCDEFG", (20, 40, 20, 34, 14, 14, 38)):
        sheet.column_dimensions[col].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    book.save(out_path)
    return Path(out_path)
