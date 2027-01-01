"""Номер договора: повторы и второй договор, печать, сверка со списком RA, фильтр по документу."""

import pytest
from openpyxl import Workbook, load_workbook
from PIL import Image

from e9pass import contract_docs, contracts, reconcile, services
from e9pass.db import BUILTIN_A4, Database
from tests.test_contracts import make_contract

HEAD = ["국가", "생년월일", "사업자명/이름", "신청번호", "인가여부", "인증서등급", "등록번호", "신청일시", "상태"]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    return Database(tmp_path / "db.sqlite3")


def client(db, tmp_path, name, birth, period="2026-12"):
    folder = tmp_path / "home" / "periods" / period / name.replace(" ", "_")
    (folder / "originals").mkdir(parents=True)
    return db.add_client(period, full_name=name, arc_number=f"{birth}-5100011", birth_date=birth, folder_path=str(folder))


def contract(db, cid, number, file="a.pdf"):
    c = db.client(cid)
    path = make_contract(c.folder / "originals" / file, name=c.full_name.lower(), birth=c.birth_date, number=number)
    return db.add_document(cid, "contract", path, original_name=file)


def mask(name):
    return f"{name[0].lower()} {'*' * (len(name) - 2)} {name[-1].lower()}"


def row(name="", birth="", number=""):
    return ["우즈베키스탄(Uzbekistan)", birth, mask(name) if name else "", number, "Y", "1 등급", "1-", "2026-12-31 18:26:37.0", "신규"]


def xlsx(path, rows):
    book = Workbook()
    for r in [["사용자 조회"], [], HEAD, *rows]:
        book.active.append(r)
    book.save(path)
    return path


def html(rows, code="utf-8"):
    body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in r) + "</tr>" for r in [HEAD, *rows])
    return f"<html><table><tr><td colspan=9>사용자 조회</td></tr></table><table>{body}</table></html>".encode(code)


# ------------------------------------------------------------ чтение списка

def test_all_kinds_of_excel_are_read(tmp_path):
    rows = [row("KARIMOV JASUR", 10203, "261210-7420-2500"), row("ALIMOV RUSTAM", 900214, "")]
    site, korean = tmp_path / "site.xls", tmp_path / "korean.xls"
    site.write_bytes(html(rows))
    korean.write_bytes(html(rows, "cp949"))
    for path in (xlsx(tmp_path / "a.xlsx", rows), site, korean):
        a, b = reconcile.read_list(path)
        assert (a.number, a.birth, a.when, a.state) == ("261210-7420-2500", "010203", "2026-12-31", "신규")   # ноль не потерян
        assert b.number == "" and b.birth == "900214"


def test_page_saved_by_excel_needs_its_folder(tmp_path):
    main = tmp_path / "list.xls"
    main.write_text('<html><frameset><frame src="list%20a.files/sheet001.htm"></frameset></html>', encoding="utf-8")
    with pytest.raises(reconcile.ListError, match="нет самой таблицы"):
        reconcile.read_list(main)
    folder = tmp_path / "list a.files"
    folder.mkdir()
    (folder / "sheet001.htm").write_bytes(html([row("KARIMOV JASUR", 900101, "261210-7420-2500")], "cp949"))
    assert reconcile.read_list(main)[0].number == "261210-7420-2500"
    (tmp_path / "bad.xlsx").write_bytes(b"PK broken")
    with pytest.raises(reconcile.ListError):
        reconcile.read_list(tmp_path / "bad.xlsx")
    book = Workbook()
    book.active.append(["имя", "телефон"])
    book.save(tmp_path / "other.xlsx")
    with pytest.raises(reconcile.ListError, match="신청번호"):
        reconcile.read_list(tmp_path / "other.xlsx")


# ------------------------------------------------------------ сверка

