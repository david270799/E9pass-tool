"""Скан ID: скругленные углы, «Улучшить», настройки редактора сохраняются вместе со сканом."""

import numpy as np
import pytest
from PIL import Image

from e9pass import scan, services
from e9pass.db import BUILTIN_A4, BUILTIN_FRONT, Database


def photo(path):
    img = np.full((700, 1000, 3), (110, 90, 70), np.uint8)
    img[150:550, 200:840] = (225, 228, 226)
    img[250:450, 650:780] = (160, 130, 110)
    img = (img * np.linspace(0.6, 1.0, 1000)[None, :, None]).astype(np.uint8)
    Image.fromarray(img).save(path)
    return path


CORNERS = [(200, 150), (840, 150), (840, 550), (200, 550)]


def test_rounded_corners_are_white_and_card_kept():
    card = Image.new("RGB", (856, 540), (120, 90, 60))
    out = np.array(scan.round_corners(card))
    assert tuple(out[0, 0]) == (255, 255, 255) and tuple(out[-1, -1]) == (255, 255, 255)   # фон в углу → белый
    assert tuple(out[270, 428]) == (120, 90, 60) and tuple(out[0, 428]) == (120, 90, 60)   # сама карта цела


def test_enhance_evens_out_shadow(tmp_path):
    card = scan.warp_perspective(Image.open(photo(tmp_path / "p.jpg")), CORNERS)
    out = np.array(scan.apply_filter(card, scan.FILTER_ENHANCE, 70)).astype(float)
    src = np.array(card).astype(float)
    left, right = (slice(40, 80), slice(20, 60)), (slice(40, 80), slice(-60, -20))
    assert abs(out[left].mean() - out[right].mean()) < abs(src[left].mean() - src[right].mean()) / 2
    assert out.shape == src.shape


def test_scan_settings_saved_and_rescan_not_needed(tmp_path, monkeypatch):
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    db = Database(tmp_path / "db.sqlite3")
    folder = tmp_path / "home" / "periods" / "2026-12" / "c"
    (folder / "originals").mkdir(parents=True)
    cid = db.add_client("2026-12", full_name="KARIMOV JASUR", folder_path=str(folder))
    src = photo(folder / "originals" / "front.jpg")
    db.add_document(cid, BUILTIN_FRONT, src, original_name="front.jpg")
    services.make_id_a4(db, cid, src, CORNERS, scan.FILTER_ENHANCE, 60, 25, rotate=0, manual=True, rounded=True)
    s = services.scan_settings(db.client(cid), "ID_front", src)
    assert s["filter"] == scan.FILTER_ENHANCE and s["margin"] == 25 and s["strength"] == 60
    assert [tuple(c) for c in s["corners"]] == [tuple(map(float, c)) for c in CORNERS]
    assert services.scan_settings(db.client(cid), "ID_front", folder / "other.jpg") is None   # другое фото
    assert len(db.documents_of_type(cid, BUILTIN_A4)) == 1


def test_editor_reopens_with_saved_scan_and_keeps_file(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from e9pass.ui.scan_editor import ScanEditor
    from e9pass.ui.state import AppState
    db = Database(tmp_path / "db.sqlite3")
    folder = tmp_path / "home" / "periods" / "2026-12" / "c"
    (folder / "originals").mkdir(parents=True)
    cid = db.add_client("2026-12", full_name="ISMAILOV JAKHONGIR KHABIBULLO UG", folder_path=str(folder))
    src = photo(folder / "originals" / "front.jpg")
    db.add_document(cid, BUILTIN_FRONT, src, original_name="front.jpg")
    services.make_id_a4(db, cid, src, CORNERS, scan.FILTER_ENHANCE, 60, 25, manual=True)
    a4 = db.documents_of_type(cid, BUILTIN_A4)[0]
    state = AppState(db)
    doc = next(d for d in db.documents(cid) if d.doc_type == BUILTIN_FRONT)
    ed = ScanEditor(state, cid, doc)
    assert ed._filter() == scan.FILTER_ENHANCE and ed.margin.value() == 25 and ed.strength.value() == 60
    assert [tuple(round(v) for v in c) for c in ed.view.corners()] == [tuple(round(v * ed.scale) for v in c) for c in CORNERS]
    ed.name_edit.setText("ISMAILOV JAKHONGIR KHABIBULLO UGLI")   # исправили только ФИО
    ed.apply()
    assert db.client(cid).full_name == "ISMAILOV JAKHONGIR KHABIBULLO UGLI"
    assert db.documents_of_type(cid, BUILTIN_A4)[0].id == a4.id and ed.result_path is None   # скан не пересоздан
    ed2 = ScanEditor(state, cid, doc)
    ed2.margin.setValue(10)                                     # поменяли поля — скан пересоздается
    ed2.apply()
    assert db.documents_of_type(cid, BUILTIN_A4)[0].id != a4.id
    app.processEvents()
