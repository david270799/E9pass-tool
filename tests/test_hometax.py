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
    assert hometax.saving_folder(tmp_path) == str(tmp_path / "Общая папка")
    assert not hometax.extension_installed(tmp_path / "new")


def test_saved_and_leftovers(tmp_path):
    (tmp_path / "25.pdf").write_bytes(b"%PDF-1.4 ... %%EOF\n")
    (tmp_path / "24-1.pdf").write_bytes(b"%PDF-1.4 half")                 # еще пишется
    for n in ("25 (1).pdf", "nhis.pdf", "2025.pdf"):
        (tmp_path / n).write_bytes(b"x")
    f = str(tmp_path)
    assert hometax.is_saved(f, "25") and not hometax.is_saved(f, "24-1") and not hometax.is_saved(f, "23")
    assert not hometax.is_saved(f, "../25") and not hometax.is_saved("", "25")
    assert hometax.leftovers(f) == ["24-1.pdf", "25 (1).pdf", "25.pdf"]
