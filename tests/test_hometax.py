"""Выгрузка с Хомтакса: настройки отдельного Chrome и проверка сохраненных файлов."""

import json

from e9pass import hometax
from e9pass.browser_bridge import EXTENSION_ID


def test_preferences_keep_other_settings(tmp_path):
    prefs = tmp_path / "Default" / "Preferences"
    prefs.parent.mkdir()
    prefs.write_text(json.dumps({"profile": {"name": "X"}, "extensions": {"settings": {EXTENSION_ID: {}}}}))
    hometax.write_preferences(tmp_path / "Общая папка", tmp_path)
    data = json.loads(prefs.read_text(encoding="utf-8"))
    assert data["profile"]["name"] == "X" and hometax.extension_installed(tmp_path)
    assert json.loads(data["printing"]["print_preview_sticky_settings"]["appState"])["selectedDestinationId"] == "Save as PDF"
    assert data["savefile"]["default_directory"] == str(tmp_path / "Общая папка")
    assert not hometax.extension_installed(tmp_path / "new")


def test_collect_renames_and_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setattr(hometax, "staging_dir", lambda: tmp_path / "stage")
    (tmp_path / "stage").mkdir()
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    f = tmp_path / "stage" / "clipreport.do.pdf"
    f.write_bytes(b"%PDF-1.4 half")                                        # еще пишется
    assert not hometax.collect(str(inbox), "25")
    f.write_bytes(b"%PDF-1.4 ... %%EOF")
    assert not hometax.collect(str(inbox), "../25") and not hometax.collect("", "25")
    assert hometax.collect(str(inbox), "25") and not f.exists()
    f.write_bytes(b"%PDF-1.4 other %%EOF")
    assert not hometax.collect(str(inbox), "25")                           # уже есть — не затираем
    assert (inbox / "25.pdf").read_bytes() == b"%PDF-1.4 ... %%EOF"
    hometax.begin()
    assert not f.exists()
    png = b"\x89PNG data"
    assert hometax.save_screenshot(str(inbox), "1", png) and not hometax.save_screenshot(str(inbox), "1", png)
    assert hometax.save_screenshot(str(inbox), "1", png + b"2", replace=True)
    assert not hometax.save_screenshot(str(inbox), "../1", png) and not hometax.save_screenshot(str(inbox), "2", b"<html>")
    for n in ("01.pdf", "nhis.pdf", "2025.pdf", "Screenshot 2026-01-01.png"):
        (inbox / n).write_bytes(b"x")
    assert hometax.leftovers(str(inbox)) == ["01.pdf", "25.pdf", "Screenshot 1.png"]


def test_insurance_moves_only_nhis_pdf(tmp_path):
    inbox, down = tmp_path / "inbox", tmp_path / "down"
    inbox.mkdir(), down.mkdir()
    src = down / "nhis-2026122818+cmX8.pdf"
    src.write_bytes(b"%PDF-1.4 ... %%EOF")
    other = down / "passport.pdf"
    other.write_bytes(b"%PDF-1.4 ... %%EOF")
    assert not hometax.collect_insurance(str(inbox), str(other)) and other.exists()
    assert not hometax.collect_insurance("", str(src))
    assert hometax.collect_insurance(str(inbox), str(src)) and not src.exists()
    assert hometax.insurance_leftovers(str(inbox)) == ["nhis.pdf"]
    src.write_bytes(b"%PDF-1.4 other %%EOF")
    assert not hometax.collect_insurance(str(inbox), str(src)) and src.exists()    # прошлая справка не затирается


def test_first_begin_keeps_what_person_printed(tmp_path, monkeypatch):
    monkeypatch.setattr(hometax, "staging_dir", lambda: tmp_path / "stage")
    monkeypatch.setattr(hometax.Path, "home", staticmethod(lambda: tmp_path))
    (tmp_path / "stage").mkdir()
    (tmp_path / "stage" / "신청서.pdf").write_bytes(b"%PDF")
    hometax.begin(first=True)
    assert (tmp_path / "Downloads" / "신청서.pdf").exists() and not list((tmp_path / "stage").iterdir())
