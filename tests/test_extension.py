"""Расширение Chrome: панели E9pay не должны попадать в печать (договор и справки сохраняются печатью в PDF)."""

from pathlib import Path

EXTENSION = Path(__file__).resolve().parent.parent / "extension"


def test_every_panel_is_hidden_when_printing():
    panels = [f for f in EXTENSION.glob("*.js") if "attachShadow" in f.read_text(encoding="utf-8")]
    assert {f.name for f in panels} >= {"route.js", "kica.js", "nhis.js", "hometax_list.js"}
    for f in panels:
        text = f.read_text(encoding="utf-8")
        assert text.count("attachShadow") == text.count("@media print{:host{display:none!important}}"), f.name
