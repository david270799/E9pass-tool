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


def wait(app, ready, sec=20):
    import time
    end = time.time() + sec
    while not ready() and time.time() < end:
        app.processEvents()
        time.sleep(.01)
    assert ready()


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
    ed2.apply()                                                 # сохранение идет в фоне
    wait(app, lambda: ed2.result_path)
    assert db.documents_of_type(cid, BUILTIN_A4)[0].id != a4.id
    app.processEvents()


# ------------------------------------------------------------ обрезка: край, магнит, полоска стола, стили

def table_photo(corners, size=(1100, 800)):
    """Светлая карта с «текстом» на темном столе; corners могут выходить за край фото."""
    import cv2
    card = np.full((540, 856, 3), (214, 224, 218), np.uint8)
    cv2.putText(card, "RESIDENCE CARD 950101", (56, 100), 0, 1.5, (40, 45, 60), 4)
    card[150:420, 60:260] = (150, 130, 120)
    for y in range(160, 420, 60):
        card[y:y + 18, 300:640] = (45, 45, 50)
    m = cv2.getPerspectiveTransform(np.float32([[0, 0], [855, 0], [855, 539], [0, 539]]), np.float32(corners))
    img = np.full((size[1], size[0], 3), (112, 84, 60), np.uint8)
    warped = cv2.warpPerspective(card, m, size)
    mask = cv2.warpPerspective(np.full(card.shape[:2], 255, np.uint8), m, size)
    img = np.where(mask[..., None] > 127, warped, img)
    return Image.fromarray(cv2.GaussianBlur(img, (0, 0), 0.8))


FULL = [(120, 140), (930, 90), (965, 600), (155, 650)]
CUT = [(-22, 60), (788, 10), (823, 520), (13, 570)]            # левый край карты не поместился в кадр


def test_card_partly_outside_photo_is_found_and_filled():
    from e9pass.ocr.ocr_engine import find_card_corners
    img = table_photo(CUT)
    pts = find_card_corners(img)
    assert pts is not None and np.linalg.norm(pts - np.float32(CUT), axis=1).max() < 20
    card = np.array(scan.cut_card(img, CUT))
    assert abs(card.shape[1] / card.shape[0] - scan.CARD_RATIO) < 0.01                 # не растянута
    corner = card[4:30, 4:14].reshape(-1, 3).mean(axis=0)
    assert np.abs(corner - (214, 224, 218)).max() < 14                                 # фон карты, а не черное


def test_cut_text_is_reported_instead_of_filled():
    assert not scan.text_is_cut(table_photo(CUT), CUT) and not scan.text_is_cut(table_photo(FULL), FULL)
    deep = [(x - 52, y) for x, y in CUT]                       # край фото проходит по буквам
    assert scan.text_is_cut(table_photo(deep), deep)


def test_magnet_moves_corner_to_card_edge():
    from e9pass.ocr.card_finder import features
    img = features(np.array(table_photo(FULL)))
    for i in range(4):
        pts = [list(p) for p in FULL]
        pts[i][0] += 8
        pts[i][1] -= 7
        assert np.linalg.norm(np.subtract(scan.snap_corner(img, pts, i, 14), FULL[i])) < 2.5
    empty = np.full((800, 1100, 3), 120, np.uint8)
    assert scan.snap_corner(features(empty), FULL, 0, 14) is None


def test_thin_table_strip_is_removed_but_card_is_not_touched():
    wide = [(FULL[0][0] - 7, FULL[0][1] - 6), (FULL[1][0] + 5, FULL[1][1] - 6), (FULL[2][0] + 6, FULL[2][1] + 5),
            (FULL[3][0] - 7, FULL[3][1] + 6)]
    raw = scan.warp_perspective(table_photo(FULL), wide, exact=True)
    out = np.array(scan.warp_perspective(table_photo(FULL), wide, exact=True, trim=True)).astype(int)
    ring = np.ones(out.shape[:2], bool)
    ring[12:-12, 12:-12] = False
    brown = lambda a: ((a[..., 0] - a[..., 2]) > 25)[ring].mean()
    assert brown(np.array(raw).astype(int)) > 0.2 and brown(out) < 0.01
    # карта не искажена: сравниваем со сканом по точной рамке
    exact = np.array(scan.warp_perspective(table_photo(FULL), FULL, exact=True).resize(raw.size)).astype(int)
    assert np.abs(exact - out)[20:-20, 20:-20].mean() < 4
    same = np.array(scan.warp_perspective(table_photo(FULL), FULL, exact=True, trim=True).resize(raw.size)).astype(int)
    assert np.abs(exact - same)[20:-20, 20:-20].mean() < 3