def test_compare_by_contract_number(db, tmp_path):
    ok = client(db, tmp_path, "KARIMOV JASUR", "900101")
    contract(db, ok, "261210-0000-0001")
    contract(db, ok, "261211-0000-0002", "b.pdf")                       # два договора — две строки
    wrong = client(db, tmp_path, "ALIMOV RUSTAM", "900214")
    contract(db, wrong, "261212-0000-0003")
    no_contract = client(db, tmp_path, "SODIQOV OTABEK", "881120")
    extra = client(db, tmp_path, "TURSUNOV BEKZOD", "970809")
    contract(db, extra, "261213-0000-0004")
    empty = client(db, tmp_path, "YUSUPOV SANJAR", "911003")
    november = client(db, tmp_path, "RAHIMOV AZIZ", "940622", "2026-11")
    contract(db, november, "261130-0000-0009")
    for n in (1, 2):
        client(db, tmp_path, f"NURMATOV {'AB'[n - 1]}LIM", "950505")
    rows = [row("KARIMOV JASUR", "900101", "261210-0000-0001"), row("KARIMOV JASUR", "900101", "261211-0000-0002"),
            row("ALIMOV RUSTAM", "900215", "261212-0000-0003"), row("SODIQOV OTABEK", "881120", "261214-0000-0005"),
            row("ERGASHEV DILSHOD", "950412", "261215-0000-0006"), row("RAHIMOV AZIZ", "940622", "261130-0000-0009"),
            row("NURMATOV ALIM", "950505", "261216-0000-0007"), row("XODJAEV ALI", "990909", "")]
    res = reconcile.compare(db, reconcile.read_list(xlsx(tmp_path / "l.xlsx", rows)), "2026-12")
    by = {x.number: x for x in res.lines if x.number}
    assert by["261210-0000-0001"].kind == by["261211-0000-0002"].kind == reconcile.OK
    assert by["261212-0000-0003"].kind == reconcile.DIFFERENT and "900214" in by["261212-0000-0003"].text
    x = by["261214-0000-0005"]
    assert (x.kind, x.client_id, x.text) == (reconcile.NO_CONTRACT, no_contract, "клиент есть, договора нет")
    assert by["261215-0000-0006"].kind == reconcile.NO_CLIENT
    assert by["261213-0000-0004"].kind == reconcile.NOT_IN_EXCEL and by["261213-0000-0004"].client_id == extra
    assert by["261130-0000-0009"].kind == reconcile.OK and "2026-11" in by["261130-0000-0009"].text
    two = by["261216-0000-0007"]
    assert two.client_id == 0 and "NURMATOV ALIM" in two.client and "NURMATOV BLIM" in two.client      # не угадываем
    assert [x.client_id for x in res.lines if "в Excel тоже нет" in x.text] == [empty]
    assert res.counts()[reconcile.NO_NUMBER] == 1 and sum(res.counts().values()) == len(res.lines)
    sheet = load_workbook(reconcile.export(res.lines, tmp_path / "out.xlsx")).active
    assert sheet.max_row == len(res.lines) + 1


def test_contract_without_readable_number(db, tmp_path, monkeypatch):
    cid = client(db, tmp_path, "KARIMOV JASUR", "900101")
    f = db.client(cid).folder / "originals" / "scan.pdf"
    Image.new("RGB", (300, 400), "white").save(f)
    doc = db.add_document(cid, "contract", f, original_name="scan.pdf")
    monkeypatch.setattr(contracts, "_ocr_text", lambda *_a: "")
    rows = [reconcile.Row("261210-0000-0001", "k ***** r", "900101")]
    x, = reconcile.compare(db, rows, "2026-12").lines
    assert x.kind == reconcile.NO_NUMBER and x.client_id == cid
    contract_docs.set_number(db, db.documents(cid)[0], "261210-0000-0001")        # вписали вручную
    x, = reconcile.compare(db, rows, "2026-12").lines
    assert x.kind == reconcile.OK
    db.delete_document(doc)
    assert db.meta(f"contract:{doc}") == ""


# ------------------------------------------------------------ два договора

def test_same_number_is_a_copy_other_is_second(db, tmp_path):
    cid = client(db, tmp_path, "KARIMOV JASUR", "900101")
    contract(db, cid, "261210-0000-0001")
    copy = contract(db, cid, "261210-0000-0001", "copy.pdf")
    x, = contract_docs.check_new(db, cid, [copy])
    assert x["kind"] == contract_docs.SAME
    contract_docs.drop(db, cid, x["doc"])
    assert len(db.documents(cid)) == 1 and not x["doc"].path.exists()
    second = contract(db, cid, "261222-0000-0002", "second.pdf")
    x, = contract_docs.check_new(db, cid, [second])
    assert x["kind"] == contract_docs.SECOND and x["old_number"] == "261210-0000-0001"


