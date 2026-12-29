"""Образцы для настройки обрезки: на них не остается данных карты."""

import json
import zipfile

import numpy as np
from PIL import Image

from e9pass import samples
from tests.test_scan import FULL, table_photo


class Engine:
    """«Видит» текст везде, где есть темные строки."""

    def __init__(self, boxes):
        self.boxes = boxes

    def readtext(self, img):
        a = np.array(img.convert("L")).astype(int)
        found = []
        for x1, y1, x2, y2 in self.boxes:
            part = a[y1:y2, x1:x2]
            if part.max() - part.min() > 60:
                found.append(([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], "NGUYEN 950101", 0.9))
        return found


def test_everything_inside_card_is_hidden(tmp_path):
    img = np.array(table_photo(FULL))
    img[700:730, 100:400] = 250                                # подпись рядом с картой
    img[708:722, 120:380] = 20
    src = tmp_path / "ALIMOV RUSTAM.jpg"
    Image.fromarray(img).save(src, quality=95)
    engine = Engine([(420, 290, 760, 330), (90, 695, 410, 735)])
    s = samples.make(engine, src, "front", {"corners": FULL, "rotate": 0})
    out = np.array(s.image).astype(int)
    assert out[200:560, 220:880].std(axis=(0, 1)).max() < 1    # внутри — ровный цвет
    assert out[700:730, 110:390].std() < 40 and not engine.readtext(s.image)
    assert out[300, 125:140].std() > 5                         # кромка карты видна
    path = samples.save_zip([s], tmp_path / "x.zip")
    with zipfile.ZipFile(path) as z:
        assert z.namelist() == ["001.jpg", "corners.json"]
        info = json.loads(z.read("corners.json"))
        assert set(info[0]) == {"file", "side", "size", "manual", "auto"} and "ALIMOV" not in str(info)
        z.extract("001.jpg", tmp_path)
    assert not Image.open(tmp_path / "001.jpg").getexif()


def test_photo_without_sure_card_is_skipped(tmp_path):
    src = tmp_path / "a.jpg"
    Image.new("RGB", (900, 700), (90, 90, 90)).save(src)
    assert samples.make(Engine([]), src, "front") is None
    # рамка есть, но текст вокруг нее — значит, это не вся карта
    Image.fromarray(np.array(table_photo(FULL))).save(src)
    a = np.array(Image.open(src)); a[20:50, 50:600] = 255; a[28:42, 60:590] = 0; a[720:760, 50:600] = 255; a[730:750, 60:590] = 0
    Image.fromarray(a).save(src)
    assert samples.make(Engine([(50, 20, 600, 50), (50, 720, 600, 760)]), src, "front") is None