def blue_card(corners, size=(1200, 860)):
    """Похожая на настоящую: скругленные углы, темная полоса сверху и слева, косой узор, белое фото внутри."""
    import cv2
    h, w = 540, 856
    yy, xx = np.mgrid[0:h, 0:w]
    card = np.ones((h, w, 3)) * (150, 190, 230)
    card[:30], card[:, :42] = (40, 80, 170), (55, 100, 180)
    card += (12 * np.sin((xx + yy) / 2.0))[..., None]
    card[90:400, 60:270] = 250
    card = np.clip(card, 0, 255).astype(np.uint8)
    for y in range(120, 420, 60):
        cv2.putText(card, "950101-5123456", (320, y), 0, 1, (40, 45, 70), 2)
    r, mask = 32, np.zeros((h, w), np.uint8)
    cv2.rectangle(mask, (r, 0), (w - r, h), 255, -1)
    cv2.rectangle(mask, (0, r), (w, h - r), 255, -1)
    for x in (r, w - 1 - r):
        for y in (r, h - 1 - r):
            cv2.circle(mask, (x, y), r, 255, -1)
    m = cv2.getPerspectiveTransform(np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]]), np.float32(corners))
    a = cv2.GaussianBlur(cv2.warpPerspective(mask, m, size), (0, 0), .8)[..., None] / 255.0
    ty, tx = np.mgrid[0:size[1], 0:size[0]]
    table = np.ones((size[1], size[0], 3)) * (120, 88, 60) + (10 * np.sin(ty / 3 + np.sin(tx / 50)))[..., None]
    out = cv2.warpPerspective(card, m, size) * a + table * (1 - a)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


BLUE = [(150, 120), (1040, 90), (1075, 690), (170, 720)]


def test_real_looking_card_is_found_by_its_outer_edge():
    from e9pass.ocr.ocr_engine import find_card_corners
    pts = find_card_corners(blue_card(BLUE))
    assert np.linalg.norm(pts - np.float32(BLUE), axis=1).max() < 8       # не по темной полосе внутри карты


def test_blank_photo_has_no_card():
    from e9pass.ocr.ocr_engine import find_card_corners
    assert find_card_corners(Image.new("RGB", (1200, 900), (130, 130, 130))) is None


def test_edges_of_dark_blue_card_get_no_white_patches():
    img = blue_card(BLUE)
    wide = [(142, 113), (1047, 83), (1083, 697), (162, 727)]
    out = np.array(scan.cut_card(img, wide).resize((856, 540))).astype(int)
    top, left = out[2:6, 60:-60], out[60:-60, 2:6]                          # стороны без углов
    for side, color in ((top, (40, 80, 170)), (left, (55, 100, 180))):
        assert np.abs(side.mean(axis=(0, 1)) - color).max() < 16             # своя темная полоса, а не светлая заливка
    # карта не поместилась в кадр: край продолжается ее же цветом
    cut = img.crop((175, 0, 1200, 860))
    pts = [(x - 175, y) for x, y in BLUE]
    assert not scan.text_is_cut(cut, pts)
    out = np.array(scan.cut_card(cut, pts).resize((856, 540))).astype(int)
    assert np.abs(out[100:-100, 1:8].mean(axis=(0, 1)) - (55, 100, 180)).max() < 16


def test_preview_is_rendered_in_background(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from e9pass.ui.scan_editor import ScanEditor
    from e9pass.ui.state import AppState
    db = Database(tmp_path / "db.sqlite3")
    cid = db.add_client("2026-12", full_name="TEST CLIENT", folder_path=str(tmp_path))
    src = tmp_path / "front.png"
    blue_card(BLUE).save(src)
    db.add_document(cid, BUILTIN_FRONT, src, original_name="front.png")
    ed = ScanEditor(AppState(db), cid, db.documents(cid)[0])
    assert ed.rendering                                          # окно уже готово, картинка считается отдельно
    ed.view.grabbed(0)
    for _ in range(5):
        ed.view.dragged(0, ed.view.handles[0].pos())
        ed.update_preview()
    assert ed.again                                              # движения не копятся в очередь
    ed.view.released(0)
    wait(app, lambda: not ed.rendering and not ed.timer.isActive() and not ed.preview.pixmap().isNull())
    ed.reject()


def test_styles_keep_size_and_old_ones_open_as_enhance():
    card = scan.warp_perspective(table_photo(FULL), FULL)
    for mode, _name, _tip in scan.FILTERS:
        assert scan.apply_filter(card, mode, 50).size == card.size
    old = np.array(scan.apply_filter(card, "contrast", 50))
    assert (old == np.array(scan.apply_filter(card, scan.FILTER_ENHANCE, 50))).all()
