from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_editor import MapEditor


def test_collision_counts_appear_for_selected_and_browsed_models(tmp_path):
    try:
        editor = MapEditor()
    except tk.TclError as error:
        pytest.skip(f"Tk unavailable: {error}")
    editor.withdraw()
    try:
        editor.map_source = tmp_path / "Map01.xMap"
        editor.map_instances = [SimpleNamespace(index=0, x=10, y=0, z=20,
                                                rx=0, ry=0, rz=0, extra=0xFFFFFFFF)]
        editor.map_models = ["building.Dxm"]
        editor.map_collision_groups = {"building.dxm": (1, 26)}
        editor.mode_var.set("Map objects")
        editor._select_map(0)
        assert "SSC entries: 1 + 26" in editor.status_var.get()
        browser = editor.open_object_browser()
        assert browser is not None
        listing = next(child for child in browser.winfo_children()[1].winfo_children()
                       if isinstance(child, ttk.Treeview))
        assert listing.heading("collision")["text"] == "SSC entries"
        assert listing.item("0", "values")[2] == "1 + 26"
    finally:
        editor.destroy()
