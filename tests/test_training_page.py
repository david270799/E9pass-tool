"""Страница «Обучение OCR»: фото с рамками полей видно всегда, рамки не теряются."""

import pytest
from PIL import Image

pytest.importorskip("PySide6.QtWidgets")

from e9pass import training  # noqa: E402

REGIONS = {"name": [.3, .4, .7, .5], "arc": [.3, .2, .6, .3]}


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from e9pass.db import Database
    from e9pass.ui.state import AppState
    from e9pass.ui.training_page import TrainingPage
    store = training.TrainingStore()
    ids = []
    for n in range(3):
        f = tmp_path / f"{n}.png"
        Image.new("RGB", (800, 500), (40 * n + 60, 90, 120)).save(f)
        ids.append(store.add_image(f))
        store.set_prediction(ids[-1], "front", name=f"TEST NAME{'ABC'[n]}", arc="900214-5100018", country="UZBEKISTAN",
                             regions=REGIONS)
    monkeypatch.setattr("e9pass.ui.training_page.run_task", lambda *a, **k: None)
    p = TrainingPage(AppState(Database(tmp_path / "db.sqlite3")))
    p.resize(1200, 800)
    p.show()
    app.processEvents()
    p.app, p.ids = app, ids
    yield p
    p.close()


def close(a, b):
    return set(a) == set(b) and all(abs(x - y) < .003 for k in a for x, y in zip(a[k], b[k]))


def test_photo_with_regions_is_shown_again_and_again(page):
    for i in page.ids * 3:                                   # ходим по картам и возвращаемся
        page.show_card(page.store.card(i))
        page.app.processEvents()
        assert page.view.item is not None and not page.view.item.pixmap().isNull()
        assert set(page.view.boxes) == {"name", "arc"}
    page.save_draft()
    assert all(close(page.store.card(i).region_map, REGIONS) for i in page.ids)


def test_region_corner_can_be_dragged(page):
    page.show_card(page.store.card(page.ids[0]))
    corner = page.view.boxes["name"].handles[2]              # правый нижний
    corner.setPos(corner.pos().x() + 80, corner.pos().y() + 25)
    got = page.view.regions()["name"]
    assert abs(got[2] - .8) < .003 and abs(got[3] - .55) < .003 and got[:2] == [.3, .4]
    page.show_card(page.store.card(page.ids[1]))
    assert close({"name": page.store.card(page.ids[0]).region_map["name"]}, {"name": [.3, .4, .8, .55]})


def test_unreadable_photo_does_not_erase_regions(page):
    card = page.store.card(page.ids[0])
    card.path.write_bytes(b"broken")
    page.show_card(card)
    assert page.view.item is None
    page.f_name.setText("NEW NAME")
    page.show_card(page.store.card(page.ids[1]))
    saved = page.store.card(page.ids[0])
    assert saved.name == "NEW NAME" and saved.region_map == REGIONS
    page.show_card(saved)
    page.confirm()
    assert page.store.card(page.ids[0]).status == training.DONE and page.store.card(page.ids[0]).region_map == REGIONS


def test_lost_regions_are_found_again(page, monkeypatch):
    jobs = []
    monkeypatch.setattr("e9pass.ui.training_page.run_task", lambda fn, on_done=None, **k: jobs.append(on_done))
    a, b, _c = page.ids
    for i in (a, b):
        page.store.save_draft(i, "front", name="TEST NAME", arc="900214-5100018", regions={})
    page.show_card(page.store.card(a))
    page.show_card(page.store.card(b))
    assert len(jobs) == 1                                    # по одной карте за раз
    jobs.pop()(REGIONS)                                      # первая уже не на экране — ищем для открытой
    assert page.view.boxes == {} and len(jobs) == 1
    jobs.pop()(REGIONS)
    page.save_draft()
    assert close(page.store.card(b).region_map, REGIONS) and page.store.card(a).region_map == {}
