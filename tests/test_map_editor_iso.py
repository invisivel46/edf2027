import gc
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dxm import ModelProfile
from map_editor import MapEditor


def _widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _widgets(child)


def test_isometric_view_edits_selected_map_object_with_undo(tmp_path):
    try:
        editor = MapEditor()
    except tk.TclError as error:
        if any(part in str(error).lower() for part in
               ("display", "tcl_findlibrary", "usable tk.tcl")):
            pytest.skip(f"Tk unavailable: {error}")
        raise
    editor.withdraw()
    try:
        editor.map_source = tmp_path / "Map01.xMap"
        editor.map_instances = [SimpleNamespace(x=x, y=0, z=0, rx=0, ry=0, rz=0)
                                for x in (0, 35)]
        editor.map_models = ["building.dxm", "building.dxm"]
        editor.map_profiles = {"building.dxm": ModelProfile((-5, 0, -5, 5, 20, 5), ())}
        editor.mode_var.set("Map objects")
        editor._select_map(0)
        window = editor.open_3d_view()
        assert window is not None
        editor.update()
        canvas = next(child for child in _widgets(window) if isinstance(child, tk.Canvas))
        assert canvas.find_withtag("mapobj_0")
        buttons = {child.cget("text"): child for child in _widgets(window)
                   if isinstance(child, ttk.Button)}
        buttons["Raise 5"].invoke()
        assert editor.project["map_changes"]["0"][1] == 5
        buttons["Rotate +90°"].invoke()
        assert editor.project["map_changes"]["0"][4] == 90
        editor.undo_layout()
        assert editor.project["map_changes"]["0"][4] == 0
        bounds = canvas.bbox("mapobj_1")
        assert bounds is not None
        px, py = (bounds[0] + bounds[2]) // 2, (bounds[1] + bounds[3]) // 2
        canvas.event_generate("<Motion>", x=px, y=py)
        canvas.event_generate("<Button-1>", x=px, y=py)
        editor.update()
        assert editor.map_selected == 1
    finally:
        editor.destroy()
        del editor
        gc.collect()
