import gc
import json
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from mod_loader_ui import ModLoader


def _widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _widgets(child)


def test_zip_import_scans_and_enables_when_dependencies_available(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display unavailable")
    root.withdraw()
    try:
        for index, (requires, enabled) in enumerate((([], True), (["missing-pack"], False))):
            archive = tmp_path / f"city-{index}.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("city/mod.json", json.dumps({
                    "format": "edf2027-mod-v1", "id": "city-waves", "name": "City Waves",
                    "version": "1.0", "requires": requires,
                }))
                bundle.writestr("city/scripts/mission.cfg", "requiremission M202\nspawn ant 2 10\n")
            loader = ModLoader(root, preferences_file=tmp_path / f"prefs-{index}.json")
            try:
                mods = tmp_path / f"mods-{index}"
                loader.mods_var.set(str(mods))
                button = next(widget for widget in _widgets(loader)
                              if isinstance(widget, ttk.Button) and widget.cget("text") == "Import .zip")
                with patch("mod_loader_ui.filedialog.askopenfilename", return_value=str(archive)):
                    button.invoke()
                deadline = time.monotonic() + 5
                while loader.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                assert not loader.busy
                assert loader.tree.exists("city-waves")
                assert ("city-waves" in loader.enabled) is enabled
                assert (mods / "city-waves" / "scripts" / "mission.cfg").is_file()
                assert loader.tree.selection() == ("city-waves",)
                if index == 0:
                    exported = tmp_path / "shared.zip"
                    export_button = next(widget for widget in _widgets(loader)
                                         if isinstance(widget, ttk.Button) and
                                         widget.cget("text") == "Export .zip")
                    with patch("mod_loader_ui.filedialog.asksaveasfilename", return_value=str(exported)):
                        export_button.invoke()
                    deadline = time.monotonic() + 5
                    while loader.busy and time.monotonic() < deadline:
                        root.update()
                        time.sleep(0.01)
                    assert not loader.busy
                    with zipfile.ZipFile(exported) as bundle:
                        assert "city-waves/mod.json" in bundle.namelist()
                        assert "city-waves/scripts/mission.cfg" in bundle.namelist()
            finally:
                loader.destroy()
                del loader
                gc.collect()
    finally:
        root.destroy()
        gc.collect()
