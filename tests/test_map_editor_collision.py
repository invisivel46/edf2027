from pathlib import Path
import hashlib
import sys
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_editor import MapEditor
from xmap_collision import CollisionBounds
from sgsl import decode, encode_literals
from tests.test_xres import sample_archive, sample_collision_xmap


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
        def scan_lines(x, first_y=1):
            lines = [f"groundscan: begin x={x:.2f} z=-150.00 radius=30.00 base_y=0.00 n=7"]
            for iz in range(-3, 4):
                for ix in range(-3, 4):
                    y = first_y if iz == -3 and ix == -3 else 1
                    lines.append(f"groundscan: sample x={x+ix*10:.2f} z={-150+iz*10:.2f} "
                                 f"hit=yes y={y:.2f}")
            lines.append("groundscan: end samples=49 hits=49")
            return lines
        log = tmp_path / "game.log"
        log.write_text("\n".join(scan_lines(340) + scan_lines(360)), encoding="utf-8")
        monkeypatch.setattr("map_editor.filedialog.askopenfilename", lambda **kwargs: str(log))
        monkeypatch.setattr("map_editor.simpledialog.askinteger", lambda *args, **kwargs: 1)
        editor.import_collision_scan()
        assert editor.collision_scan is not None
        assert editor.collision_scan.x == 340
        assert len(editor.collision_scan.samples) == 49
        assert "scan 1/2: 49 hits" in editor.status_var.get()
        baseline_log = tmp_path / "baseline.log"
        baseline_log.write_text("\n".join(scan_lines(360) + scan_lines(340, first_y=0)), encoding="utf-8")
        monkeypatch.setattr("map_editor.filedialog.askopenfilename", lambda **kwargs: str(baseline_log))
        editor.import_collision_baseline()
        assert editor.collision_baseline is not None
        assert editor.collision_baseline.x == 340
        assert "1 raised" in editor.status_var.get()
        editor._draw_collision_scan()
        fills = [editor.canvas.itemcget(item, "fill") for item in editor.canvas.find_all()
                 if editor.canvas.type(item) == "rectangle"]
        assert "#ea7d3b" in fills
    finally:
        editor.destroy()


def test_model_scale_previews_undo_and_exports_both_assets(tmp_path, monkeypatch):
    try:
        editor = MapEditor()
    except tk.TclError as error:
        pytest.skip(f"Tk unavailable: {error}")
    editor.withdraw()
    try:
        game = tmp_path / "game" / "Map01"
        game.mkdir(parents=True)
        source_map, source_res = game / "Map01.xMap", game / "Map01.xRes"
        source_map.write_bytes(encode_literals(sample_collision_xmap()))
        source_res.write_bytes(encode_literals(sample_archive()))
        editor.map_source = source_map
        editor.map_instances = [SimpleNamespace(index=0, x=10, y=0, z=20,
                                                rx=0, ry=0, rz=0, extra=0xFFFFFFFF)]
        editor.map_models = ["House.Dxm"]
        editor.map_collision_bounds = {"house.dxm": ((CollisionBounds((0.5, 0, 0.5),
                                                                      (0.5, 0, 0.5)),),)}
        from dxm import dxm_profile
        from tests.test_dxm import sample_dxm
        editor.map_profiles = {"house.dxm": dxm_profile(sample_dxm())}
        editor.resource_digest = hashlib.sha256(source_res.read_bytes()).hexdigest()
        editor.project.update(map_asset="Map01/Map01.xMap",
                              map_sha256=hashlib.sha256(source_map.read_bytes()).hexdigest())
        editor.map_selected = 0
        monkeypatch.setattr("map_editor.simpledialog.askstring", lambda *args, **kwargs: "1.5 2 0.5")
        editor.scale_selected_model()
        assert editor._profile_for(0).bounds == (-7.5, 0, -5, 7.5, 40, 5)
        editor.undo_layout()
        assert not editor.project["model_scales"]
        editor.redo_layout()
        assert editor.project["model_scales"] == {"House.Dxm": [1.5, 2, 0.5]}
        target = tmp_path / "export" / "Map01.xMap"
        target.parent.mkdir()
        monkeypatch.setattr("map_editor.filedialog.asksaveasfilename", lambda **kwargs: str(target))
        editor.export_map()
        assert target.is_file() and target.with_suffix(".xRes").is_file()
        assert decode(target.read_bytes()) != decode(source_map.read_bytes())
        assert decode(target.with_suffix(".xRes").read_bytes()) != decode(source_res.read_bytes())
    finally:
        editor.destroy()
