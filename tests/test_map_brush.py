import gc
from pathlib import Path
import sys
import tkinter as tk
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_brush import stroke_samples
from map_editor import MapEditor


def test_brush_spacing_is_continuous_across_drag_events():
    first, carry = stroke_samples((0, 0), (24, 0), 10)
    second, carry = stroke_samples((24, 0), (36, 0), 10, carry)
    third, carry = stroke_samples((36, 0), (36, 10), 10, carry)
    assert first == [(10, 0), (20, 0)]
    assert second == [(30, 0)]
    assert third == [(36, 4)]
    assert carry == 6


def test_brush_rejects_invalid_spacing():
    with pytest.raises(ValueError, match="spacing"):
        stroke_samples((0, 0), (10, 0), 0)


def test_brush_stroke_clones_safe_model_and_undoes_as_one_edit():
    try:
        editor = MapEditor()
    except tk.TclError as error:
        if any(part in str(error).lower() for part in
               ("display", "tcl_findlibrary", "usable tk.tcl")):
            pytest.skip(f"Tk unavailable: {error}")
        raise
    editor.withdraw()
    try:
        editor.map_instances = [SimpleNamespace(index=0, x=0, y=7, z=0,
                                                rx=0, ry=25, rz=0, extra=0xFFFFFFFF)]
        editor.map_models = ["lamp.dxm"]
        editor.safe_templates = {"lamp.dxm": 0}
        editor.model_var.set("lamp.dxm")
        editor.mode_var.set("Map objects")
        editor.brush_var.set(True)
        editor.brush_spacing_var.set("20")
        start_x, start_y = editor._point(0, 0)
        editor.mouse_down(SimpleNamespace(x=start_x, y=start_y))
        editor.mouse_drag(SimpleNamespace(x=start_x + 25 * editor.scale, y=start_y))
        editor.mouse_up(SimpleNamespace(x=start_x + 60 * editor.scale, y=start_y))
        clones = editor.project["map_clones"]
        assert len(clones) == 4
        assert [clone["transform"][0] for clone in clones] == [0, 20, 40, 60]
        assert all(clone["transform"][1] == 7 and clone["transform"][4] == 25
                   for clone in clones)
        editor.undo_layout()
        assert editor.project["map_clones"] == []
        editor.redo_layout()
        assert len(editor.project["map_clones"]) == 4
    finally:
        editor.destroy()
        del editor
        gc.collect()
