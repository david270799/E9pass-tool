"""Новая обработка готовых сканов: применить, вернуть, Master-PDF и этап клиента."""

import pytest

from e9pass import rescan, scan, services
from e9pass.db import BUILTIN_A4, BUILTIN_FRONT, Database
from tests.test_scan import BLUE, blue_card


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    return Database(tmp_path / "db.sqlite3")


def client(db, tmp_path, name, manual=True):
    folder = tmp_path / name
    (folder / "originals").mkdir(parents=True)
    src = folder / "originals" / "front.png"
    blue_card(BLUE).save(src)
    cid = db.add_client("2026-12", full_name=name, folder_path=str(folder), stage="done")
    db.add_document(cid, BUILTIN_FRONT, src, original_name="front.png")
    wide = [(x + dx, y + dy) for (x, y), (dx, dy) in zip(BLUE, ((-8, -8), (8, -8), (8, 8), (-8, 8)))]
    trim, scan.AUTO["clean"] = scan.AUTO["clean"], False            # как делала прежняя версия: стол остался по краю
    try:
        services.make_id_a4(db, cid, src, wide if manual else None, scan.FILTER_ORIGINAL, 50, 20, manual=manual)
    finally:
        scan.AUTO["clean"] = trim
    db.set_meta(f"scan_version:{cid}", "1")
    services.build_master(db, cid)
    db.update_client(cid, stage="done")
    return cid


def picture(db, cid):
    return (db.client(cid).folder / "scans" / "ID_front_scan.png").read_bytes()


def test_apply_and_return_previous(db, tmp_path):
    cid = client(db, tmp_path, "ALIMOV RUSTAM")
    before, a4 = picture(db, cid), db.documents_of_type(cid, BUILTIN_A4)[0]
    assert rescan.can_apply(db, cid) and not rescan.is_new(db, cid)
    assert rescan.preview(db, cid).size[0] > 400 and picture(db, cid) == before           # только посмотреть
    assert rescan.apply(db, cid)
    new = picture(db, cid)
    assert new != before and rescan.is_new(db, cid) and not rescan.can_apply(db, cid)
    s = services.scan_settings(db.client(cid), "ID_front", db.documents_of_type(cid, BUILTIN_FRONT)[0].path)
    assert s["margin"] == 20 and s["filter"] == scan.FILTER_ORIGINAL                      # настройки человека сохранены
    c = db.client(cid)
    assert c.stage == "done" and c.master_pdf and db.documents_of_type(cid, BUILTIN_A4)[0].detected_by == a4.detected_by
    assert rescan.swap(db, cid) and picture(db, cid) == before and not rescan.is_new(db, cid)
    assert rescan.swap(db, cid) and picture(db, cid) == new and rescan.is_new(db, cid)
    assert len(db.documents_of_type(cid, BUILTIN_A4)) == 1 and db.client(cid).stage == "done"


def test_apply_to_all_and_back(db, tmp_path):
    ids = [client(db, tmp_path, "ALIMOV RUSTAM"), client(db, tmp_path, "KARIMOV JASUR", manual=False)]
    no_scan = db.add_client("2026-12", full_name="NO SCAN", folder_path=str(tmp_path / "x"))
    before = [picture(db, i) for i in ids]
    assert rescan.apply_many(db, ids)["done"] == ids and not rescan.can_apply(db, no_scan)
    assert rescan.restorable(db, ids + [no_scan]) == ids
    assert rescan.restore_many(db, ids)["done"] == ids and [picture(db, i) for i in ids] == before
    assert rescan.apply_many(db, ids)["done"] == ids and all(rescan.is_new(db, i) for i in ids)


def test_new_scans_are_already_new(db, tmp_path):
    cid = client(db, tmp_path, "ALIMOV RUSTAM")
    services.make_id_a4(db, cid, db.documents_of_type(cid, BUILTIN_FRONT)[0].path)
    assert rescan.is_new(db, cid) and not rescan.can_apply(db, cid)
