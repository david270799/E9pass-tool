"""ФИО и гражданство вводятся только большими буквами — независимо от Caps Lock."""

import pytest

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_typing_pasting_and_undo(app):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit

    from e9pass.ui.widgets import capitals
    e = capitals(QLineEdit("alimov"))
    assert e.text() == "ALIMOV"
    e.setCursorPosition(0)
    QTest.keyClicks(e, "Ab")
    assert e.text() == "ABALIMOV" and e.cursorPosition() == 2          # курсор остается на месте
    e.setCursorPosition(8)
    for ch in " рустам":                                                # русские буквы видны как русские
        app.sendEvent(e, QKeyEvent(QEvent.KeyPress, 0, Qt.NoModifier, ch))
    assert e.text() == "ABALIMOV РУСТАМ"
    app.clipboard().setText("baxtiyorovich\n")
    QTest.keyClick(e, Qt.Key_V, Qt.ControlModifier)
    assert e.text() == "ABALIMOV РУСТАМBAXTIYOROVICH"
    QTest.keyClick(e, Qt.Key_Z, Qt.ControlModifier)                     # отмена работает как обычно
    assert "BAXTI" not in e.text() and e.text().startswith("ABALIMOV")
    e.insert(" kim")                                                    # вставка из меню мыши
    assert e.text().endswith("KIM")


def test_all_name_fields(app, tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit, QStyleOptionViewItem, QWidget

    from e9pass.contracts import ContractData
    from e9pass.db import Database
    from e9pass.ui.client import ClientPage
    from e9pass.ui.contracts_page import ContractsPage
    from e9pass.ui.state import AppState
    db = Database(tmp_path / "db.sqlite3")
    cid = db.add_client("2026-12", full_name="ALIMOV RUSTAM", nationality="uzbekistan", email="a@b.com",
                        folder_path=str(tmp_path), stage="done")
    page = ClientPage(AppState(db))
    page.open(cid)
    assert page.inputs["nationality"].text() == "UZBEKISTAN" and not page._edited()     # само по себе это не правка
    for key in ("full_name", "nationality"):
        page.inputs[key].clear()
        QTest.keyClicks(page.inputs[key], "nguyen van")
        assert page.inputs[key].text() == "NGUYEN VAN"
    page.inputs["email"].clear()
    QTest.keyClicks(page.inputs["email"], "new@mail.com")
    assert page.inputs["email"].text() == "new@mail.com"                                 # почта — как набрали
    page.save_profile()
    assert (db.client(cid).full_name, db.client(cid).nationality) == ("NGUYEN VAN", "NGUYEN VAN")

    contracts = ContractsPage(AppState(db))
    contracts.rows = [ContractData(file="a.pdf")]
    contracts.refresh()
    host = QWidget()
    delegate = contracts.table.itemDelegateForColumn(1)
    editor = delegate.createEditor(host, QStyleOptionViewItem(), contracts.table.model().index(0, 1))
    assert isinstance(editor, QLineEdit)
    QTest.keyClicks(editor, "kim")
    assert editor.text() == "KIM"
