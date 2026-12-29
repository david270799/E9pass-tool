"""Проверка точности OCR, сомнительная разметка и отчет без личных данных."""

import pytest
from PIL import Image

from e9pass import ocr_quality as q
from e9pass import training


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("E9PASS_HOME", str(tmp_path / "home"))
    return training.TrainingStore()


def add(store, tmp_path, n, side="front", **vals):
    f = tmp_path / f"{n}.png"
    Image.new("RGB", (300, 200), (n, 90, 120)).save(f)
    return store.add_image(f, side, training.DONE, **vals)


GOOD = dict(name="ALIMOV RUSTAM", arc="900214-5100018", country="UZBEKISTAN")


def test_compare_tells_what_is_wrong():
    assert q.compare("arc", "900214-5100018", "9002145100018")["state"] == q.OK
    assert q.compare("name", "ALIMOV RUSTAM", "RUSTAM ALIMOV")["kind"] == "слова переставлены"
    assert q.compare("name", "ALIMOV RUSTAM", "ALIMOV RUSTAN") == {"state": q.NEAR, "distance": 1, "kind": "буквы"}
    assert q.compare("name", "ALIMOV RUSTAM", "")["state"] == q.EMPTY
    assert q.compare("address", "경상남도 김해시 예시로 12", "경상남도김해시 예시로12")["state"] == q.OK
    assert q.confusions("name", "ALIMOV RUSTAM", "ALIM0V RUSTAM".replace("0", "Q")) == ["O→Q"]


def test_doubts_find_label_errors(store, tmp_path):
    from e9pass.ocr.front import reg_no_checksum_ok
    good = next(f"900214-51000{i:02d}" for i in range(100) if reg_no_checksum_ok(f"900214-51000{i:02d}"))
    vals = {**GOOD, "arc": good}
    ok = add(store, tmp_path, 1, **vals)
    short = add(store, tmp_path, 2, **{**vals, "arc": "900214-51000"})
    cyr = add(store, tmp_path, 3, **{**vals, "arc": "", "name": "АЛИМОВ RUSTAM"})
    country = add(store, tmp_path, 4, **{**vals, "country": "UZBEKSTAN"})
    back = add(store, tmp_path, 5, "back", address="123 Main street")
    fine = add(store, tmp_path, 6, "back", address="경상남도 김해시 예시로 12")
    d = q.doubtful(store)
    assert set(d) == {short, cyr, country, back} and ok not in d and fine not in d
    assert "11 цифр" in d[short][0] and "не 13" not in d[short][0]


def test_run_scores_and_report_has_no_personal_data(store, tmp_path, monkeypatch):
    for n in range(1, 9):
        add(store, tmp_path, n, name=f"PETROSYAN GEVORG{'AB'[n % 2]}", arc="900214-5100018", country="UZBEKISTAN")
    add(store, tmp_path, 20, "back", address="경상남도 김해시 예시로 12")
    from e9pass.ocr import ocr_engine
    monkeypatch.setattr(ocr_engine.OcrEngine, "get", classmethod(lambda cls: object()))
    monkeypatch.setattr(q, "read_card", lambda _e, c: {"address": "경상남도 김해시 예시로 13"} if c.side == "back" else
                        {"name": c.name.replace("O", "Q", 1), "arc": c.arc, "country": ""})
    r = q.run(store)
    s = r["score"]
    assert s["arc"][q.OK] == 8 and s["name"][q.NEAR] == 8 and s["country"][q.EMPTY] == 8 and s["address"][q.NEAR] == 1
    assert len(q.mistakes(r)) == 9 and q.history()[-1]["cards"] == 9
    text = q.report(store, r)
    assert "O→Q ×8" in text
    for secret in ("PETROS", "GEVORG", "900214", "5100018", "김해", ".png"):
        assert secret not in text
    # проверка начинается с карт, которых не было в обучении
    first = [c for c in q.pick(store)]
    flags = [q.is_check_card(c) for c in first]
    assert flags == sorted(flags, reverse=True)


def test_new_model_must_read_whole_cards_not_worse(store, monkeypatch):
    from e9pass import ocr_trainer as t
    monkeypatch.setattr(t, "toolkit_ready", lambda: True)
    monkeypatch.setattr(t, "prepare_data", lambda *a, **k: {"latin_train": 100, "latin_val": 20})
    monkeypatch.setattr(t, "train_model", lambda key, *_a: "new.onnx")
    monkeypatch.setattr(t, "current_model", lambda key: "old.onnx")
    installed = []
    monkeypatch.setattr(t, "install", lambda *a: installed.append(a[0]))
    for lines, cards, expect in (((.8, .9), (50, 55), True), ((.8, .9), (50, 45), False), ((.8, .8), (50, 60), False)):
        installed.clear()
        monkeypatch.setattr(t, "accuracy", lambda _k, m, v=lines: v[m == "new.onnx"])
        monkeypatch.setattr(t, "whole_cards", lambda *a, v=cards, **k: (*v, 60))
        res = t.train_all(store)
        assert res["latin"]["installed"] is expect and bool(installed) is expect
