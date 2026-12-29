"""«Плохие фото ID»: раздача новых фото, возврат старых, список для Excel."""

import pytest
from openpyxl import load_workbook
from PIL import Image

from e9pass import config, reshoot, services
from e9pass.db import BUILTIN_A4, BUILTIN_BACK, BUILTIN_FRONT, Database
from e9pass.reshoot import Photo


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    return Database(tmp_path / "db.sqlite3")


def client(db, name, arc, bad=1, address="", period="2026-12", old=True):
    folder = config.data_dir() / period / name.replace(" ", "_")
    (folder / "originals").mkdir(parents=True)
    cid = db.add_client(period, full_name=name, arc_number=arc, bad_photo=bad, registered_address=address,
                        phone="010-1111-2222", folder_path=str(folder), stage="collected")
    if old:
        for kind, code, scan in (("front", BUILTIN_FRONT, 0), ("back", BUILTIN_BACK, 0), ("a4", BUILTIN_A4, 1)):
            f = folder / "originals" / f"old_{kind}.jpg"
            Image.new("RGB", (60, 40), "red").save(f)
            db.add_document(cid, code, f, original_name=f.name, is_processed_scan=scan)
    return cid


def new_photo(tmp_path, name):
    f = tmp_path / name
    Image.new("RGB", (60, 40), "green").save(f)
    return f


def P(name, kind, **kw):
    return Photo(None, name, kind, **kw)


def test_match_by_number_name_address_and_neighbour(db):
    a = client(db, "KARIMOV JASUR ANVAROVICH", "930705-5100022", address="경상남도 김해시 예시로 12", old=False)
    b = client(db, "ALIMOV RUSTAM", "900214-5100011", old=False)
    ok = client(db, "RAHIMOV AZIZ", "940622-5100077", bad=0, old=False)
    photos = [P("1.jpg", "front", arc="9002145100011"),                                   # номер совпал
              P("2.jpg", "back", address=""),                                             # оборот сразу после лица
              P("3.jpg", "back", address="경상남도 김해시 예시로12"),                        # оборот по адресу
              P("4.jpg", "front", arc="9307055100082", person="KARIMOV JASUR ANVAROVICH"),  # ошибка в цифре
              P("5.jpg", "front", arc="9406225100077"),                                   # фото хорошего клиента
              P("6.jpg", "front", arc="8001015100099"), P("7.jpg", "back", address="서울특별시 다른로 1")]
    reshoot.match(photos, reshoot.flagged(db), db.all_clients())
    assert [p.client for p in photos] == [b, b, a, a, None, None, None]
    assert [p.check for p in photos[:4]] == [False, True, False, True]
    assert photos[4].suggest == ok and "нет в списке" in photos[5].why and "оборот" in photos[6].why


def test_similar_names_are_not_guessed(db):
    client(db, "NGUYEN VAN AN", "950101-5100011", old=False)
    client(db, "NGUYEN VAN ANH", "960101-5100012", old=False)
    photos = [P("1.jpg", "front", arc="", person="NGUYEN VAN AN")]
    reshoot.match(photos, reshoot.flagged(db), db.all_clients())
    assert photos[0].client is None and photos[0].why == "номер ID не читается"


def test_replace_undo_and_finish(db, tmp_path):
    cid = client(db, "ALIMOV RUSTAM", "900214-5100011")
    before = {(d.doc_type, d.original_name) for d in db.documents(cid)}
    reshoot.assign(db, cid, "front", new_photo(tmp_path, "new1.jpg"), "new1.jpg")
    docs = db.documents(cid)
    assert {(d.doc_type, d.original_name) for d in docs} == {(BUILTIN_FRONT, "new1.jpg"), (BUILTIN_BACK, "old_back.jpg")}
    assert all(d.path.exists() for d in docs) and db.client(cid).bad_photo and db.client(cid).stage == "progress"
    # не тот клиент — все как было, фото снова «не узнал»
    assert reshoot.undo(db, cid) and reshoot.pending(db, cid) is None
    assert {(d.doc_type, d.original_name) for d in db.documents(cid)} == before
    assert all(d.path.exists() for d in db.documents(cid))
    item, = reshoot.unknown(db)
    reshoot.assign_unknown(db, item["file"], cid)
    assert reshoot.unknown(db) == [] and reshoot.pending(db, cid)["front"]
    # прислали еще раз: остается последнее, а в запасе — по-прежнему самое старое
    reshoot.assign(db, cid, "front", new_photo(tmp_path, "new2.jpg"), "new2.jpg")
    assert [d.original_name for d in db.documents_of_type(cid, BUILTIN_FRONT)] == ["new2.jpg"]
    assert {o["name"] for o in reshoot.pending(db, cid)["old"]} == {"old_front.jpg", "old_a4.jpg"}
    reshoot.finish(db, cid)
    assert not db.client(cid).bad_photo and reshoot.pending(db, cid) is None and reshoot.flagged(db) == []
    assert not (config.data_dir() / "reshoot" / "old" / str(cid)).exists()


def test_batch_keeps_source_files_and_reports_lost(db, tmp_path, monkeypatch):
    cid = client(db, "ALIMOV RUSTAM", "900214-5100011")

    def fake(_engine, p):
        if p.name == "bad.jpg":
            raise OSError("битый файл")
        p.kind, p.arc = "front", "9002145100011" if p.name == "a.jpg" else "8001015100099"
    monkeypatch.setattr(reshoot, "_read", fake)
    files = [new_photo(tmp_path, n) for n in ("a.jpg", "b.jpg", "bad.jpg")]
    res = reshoot.distribute(db, files + [tmp_path / "text.txt"], engine=object())
    assert (res.placed, res.lost) == (1, 2) and all(f.exists() for f in files)
    assert reshoot.pending(db, cid)["front"] and {x["name"] for x in reshoot.unknown(db)} == {"b.jpg", "bad.jpg"}
    reshoot.forget(db, reshoot.unknown(db)[0]["file"])
    assert len(reshoot.unknown(db)) == 1


def test_list_for_excel_covers_all_months(db, tmp_path):
    client(db, "OLD MONTH", "900214-5100011", period="2026-10", old=False)
    client(db, "NEW MONTH", "910214-5100012", old=False)
    client(db, "GOOD PHOTO", "920214-5100013", bad=0, old=False)
    ws = load_workbook(reshoot.export_list(reshoot.flagged(db), tmp_path / "x.xlsx")).active
    assert [[c.value for c in r] for r in ws] == [["ФИО", "Номер ID", "Телефон"],
                                                  ["NEW MONTH", "910214-5100012", "010-1111-2222"],
                                                  ["OLD MONTH", "900214-5100011", "010-1111-2222"]]
