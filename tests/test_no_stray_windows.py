"""Ни один экран не открывает лишних маленьких окон (виджет без родителя, показанный до вставки в окно)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QMenu, QToolTip
app = QApplication([])
from e9pass import config
from e9pass.db import Database
from e9pass.ui.state import current_period, save_sync_settings
from e9pass.ui.main_window import MainWindow

stray = []
class Watch(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and obj.isWidgetType() and obj.isWindow() and not isinstance(obj, QMenu):
            if obj.objectName() != "qtooltip_label" and obj.__class__.__name__ not in ("MainWindow", "QDialog", "TrainDialog", "SetupDialog", "ClientDataWindow", "LogoBubble"):
                stray.append(f"{obj.__class__.__name__} {getattr(obj, 'text', lambda: '')()!r}")
        return False
w = Watch(); app.installEventFilter(w)

share = Path(sys.argv[1]); share.mkdir(); save_sync_settings(str(share), "PC-1", False)
db = Database(config.data_dir() / "e9.sqlite3"); p = current_period()
for i, (warn, nreg) in enumerate(((["адрес не найден"], 0), ([], 1), ([], 0))):
    f = config.period_dir(p) / f"c{i}"; f.mkdir(parents=True)
    db.add_client(p, full_name=f"CLIENT {i} TEST", arc_number=f"90010{i}-5123456", warnings=warn,
                  not_registered=nreg, folder_path=str(f))
db.set_meta("sync_computers", '["PC-1", "PC-2"]')
win = MainWindow(db); win.show(); app.processEvents()
ids = [c.id for c in db.clients(p)]
for cid in ids:
    win.state.open_client.emit(cid); app.processEvents()
    win.show_page("dashboard"); app.processEvents()
for key in ("intake", "print", "doctypes", "training", "contracts", "reshoot", "settings", "folders", "dashboard"):
    win.show_page(key); app.processEvents()
dash = win.pages["dashboard"]                     # кнопки главного экрана
dash.select_all(); app.processEvents()
dash.clear_selection(); app.processEvents()
dash._toggle(ids[0], True); dash.refresh(); app.processEvents()
for key, b in dash.filter_buttons.items():
    b.click(); app.processEvents()
dash._shift(1); app.processEvents(); dash._shift(-1); app.processEvents()
win.set_more_open(True); app.processEvents(); win.set_more_open(False); app.processEvents()
win.toggle_sidebar(); app.processEvents(); win.toggle_sidebar(); app.processEvents()
from e9pass.ui.hometax_dialog import SetupDialog
sd = SetupDialog(win); sd.show(); app.processEvents(); sd.close()
win.show_client_data(); app.processEvents(); win.client_data.open_client(ids[0]); app.processEvents()
win.client_data.to_bubble(); app.processEvents(); win.client_data.restore_from_bubble(); app.processEvents()
page = win.pages["settings"]                      # каждый включатель: выключить и вернуть
for cb in page.switches.values():
    cb.click(); app.processEvents(); win.state.open_client.emit(ids[0]); app.processEvents()
    win.show_page("dashboard"); app.processEvents(); cb.click(); app.processEvents()
from e9pass.ui.train_dialog import TrainDialog
from e9pass import training
d = TrainDialog(training.TrainingStore(), win); d.show(); app.processEvents(); d.close()
print("STRAY:", stray)
raise SystemExit(1 if stray else 0)
"""


def test_no_stray_windows(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", E9PASS_HOME=str(tmp_path / "home"),
               HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path / "cfg"), XDG_RUNTIME_DIR=str(tmp_path))
    r = subprocess.run([sys.executable, "-c", SCRIPT, str(tmp_path / "share")], cwd=Path(__file__).resolve().parents[1],
                       env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