def test_two_files_at_once(db, tmp_path):
    cid = client(db, tmp_path, "KARIMOV JASUR", "900101")
    ids = [contract(db, cid, "261210-0000-0001"), contract(db, cid, "261210-0000-0001", "b.pdf")]
    assert [x["kind"] for x in contract_docs.check_new(db, cid, ids)] == [contract_docs.SAME]


def test_id_card_is_printed_after_every_contract(db, tmp_path):
    cid = client(db, tmp_path, "KARIMOV JASUR", "900101")
    contract(db, cid, "261222-0000-0002", "second.pdf")
    contract(db, cid, "261210-0000-0001", "first.pdf")
    contract(db, cid, "261210-0000-0001", "copy.pdf")
    a4 = db.client(cid).folder / "ID_front_A4.pdf"
    Image.new("RGB", (300, 400), "white").save(a4)
    db.add_document(cid, BUILTIN_A4, a4, is_processed_scan=1)
    (_c, files, missing), = services.print_plan(db, [cid])
    assert [f.name for f in files] == ["first.pdf", "ID_front_A4.pdf", "second.pdf", "ID_front_A4.pdf"] and not missing
    import pymupdf
    with pymupdf.open(services.build_batch_print(db, [cid], tmp_path / "p.pdf")) as d:
        assert d.page_count == 4
    assert sum(len(docs) for r, docs in services.master_queue(db, cid) if r.code == BUILTIN_A4) == 1   # Master-PDF — одна


def test_route_does_not_add_a_copy(db, tmp_path, monkeypatch):
    from e9pass import hometax
    cid = client(db, tmp_path, "KARIMOV JASUR", "900101")
    contract(db, cid, "261210-0000-0001")
    make_contract(hometax.route_dir(cid) / "KARIMOV JASUR.pdf", name="karimov jasur", number="261210-0000-0001")
    monkeypatch.setattr("e9pass.services.OcrEngine.get", lambda: None)
    res = services.finish_route(db, cid)
    assert res["taken"] == 0 and len(db.documents(cid)) == 1 and "уже был" in res["problems"][0]


# ------------------------------------------------------------ экраны

@pytest.fixture
def app(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_dashboard_filter_by_document(app, db, tmp_path):
    from e9pass.ui.dashboard import DashboardPage
    from e9pass.ui.state import AppState
    a, b = client(db, tmp_path, "KARIMOV JASUR", "900101"), client(db, tmp_path, "ALIMOV RUSTAM", "900214")
    contract(db, a, "261210-0000-0001")
    db.update_client(b, stage="done")
    state = AppState(db)
    state.period = "2026-12"
    page = DashboardPage(state)
    assert state.shown_clients == [a, b]
    page.doc_combo.setCurrentIndex(page.doc_combo.findData("contract"))
    assert state.shown_clients == [b] and page.doc_buttons["yes"].text() == "Есть · 1"
    page.doc_buttons["yes"].click()
    assert state.shown_clients == [a]
    page._set_filter("done")                                               # вместе с этапом
    assert state.shown_clients == [] and page.doc_buttons["no"].text() == "Нет · 1"
    page.doc_reset.click()
    assert state.shown_clients == [b]


def test_contracts_page(app, db, tmp_path, monkeypatch):
    import e9pass.ui.contracts_page as m
    from e9pass.ui.state import AppState

    def now(fn, *args, on_done=None, on_fail=None, on_progress=None, **_k):
        on_done(fn(*args))
    monkeypatch.setattr(m, "run_task", now)
    monkeypatch.setattr(m.QMessageBox, "information", lambda *a: None)
    a = client(db, tmp_path, "KARIMOV JASUR", "900101")
    contract(db, a, "261210-0000-0001")
    state = AppState(db)
    state.period = "2026-12"
    page = m.ContractsPage(state)
    assert page.month.currentText() == "Декабрь 2026 · 1"
    page.take()
    page.take()                                                            # второй раз — без повторов
    assert [r.number for r in page.rows] == ["261210-0000-0001"]
    page.table.item(0, 1).setText("261210 0000 0009".replace(" ", "-"))
    assert contract_docs.read(db, db.documents(a)[0]).number == "261210-0000-0009"
    page.add_files([xlsx(tmp_path / "l.xlsx", [row("KARIMOV JASUR", "900101", "261210-0000-0009")])])
    assert page.stack.currentIndex() == 1 and page.tiles[reconcile.OK].value.text() == "1"
    opened = []
    state.open_client.connect(opened.append)
    page._open_client(0, 0)
    assert opened == [a]
