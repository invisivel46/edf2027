import gc
from pathlib import Path
import sys
import tkinter as tk

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_editor import MapEditor
from map_mod import compile_script
from wave_timeline import time_x


def test_dragging_wave_retimes_script_and_undo_restores_it():
    try:
        editor = MapEditor()
    except tk.TclError as error:
        if any(part in str(error).lower() for part in
               ("display", "tcl_findlibrary", "usable tk.tcl")):
            pytest.skip(f"Tk unavailable: {error}")
        raise
    editor.withdraw()
    try:
        editor.project["spawns"] = [{"type": "ant", "count": 2, "x": 0, "y": 0,
                                     "z": 0, "delay": 5},
                                    {"type": "spider", "count": 1, "x": 10, "y": 0,
                                     "z": 0, "delay": 10}]
        editor.refresh_tree()
        editor.select(1)
        editor.wait_clear_var.set(True)
        editor.clear_max_var.set("2")
        editor.clear_timeout_var.set("20")
        editor.apply()
        assert editor.project["spawns"][1]["wait_clear"] is True
        assert "waitclear 2 20s\nspawn spider" in compile_script(editor.project)
        timeline = editor.open_wave_timeline()
        editor.update()
        canvas = timeline.canvas
        marker = canvas.find_withtag("wave_0")[0]
        x1, y1, x2, y2 = canvas.coords(marker)
        start_x, y = int((x1 + x2) / 2), int((y1 + y2) / 2)
        end_x = int(time_x(25, timeline.scale_var.get()))
        canvas.event_generate("<Motion>", x=start_x, y=y)
        canvas.event_generate("<Button-1>", x=start_x, y=y)
        canvas.event_generate("<B1-Motion>", x=end_x, y=y)
        canvas.event_generate("<ButtonRelease-1>", x=end_x, y=y)
        editor.update()
        assert editor.project["spawns"][0]["delay"] == 25
        assert editor.delay_var.get() == "25.0"
        script = compile_script(editor.project)
        assert script.index("spawn spider") < script.index("spawn ant")
        assert "wait 10s" in script and "wait 15s" in script
        editor.undo_layout()
        assert editor.project["spawns"][0]["delay"] == 5
        timeline.draw()
        assert canvas.find_withtag("wave_0")
    finally:
        editor.destroy()
        del editor
        gc.collect()


def test_area_wave_inspector_and_timeline_keep_trigger_independent():
    try:
        editor = MapEditor()
    except tk.TclError as error:
        pytest.skip(f"Tk unavailable: {error}")
    editor.withdraw()
    try:
        editor.type_var.set("ant")
        editor.count_var.set("3")
        editor.x_var.set("456")
        editor.y_var.set("0")
        editor.z_var.set("-124")
        editor.delay_var.set("10")
        editor.wait_clear_var.set(True)
        editor.area_trigger_var.set(True)
        editor.trigger_radius_var.set("50")
        editor.spacing_var.set("12")
        editor.add()
        assert editor.project["spawns"][0]["trigger_radius"] == 50
        assert editor.project["spawns"][0]["delay"] == 0
        assert not editor.project["spawns"][0].get("wait_clear", False)
        assert editor.tree.item("0", "values")[2] == "Zone"
        assert editor.project["spawns"][0]["spacing"] == 12
        assert "whennear 456 -124 50 spawn ant 3 456 0 -124 12" in compile_script(editor.project)
        timeline = editor.open_wave_timeline()
        editor.update()
        assert timeline.canvas.find_withtag("select_0")
        assert not timeline.canvas.find_withtag("wave_0")
        with pytest.raises(ValueError, match="cannot be retimed"):
            editor.retime_wave(0, 20)
    finally:
        editor.destroy()
