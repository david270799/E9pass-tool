"""Полоска E9pay, напечатанная прежним расширением поверх договора, убирается без следа."""

import shutil
from pathlib import Path

import pymupdf
import pytest

from e9pass import config, hometax, panel_clean, services
from e9pass.db import Database

PANEL = Path(__file__).parent / "fixtures" / "contract_panel.pdf"      # вымышленный договор с полоской, 2 листа


def text(path):
    with pymupdf.open(path) as d:
        return d.page_count, "".join(p.get_text() for p in d)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    return Database(tmp_path / "db.sqlite3")


def client(db, name="TEST CLIENT", stage="done"):
    folder = config.data_dir() / "periods" / "2026-12" / name.replace(" ", "_")
    (folder / "originals").mkdir(parents=True)
    return db.add_client("2026-12", full_name=name, arc_number="900214-5100011", folder_path=str(folder), stage=stage)


def add(db, cid, src, name="TEST CLIENT.pdf"):
    dst = db.client(cid).folder / "originals" / name
    shutil.copy2(src, dst)
    code = next(r.code for r in db.rules() if r.doc_name == "Договор")
    return db.add_document(cid, code, dst, original_name=name, detected_by="имя файла")


def test_strip_keeps_contract_and_drops_empty_page(tmp_path):
    before = text(PANEL)
    assert before[0] == 2 and "E9pay · TEST CLIENT" in before[1]
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    assert panel_clean.strip_panel(PANEL, a) and panel_clean.strip_panel(PANEL, b)
    pages, clean = text(a)
    assert pages == 1 and "E9pay" not in clean and "Пауза" not in clean
    assert "TEST CONTRACT" in clean and "010-0000-0000" in clean and "personal(e9pay)" in clean
    assert a.read_bytes() == b.read_bytes()                   # на всех компьютерах — один и тот же файл
    assert panel_clean.strip_panel(a, b) is None              # чистый файл не трогаем


def test_saved_contracts_are_cleaned_once(db):
    cid = client(db)
    add(db, cid, PANEL)
    services.build_master(db, cid)
    db.update_client(cid, stage="done")
    rep = panel_clean.clean_saved(db)
    assert rep.cleaned == ["TEST CLIENT"] and rep.masters == ["TEST CLIENT"] and not rep.failed
    c, (d,) = db.client(cid), db.documents(cid)
    assert c.stage == "done" and d.original_name == "TEST CLIENT.pdf" and d.doc_type
    assert "E9pay ·" not in text(d.path)[1] and "E9pay ·" not in text(c.master_pdf)[1]
    assert (c.folder / "old" / "TEST CLIENT.pdf").read_bytes() == PANEL.read_bytes()
    assert not panel_clean.clean_saved(db) and len(db.documents(cid)) == 1


def test_clean_copy_from_another_computer_is_not_doubled(db, tmp_path):
    from e9pass.sync import file_sha1
    cid = client(db)
    clean = tmp_path / "clean.pdf"
    panel_clean.strip_panel(PANEL, clean)
    add(db, cid, PANEL)
    db.set_doc_hash(add(db, cid, clean, "TEST CLIENT_2.pdf"), file_sha1(clean))
    panel_clean.clean_saved(db)
    d, = db.documents(cid)
    assert d.path.name == "TEST CLIENT_2.pdf" and d.path.exists()


def test_new_contract_is_saved_clean_even_with_old_extension(db):
    hometax.staging_dir().mkdir(parents=True, exist_ok=True)
    shutil.copy2(PANEL, hometax.staging_dir() / "print.pdf")
    assert hometax.collect_contract(7, "TEST CLIENT")
    saved, = hometax.route_dir(7).glob("*")
    assert saved.name == "TEST CLIENT.pdf" and "E9pay ·" not in text(saved)[1]
