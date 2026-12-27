from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_editor import MapEditor
from xmap_collision import CollisionBounds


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
        editor.map_collision_groups = {"building.dxm": (1, 1)}
        editor.map_collision_bounds = {"building.dxm": (
            (CollisionBounds((0, 5, 0), (4, 5, 6)),),
            (CollisionBounds((0, 3, 0), (3, 3, 4)),))}
        editor.mode_var.set("Map objects")
        editor._select_map(0)
        assert "SSC entries: 1 + 1" in editor.status_var.get()
        editor._draw_selected_collision_bounds()
        outlines = [editor.canvas.itemcget(item, "outline") for item in editor.canvas.find_all()
                    if editor.canvas.type(item) == "polygon"]
        assert "#3de0cd" in outlines and "#bd91ff" in outlines
        browser = editor.open_object_browser()
        assert browser is not None
        listing = next(child for child in browser.winfo_children()[1].winfo_children()
                       if isinstance(child, ttk.Treeview))
        assert listing.heading("collision")["text"] == "SSC entries"
        assert listing.item("0", "values")[2] == "1 + 1"
    finally:
        editor.destroy()


def test_scan_command_and_log_overlay(tmp_path, monkeypatch):
    try:
        editor = MapEditor()
    except tk.TclError as error:
        pytest.skip(f"Tk unavailable: {error}")
    editor.withdraw()
    try:
        editor.map_source = tmp_path / "Map01.xMap"
        editor.map_instances = [SimpleNamespace(index=0, x=340, y=0, z=-150,
                                                rx=0, ry=0, rz=0, extra=0xFFFFFFFF)]
        editor.map_models = ["building.Dxm"]
        editor.mode_var.set("Map objects")
        editor._select_map(0)
        editor.add_collision_scan()
        assert "groundscan 340 -150 30 0" in editor.script_text.get("1.0", "end")
        lines = ["groundscan: begin x=340.00 z=-150.00 radius=30.00 base_y=0.00 n=7"]
        for iz in range(-3, 4):
            for ix in range(-3, 4):
                lines.append(f"groundscan: sample x={340+ix*10:.2f} z={-150+iz*10:.2f} "
                             "hit=yes y=1.00")
        lines.append("groundscan: end samples=49 hits=49")
        log = tmp_path / "game.log"
        log.write_text("\n".join(lines), encoding="utf-8")
        monkeypatch.setattr("map_editor.filedialog.askopenfilename", lambda **kwargs: str(log))
        editor.import_collision_scan()
        assert editor.collision_scan is not None
        assert len(editor.collision_scan.samples) == 49
        assert "49 hits" in editor.status_var.get()
    finally:
        editor.destroy()
