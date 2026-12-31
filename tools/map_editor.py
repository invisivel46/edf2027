"""Visual scenario editor for EDF2027. Run: python tools/map_editor.py"""

from __future__ import annotations

import json
import hashlib
import math
import os
import queue
import re
import struct
import tempfile
import threading
from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

from map_mod import SPAWN_TYPES, build_project_mod, compile_script, formation_offsets, load_project, validate_project
from map_script_check import check_script
from map_brush import stroke_samples
from script_command_palette import ScriptCommandPalette, command_catalog
from wave_timeline import WaveTimeline
from map_history import LayoutHistory
from map_iso import box_faces, camera_axes, iso_point, pan_camera
from game_catalog import mission_map
from map_selection import (ScriptMarker, move_script_marker, move_transforms, rotate_transforms,
                           script_markers, select_rectangle)
from dxm import (ModelProfile, TextureInfo, dds_header, load_map_resource_catalog,
                 point_in_profile, profile_footprint)
from dds_preview import preview_ppm
from dds_paint import BrushStroke, paint_dds
from sgsl import decode
from xres import export_resource_overrides, extract_texture, texture_member
from xmap import read as read_xmap, instances as xmap_instances, instance_models, export_patch
from xmap_collision import (CollisionBounds, collision_footprint,
                            map_collision_bounds, map_collision_groups, model_collision_mesh)
from collision_scan import CollisionScan, collision_scans, compare_collision_scans
from collision_mesh_view import CollisionMeshView


class MapEditor(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("EDF2027 Map Lab")
        self.geometry("1200x760")
        self.minsize(860, 550)
        self.configure(bg="#101923")
        self.project: dict = {"format": "edf2027-map-v1", "name": "New scenario",
                              "mission": "M202", "spawns": [], "script": "", "menu_actions": [],
                              "map_clones": [], "map_removed": [], "model_scales": {}, "bvm_edits": {},
                              "xpath_edits": {}}
        self.path: Path | None = None
        self.game_root: Path | None = None
        self.map_source: Path | None = None
        self.map_data: bytes | None = None
        self.map_instances = []
        self.map_models: list[str] = []
        self.map_collision_groups: dict[str, tuple[int, ...]] = {}
        self.map_collision_bounds: dict[str, tuple[tuple[CollisionBounds, ...], ...]] = {}
        self.collision_scan: CollisionScan | None = None
        self.collision_baseline: CollisionScan | None = None
        self.safe_templates: dict[str, int] = {}
        self.map_profiles: dict[str, ModelProfile] = {}
        self.map_textures: dict[str, TextureInfo] = {}
        self.resource_digest = ""
        self._resource_queue: queue.Queue = queue.Queue()
        self._resource_request = 0
        self._resource_loading = False
        self.map_selected: int | None = None
        self.map_selection: set[int] = set()
        self.box_start: tuple[int, int] | None = None
        self.box_end: tuple[int, int] | None = None
        self.map_drag_start: tuple[float, float] | None = None
        self.map_drag_originals: dict[int, tuple[float, float, float, float, float, float]] = {}
        self.script_drag_marker: ScriptMarker | None = None
        self.script_drag_start: tuple[float, float] | None = None
        self.script_drag_delta = (0.0, 0.0)
        self.brush_cursor: tuple[float, float] | None = None
        self.brush_carry = 0.0
        self.brush_spacing = 35.0
        self.brush_source: int | None = None
        self.brush_count = 0
        self.brush_last: tuple[float, float] | None = None
        self.selected: int | None = None
        self.dragging = False
        self.pan_last: tuple[int, int] | None = None
        self.drag_before: dict | None = None
        self.history = LayoutHistory()
        self._build_busy = False
        self.scale = 0.6  # canvas pixels per game unit
        self.origin = (450.0, 330.0)
        self.name_var = tk.StringVar(value=self.project["name"])
        self.mission_var = tk.StringVar(value=self.project["mission"])
        self.type_var = tk.StringVar(value="ant")
        self.count_var = tk.StringVar(value="1")
        self.x_var = tk.StringVar(value="0")
        self.y_var = tk.StringVar(value="0")
        self.z_var = tk.StringVar(value="0")
        self.delay_var = tk.StringVar(value="0")
        self.spacing_var = tk.StringVar(value="5")
        self.area_trigger_var = tk.BooleanVar(value=False)
        self.trigger_radius_var = tk.StringVar(value="30")
        self.wait_clear_var = tk.BooleanVar(value=False)
        self.clear_max_var = tk.StringVar(value="0")
        self.clear_timeout_var = tk.StringVar(value="0")
        self.rx_var = tk.StringVar(value="0")
        self.ry_var = tk.StringVar(value="0")
        self.rz_var = tk.StringVar(value="0")
        self.object_id_var = tk.StringVar()
        self.model_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Left click to place a spawn. Drag to move. Mouse wheel zooms.")
        self.mode_var = tk.StringVar(value="Scenario")
        self.snap_var = tk.BooleanVar(value=False)
        self.footprints_var = tk.BooleanVar(value=True)
        self.collision_bounds_var = tk.BooleanVar(value=True)
        self.stamp_var = tk.BooleanVar(value=False)
        self.brush_var = tk.BooleanVar(value=False)
        self.brush_spacing_var = tk.StringVar(value="35")
        self._build()
        self.draw()

    def _build(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background="#101923")
        style.configure("TLabel", background="#101923", foreground="#dce8ee")
        style.configure("TButton", padding=5)
        style.configure("Treeview", background="#172632", foreground="#e4f1f2",
                        fieldbackground="#172632", rowheight=25)
        style.map("Treeview", background=[("selected", "#177f91")])
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", padx=12, pady=(12, 8))
        project_bar = ttk.Frame(toolbar)
        project_bar.pack(fill="x")
        map_bar = ttk.Frame(toolbar)
        map_bar.pack(fill="x", pady=(6, 0))
        for label, action in (("City Studio 3D", self.open_city), ("New", self.new), ("Open", self.open), ("Save", self.save),
                              ("Undo", self.undo_layout), ("Redo", self.redo_layout),
                              ("Export .cfg", self.export)):
            ttk.Button(project_bar, text=label, command=action).pack(side="left", padx=(0, 6))
        ttk.Label(project_bar, text="Scenario").pack(side="left", padx=(6, 5))
        ttk.Entry(project_bar, textvariable=self.name_var, width=18).pack(side="left")
        ttk.Label(project_bar, text="Mission").pack(side="left", padx=(12, 5))
        self.mission_choice = ttk.Combobox(project_bar, textvariable=self.mission_var, width=8)
        self.mission_choice.pack(side="left")
        ttk.Label(project_bar, text="Mission 1 = M202").pack(side="left", padx=(6, 0))
        for label, action in (("Game files", self.scan_game), ("Mission map", self.open_mission_map),
                              ("Open .xMap", self.open_xmap),
                              ("Export map", self.export_map), ("Build mod", self.build_mod),
                              ("Mod loader", self.open_mod_loader), ("Fit", self.fit)):
            ttk.Button(map_bar, text=label, command=action).pack(side="left", padx=(0, 6))
        ttk.Label(map_bar, text="View").pack(side="left", padx=(12, 5))
        ttk.Combobox(map_bar, textvariable=self.mode_var, values=("Scenario", "Map objects"),
                     state="readonly", width=12).pack(side="left")
        ttk.Checkbutton(map_bar, text="Snap 10", variable=self.snap_var).pack(side="left", padx=(12, 0))
        ttk.Checkbutton(map_bar, text="Model footprints", variable=self.footprints_var,
                        command=self.draw).pack(side="left", padx=(12, 0))
        ttk.Checkbutton(map_bar, text="Stamp model", variable=self.stamp_var,
                        command=lambda: self.brush_var.set(False) if self.stamp_var.get() else None).pack(
                            side="left", padx=(12, 0))
        self.mode_var.trace_add("write", lambda *_: self.fit())

        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=12)
        canvas_frame = ttk.Frame(body)
        body.add(canvas_frame, weight=5)
        self.canvas = tk.Canvas(canvas_frame, bg="#101d29", highlightthickness=1,
                                highlightbackground="#35505c", cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind("<Button-1>", self.mouse_down)
        self.canvas.bind("<B1-Motion>", self.mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self.mouse_up)
        self.canvas.bind("<MouseWheel>", self.zoom)
        self.canvas.bind("<ButtonPress-2>", self.pan_start)
        self.canvas.bind("<B2-Motion>", self.pan_drag)
        self.canvas.bind("<ButtonRelease-2>", self.pan_end)
        self.canvas.bind("<ButtonPress-3>", self.box_select_start)
        self.canvas.bind("<B3-Motion>", self.box_select_drag)
        self.canvas.bind("<ButtonRelease-3>", self.box_select_end)
        self.canvas.bind("<Button-4>", lambda event: self.zoom_steps(event, 1))
        self.canvas.bind("<Button-5>", lambda event: self.zoom_steps(event, -1))

        side_holder = ttk.Frame(body)
        body.add(side_holder, weight=2)
        side_canvas = tk.Canvas(side_holder, width=420, bg="#101923", highlightthickness=0)
        side_scroll = ttk.Scrollbar(side_holder, orient="vertical", command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scroll.set)
        side_canvas.pack(side="left", fill="both", expand=True)
        side_scroll.pack(side="right", fill="y")
        side = ttk.Frame(side_canvas)
        side_window = side_canvas.create_window((0, 0), window=side, anchor="nw")
        side.bind("<Configure>", lambda _: side_canvas.configure(scrollregion=side_canvas.bbox("all")))
        side_canvas.bind("<Configure>", lambda event: side_canvas.itemconfigure(side_window, width=event.width))
        ttk.Label(side, text="Placements", font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(2, 8))
        self.tree = ttk.Treeview(side, columns=("type", "count", "time", "pos"), show="headings", height=11)
        for key, title, width in (("type", "Type", 85), ("count", "#", 35),
                                  ("time", "At", 45), ("pos", "X, Z", 115)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w")
        self.tree.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", self.tree_select)
        object_lookup = ttk.Frame(side)
        object_lookup.pack(fill="x", pady=(10, 0))
        ttk.Label(object_lookup, text="Map object #").pack(side="left")
        ttk.Entry(object_lookup, textvariable=self.object_id_var, width=9).pack(side="left", padx=7)
        ttk.Button(object_lookup, text="Go to", command=self.go_to_object).pack(side="left")
        ttk.Button(object_lookup, text="Duplicate", command=self.duplicate_map_object).pack(side="left", padx=(6, 0))
        model_lookup = ttk.Frame(side)
        model_lookup.pack(fill="x", pady=(6, 0))
        ttk.Label(model_lookup, text="Model").pack(side="left")
        self.model_choice = ttk.Combobox(model_lookup, textvariable=self.model_var, state="readonly", width=20)
        self.model_choice.pack(side="left", fill="x", expand=True, padx=(7, 5))
        self.model_choice.bind("<<ComboboxSelected>>", lambda _: self.find_model())
        model_actions = ttk.Frame(side)
        model_actions.pack(fill="x", pady=(4, 0))
        ttk.Button(model_actions, text="Find next", command=self.find_model).pack(side="left")
        ttk.Button(model_actions, text="Object browser", command=self.open_object_browser).pack(side="left", padx=(5, 0))
        ttk.Button(model_actions, text="Revert moves", command=self.revert_map_moves).pack(side="left", padx=(5, 0))
        ttk.Button(model_actions, text="Textures…", command=self.open_textures).pack(side="left", padx=(5, 0))
        group_actions = ttk.Frame(side)
        group_actions.pack(fill="x", pady=(6, 0))
        ttk.Button(group_actions, text="Duplicate group", command=self.duplicate_map_group).pack(side="left")
        ttk.Button(group_actions, text="Rotate -90°", command=lambda: self.rotate_map_group(-90)).pack(side="left", padx=(5, 0))
        ttk.Button(group_actions, text="Rotate +90°", command=lambda: self.rotate_map_group(90)).pack(side="left", padx=(5, 0))
        ttk.Button(group_actions, text="3D bounds", command=self.open_3d_view).pack(side="left", padx=(5, 0))
        brush_actions = ttk.Frame(side)
        brush_actions.pack(fill="x", pady=(5, 0))
        ttk.Checkbutton(brush_actions, text="Paint model", variable=self.brush_var,
                        command=lambda: self.stamp_var.set(False) if self.brush_var.get() else None).pack(side="left")
        ttk.Label(brush_actions, text="Spacing").pack(side="left", padx=(12, 5))
        ttk.Entry(brush_actions, textvariable=self.brush_spacing_var, width=7).pack(side="left")
        ttk.Label(brush_actions, text="units · drag on map").pack(side="left", padx=(5, 0))
        collision_actions = ttk.Frame(side)
        collision_actions.pack(fill="x", pady=(5, 0))
        ttk.Button(collision_actions, text="Add collision probe",
                   command=self.add_collision_probe).pack(side="left")
        ttk.Button(collision_actions, text="Add 7×7 scan",
                   command=self.add_collision_scan).pack(side="left", padx=(5, 0))
        ttk.Button(collision_actions, text="Import scan log…",
                   command=self.import_collision_scan).pack(side="left", padx=(5, 0))
        collision_compare = ttk.Frame(side)
        collision_compare.pack(fill="x", pady=(3, 0))
        ttk.Button(collision_compare, text="Compare baseline…",
                   command=self.import_collision_baseline).pack(side="left")
        collision_preview = ttk.Frame(side)
        collision_preview.pack(fill="x", pady=(3, 0))
        ttk.Checkbutton(collision_preview, text="Show selected SSC bounds", variable=self.collision_bounds_var,
                        command=self.draw).pack(side="left")
        ttk.Button(collision_preview, text="3D collision mesh",
                   command=self.open_collision_mesh).pack(side="left", padx=(8, 0))
        ttk.Button(side, text="Scale selected model…",
                   command=self.scale_selected_model).pack(anchor="w", pady=(3, 0))
        fields = ttk.Frame(side)
        fields.pack(fill="x", pady=10)
        for row, (label, var) in enumerate((("Type", self.type_var), ("Count", self.count_var),
                                            ("X", self.x_var), ("Y", self.y_var),
                                            ("Z", self.z_var), ("Delay (s)", self.delay_var),
                                            ("Rot X", self.rx_var), ("Rot Y", self.ry_var),
                                            ("Rot Z", self.rz_var), ("Wave spacing", self.spacing_var))):
            ttk.Label(fields, text=label).grid(row=row, column=0, sticky="w", pady=3)
            if label == "Type":
                widget = ttk.Combobox(fields, textvariable=var, values=SPAWN_TYPES, state="readonly")
            else:
                widget = ttk.Entry(fields, textvariable=var, width=14)
            widget.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=3)
            if label == "Delay (s)":
                self.delay_entry = widget
        fields.columnconfigure(1, weight=1)
        self.wait_clear_check = ttk.Checkbutton(fields, text="Wait for invaders before wave",
                                                variable=self.wait_clear_var)
        self.wait_clear_check.grid(row=10, column=0, columnspan=2, sticky="w", pady=(8, 3))
        for row, label, variable in ((11, "Max remaining", self.clear_max_var),
                                     (12, "Timeout (s; 0 = none)", self.clear_timeout_var)):
            ttk.Label(fields, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(fields, textvariable=variable, width=14).grid(
                row=row, column=1, sticky="ew", padx=(8, 0), pady=3)
        ttk.Checkbutton(fields, text="Trigger this wave near player",
                        variable=self.area_trigger_var).grid(row=13, column=0, columnspan=2,
                                                            sticky="w", pady=(8, 3))
        ttk.Label(fields, text="Area radius").grid(row=14, column=0, sticky="w", pady=3)
        ttk.Entry(fields, textvariable=self.trigger_radius_var, width=14).grid(
            row=14, column=1, sticky="ew", padx=(8, 0), pady=3)
        self.area_trigger_var.trace_add("write", lambda *_: self._update_area_controls())
        actions = ttk.Frame(side)
        actions.pack(fill="x")
        ttk.Button(actions, text="Add", command=self.add).pack(side="left", padx=(0, 5))
        ttk.Button(actions, text="Apply", command=self.apply).pack(side="left", padx=(0, 5))
        ttk.Button(actions, text="Delete", command=self.delete).pack(side="left")
        script_actions = ttk.Frame(side)
        script_actions.pack(fill="x", pady=(4, 0))
        ttk.Button(script_actions, text="Insert zone", command=self.insert_zone).pack(side="left")
        ttk.Button(script_actions, text="Area wave", command=self.insert_area_wave).pack(side="left", padx=(5, 0))
        ttk.Button(script_actions, text="Place object", command=self.insert_object).pack(side="left", padx=(5, 0))
        ttk.Button(script_actions, text="Wave timeline", command=self.open_wave_timeline).pack(side="left", padx=(5, 0))
        ttk.Button(side, text="Insert script area wave",
                   command=lambda: self.insert_area_wave(independent=True)).pack(anchor="w", pady=(4, 0))
        ttk.Button(side, text="Edit mission routes", command=self.open_xpath_editor).pack(anchor="w", pady=(4, 0))
        script_header = ttk.Frame(side)
        script_header.pack(fill="x", pady=(18, 5))
        ttk.Label(script_header, text="Additional console script", font=("Segoe UI", 11, "bold")).pack(side="left")
        ttk.Button(script_header, text="Preview", command=self.preview_script).pack(side="right")
        ttk.Button(script_header, text="Check", command=self.check_script).pack(side="right", padx=(0, 6))
        ttk.Button(script_header, text="Commands", command=self.open_script_commands).pack(side="right", padx=(0, 6))
        ttk.Button(script_header, text="Menu buttons", command=self.open_menu_actions).pack(side="right", padx=(0, 6))
        ttk.Button(script_header, text="Import 3D", command=self.import_3d_placements).pack(side="right", padx=(0, 6))
        self.script_text = tk.Text(side, width=36, height=8, bg="#172632", fg="#e4f1f2",
                                   insertbackground="#e4f1f2", wrap="none", undo=True)
        self.script_text.pack(fill="both", expand=True)
        self.script_text.bind("<FocusOut>", lambda _: self.draw())
        self.script_text.bind("<KeyRelease>", lambda _: self.draw())
        ttk.Label(side, text="Runs after timed placements. Use wait, spawn, god, etc.").pack(anchor="w", pady=5)
        ttk.Label(self, textvariable=self.status_var).pack(anchor="w", padx=12, pady=8)
        self.bind("<Control-s>", lambda _: self.save())
        self.bind("<Control-z>", lambda _: self.undo_layout() if self.focus_get() != self.script_text else None)
        self.bind("<Control-Shift-Z>", lambda _: self.redo_layout() if self.focus_get() != self.script_text else None)
        self.bind("<Delete>", lambda _: self.delete() if self.focus_get() != self.script_text else None)

    def _layout_snapshot(self) -> dict:
        return deepcopy({"spawns": self.project["spawns"],
                         "menu_actions": self.project.get("menu_actions", []),
                         "map_changes": self.project.get("map_changes", {}),
                         "map_clones": self.project.get("map_clones", []),
                         "map_removed": self.project.get("map_removed", []),
                         "model_scales": self.project.get("model_scales", {}),
                         "texture_overrides": self.project.get("texture_overrides", {}),
                         "bvm_edits": self.project.get("bvm_edits", {}),
                         "xpath_edits": self.project.get("xpath_edits", {})})

    def _record_layout(self, before: dict) -> None:
        self.history.record(before, self._layout_snapshot())

    def _restore_layout(self, snapshot: dict, action: str) -> None:
        self.project["spawns"] = snapshot["spawns"]
        self.project["menu_actions"] = snapshot["menu_actions"]
        self.project["map_changes"] = snapshot["map_changes"]
        self.project["map_clones"] = snapshot["map_clones"]
        self.project["map_removed"] = snapshot["map_removed"]
        self.project["model_scales"] = snapshot["model_scales"]
        self.project["texture_overrides"] = snapshot["texture_overrides"]
        self.project["bvm_edits"] = snapshot["bvm_edits"]
        self.project["xpath_edits"] = snapshot["xpath_edits"]
        self.selected = self.map_selected = None
        self.map_selection.clear()
        self.refresh_tree()
        self.draw()
        self.status_var.set(f"{action} layout edit")

    def undo_layout(self) -> None:
        snapshot = self.history.undo(self._layout_snapshot())
        if snapshot is not None:
            self._restore_layout(snapshot, "Undid")

    def redo_layout(self) -> None:
        snapshot = self.history.redo(self._layout_snapshot())
        if snapshot is not None:
            self._restore_layout(snapshot, "Redid")

    def _sync_project(self) -> None:
        self.project["name"] = self.name_var.get().strip()
        self.project["mission"] = self.mission_var.get().strip()
        self.project["script"] = self.script_text.get("1.0", "end-1c")

    def _point(self, x: float, z: float) -> tuple[float, float]:
        return self.origin[0] + x * self.scale, self.origin[1] - z * self.scale

    def _world_raw(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.origin[0]) / self.scale, (self.origin[1] - y) / self.scale

    def _world(self, x: float, y: float) -> tuple[float, float]:
        wx, wz = self._world_raw(x, y)
        if self.snap_var.get():
            return round(wx / 10) * 10, round(wz / 10) * 10
        return round(wx, 1), round(wz, 1)

    city = None

    def open_city(self):
        if self.city:
            self.city.focus()
            return
        if not self.map_source:
            self.open_xmap()
        if not self.map_source:
            return
        self.mode_var.set("Map objects")
        try:
            from city_view import CityView
            self.city = CityView(self)
        except ImportError as error:
            messagebox.showerror("City Studio", f"{error}\nInstall with python -m pip install panda3d")
        except Exception as error:
            messagebox.showerror("City Studio", str(error))

    def draw(self) -> None:
        if self.city:
            self.city.dirty = True
        c = self.canvas
        c.delete("all")
        width, height = c.winfo_width(), c.winfo_height()
        if width < 2 or height < 2:
            return
        step = max(20, 100 * self.scale)
        for x in range(int(self.origin[0] % step), width, int(step)):
            c.create_line(x, 0, x, height, fill="#223744")
        for y in range(int(self.origin[1] % step), height, int(step)):
            c.create_line(0, y, width, y, fill="#223744")
        ox, oy = self.origin
        c.create_line(ox, 0, ox, height, fill="#397a8c", width=2)
        c.create_line(0, oy, width, oy, fill="#397a8c", width=2)
        if self.map_instances and self.mode_var.get() == "Map objects":
            if self.footprints_var.get() and self.map_profiles:
                self._draw_footprints(width, height)
            if self.collision_scan is not None:
                self._draw_collision_scan()
            if self.collision_bounds_var.get():
                self._draw_selected_collision_bounds()
            changed = self.project.get("map_changes", {})
            removed = set(self.project.get("map_removed", []))
            highlighted_model = self.model_var.get()
            for instance in self.map_instances:
                px, py = self._map_point(instance.index)
                if -2 <= px <= width+2 and -2 <= py <= height+2:
                    if instance.index in removed:
                        c.create_line(px-4, py-4, px+4, py+4, fill="#fb6877", width=2)
                        c.create_line(px-4, py+4, px+4, py-4, fill="#fb6877", width=2)
                    elif str(instance.index) in changed:
                        c.create_oval(px-2, py-2, px+2, py+2, fill="#fca43a", outline="")
                    elif highlighted_model and self.map_models[instance.index] == highlighted_model:
                        c.create_oval(px-3, py-3, px+3, py+3, fill="#6ee9e0", outline="")
                    else:
                        c.create_line(px, py, px+1, py, fill="#506b76")
            for index in range(len(self.map_instances), self._map_total()):
                px, py = self._map_point(index)
                if -8 <= px <= width+8 and -8 <= py <= height+8:
                    c.create_polygon(px, py-6, px+6, py, px, py+6, px-6, py,
                                     fill="#a9bcff", outline="#eef3ff")
            for index in self.map_selection:
                px, py = self._map_point(index)
                c.create_oval(px-8, py-8, px+8, py+8, outline="#3de0cd", width=2)
                profile = self._profile_for(index)
                if self.footprints_var.get() and profile:
                    polygon = [value for x, z in profile_footprint(profile, self._map_transform(index))
                               for value in self._point(x, z)]
                    c.create_polygon(*polygon, fill="", outline="#3de0cd", width=2)
            if self.map_selected is not None:
                px, py = self._map_point(self.map_selected)
                c.create_text(px+12, py-14, anchor="w", text=f"object #{self.map_selected}", fill="#3de0cd")
            if self.box_start is not None and self.box_end is not None:
                x1, y1 = self.box_start
                x2, y2 = self.box_end
                c.create_rectangle(x1, y1, x2, y2, outline="#6ee9a1", dash=(5, 3))
        if self.mode_var.get() == "Scenario":
            for marker in script_markers(self.script_text.get("1.0", "end-1c")):
                dx, dz = self.script_drag_delta if marker == self.script_drag_marker else (0, 0)
                x, z = marker.x + dx, marker.z + dz
                if marker.kind in ("waitnear", "whennear"):
                    radius = marker.radius
                    px, py = self._point(x, z)
                    r = radius * self.scale
                    color = "#6ee9a1" if marker.kind == "waitnear" else "#ffbd69"
                    c.create_oval(px-r, py-r, px+r, py+r, outline=color, width=2, dash=(5, 3))
                    c.create_oval(px-5, py-5, px+5, py+5, fill=color, outline="#101d29")
                    c.create_text(px+r+6, py, anchor="w", text=f"{marker.label} r{radius:g} · line {marker.line}", fill=color)
                elif marker.kind == "place":
                    px, py = self._point(x, z)
                    hx, hy = self._script_marker_handle(marker, x, z)
                    c.create_line(px, py, hx, hy, fill="#a9bcff")
                    c.create_rectangle(hx-6, hy-6, hx+6, hy+6, outline="#a9bcff", width=2)
                    c.create_text(hx+10, hy-10, anchor="w", text=f"{marker.label} · line {marker.line}", fill="#a9bcff")
                elif marker.kind == "spawn":
                    px, py = self._point(x, z)
                    hx, hy = self._script_marker_handle(marker, x, z)
                    c.create_line(px, py, hx, hy, fill="#fca43a")
                    c.create_polygon(hx, hy-8, hx+8, hy+6, hx-8, hy+6,
                                     fill="#fca43a", outline="#101d29", width=2)
                    c.create_text(hx+12, hy-12, anchor="w", text=f"{marker.label} · line {marker.line}", fill="#fca43a")
        palette = {"ant": "#fca43a", "spider": "#db6ac5", "ufo": "#58d6ec",
                   "hector": "#e96b6b", "civilian": "#a6d96a"}
        for i, spawn in enumerate(self.project["spawns"]):
            x, y = self._point(spawn["x"], spawn["z"])
            color = next((v for k, v in palette.items() if spawn["type"].startswith(k)), "#f4d87a")
            if i == self.selected and spawn["count"] > 1:
                offsets = formation_offsets(spawn["count"], spawn.get("spacing", 5))
                outer = max(math.hypot(dx, dz) for dx, dz in offsets) * self.scale
                c.create_oval(x-outer, y-outer, x+outer, y+outer,
                              outline=color, dash=(2, 4))
                if len(offsets) <= 80:
                    for dx, dz in offsets:
                        px, py = self._point(spawn["x"] + dx, spawn["z"] + dz)
                        c.create_oval(px-2, py-2, px+2, py+2, fill=color, outline="")
            if "trigger_radius" in spawn:
                r = spawn["trigger_radius"] * self.scale
                c.create_oval(x-r, y-r, x+r, y+r, outline="#ffbd69", width=2, dash=(5, 3))
            radius = 11 if i == self.selected else 8
            c.create_oval(x-radius, y-radius, x+radius, y+radius, fill=color,
                          outline="#ffffff" if i == self.selected else "#101d29", width=2)
            c.create_text(x+13, y-12, anchor="w", text=f"{spawn['type']} ×{spawn['count']} · s{spawn.get('spacing', 5):g}",
                          fill="#dce8ee", font=("Segoe UI", 9))
        c.create_rectangle(0, 0, min(width, 475), 24, fill="#101923", outline="")
        c.create_text(10, 12, anchor="w", text="X →   Z ↑   •   .xRes model footprints",
                      fill="#dce8ee", font=("Segoe UI", 10))

    def _draw_collision_scan(self) -> None:
        scan = self.collision_scan
        if scan is None:
            return
        changes = (compare_collision_scans(self.collision_baseline, scan)
                   if self.collision_baseline is not None else None)
        hits = [sample.y for sample in scan.samples if sample.hit]
        low, high = (min(hits), max(hits)) if hits else (0.0, 0.0)
        half_cell = scan.radius * self.scale / 6
        for index, sample in enumerate(scan.samples):
            px, py = self._point(sample.x, sample.z)
            if changes is not None:
                color = {"raised": "#ea7d3b", "lowered": "#317bd0", "added": "#55d09c",
                         "removed": "#d35c80", "same": "#42515b"}[changes[index].kind]
            elif sample.hit:
                fraction = (sample.y - low) / (high - low) if high > low else 0.5
                color = f"#{int(38 + 174 * fraction):02x}{int(130 - 52 * fraction):02x}{int(196 - 127 * fraction):02x}"
            else:
                color = "#813a45"
            self.canvas.create_rectangle(px-half_cell, py-half_cell, px+half_cell, py+half_cell,
                                         fill=color, outline="#14242b")

    def _draw_selected_collision_bounds(self) -> None:
        index = self.map_selected
        if index is None or index in self.project.get("map_removed", []):
            return
        source = (index if index < len(self.map_instances) else
                  self.project["map_clones"][index - len(self.map_instances)]["source_index"])
        groups = self.map_collision_bounds.get(self.map_models[source].casefold(), ())
        transform = self._map_transform(index)
        factor = self._model_scale(self.map_models[source])
        for group_index, group in enumerate(groups):
            color = "#3de0cd" if group_index == 0 else "#bd91ff"
            for bounds in group:
                bounds = CollisionBounds(tuple(value * factor[axis]
                                               for axis, value in enumerate(bounds.center)),
                                         tuple(value * factor[axis]
                                               for axis, value in enumerate(bounds.half)))
                polygon = [coordinate for x, z in collision_footprint(bounds, transform)
                           for coordinate in self._point(x, z)]
                self.canvas.create_polygon(*polygon, fill="", outline=color, width=2,
                                           dash=() if group_index == 0 else (4, 3))

    def _profile_for(self, index: int) -> ModelProfile | None:
        if index < len(self.map_instances):
            model = self.map_models[index]
        else:
            source = self.project["map_clones"][index - len(self.map_instances)]["source_index"]
            model = self.map_models[source]
        profile = self.map_profiles.get(model.casefold())
        factor = self._model_scale(model)
        if profile is None or factor == (1, 1, 1):
            return profile
        return ModelProfile(tuple(value * factor[index % 3]
                                  for index, value in enumerate(profile.bounds)),
                            tuple((x * factor[0], z * factor[2]) for x, z in profile.outline))

    def _model_scale(self, model: str) -> tuple[float, float, float]:
        from xmap_collision import scale_axes
        return scale_axes(next((factor for name, factor in self.project.get("model_scales", {}).items()
                                if name.casefold() == model.casefold()), 1))

    def _draw_footprints(self, width: int, height: int) -> None:
        removed = set(self.project.get("map_removed", []))
        for index in range(self._map_total()):
            if index in removed:
                continue
            profile = self._profile_for(index)
            if not profile:
                continue
            bounds = profile.bounds
            size_x, size_z = bounds[3] - bounds[0], bounds[5] - bounds[2]
            if size_x * size_z < 4 or max(size_x, size_z) * self.scale < 2:
                continue
            polygon = [value for x, z in profile_footprint(profile, self._map_transform(index))
                       for value in self._point(x, z)]
            xs, ys = polygon[0::2], polygon[1::2]
            if max(xs) < 0 or min(xs) > width or max(ys) < 0 or min(ys) > height:
                continue
            height_units = bounds[4] - bounds[1]
            color = "#243e49" if height_units < 2 else "#405963" if height_units < 15 else "#6d6570"
            self.canvas.create_polygon(*polygon, fill=color, outline="#39515d", width=1)

    def _hit(self, x: float, y: float) -> int | None:
        for i in range(len(self.project["spawns"])-1, -1, -1):
            px, py = self._point(self.project["spawns"][i]["x"], self.project["spawns"][i]["z"])
            if (px-x)**2 + (py-y)**2 < 16**2:
                return i
        return None

    def mouse_down(self, event: tk.Event) -> None:
        if self.mode_var.get() == "Map objects":
            if self.brush_var.get():
                self.brush_start(event.x, event.y)
                return
            if self.stamp_var.get():
                self.stamp_map_object(event.x, event.y)
                return
            self._select_map_at(event.x, event.y)
            self.dragging = self.map_selected is not None
            self.drag_before = self._layout_snapshot() if self.dragging else None
            if self.dragging:
                self.map_drag_start = self._world_raw(event.x, event.y)
                self.map_drag_originals = {index: self._map_transform(index)
                                           for index in self.map_selection}
            return
        marker = self._hit_script_marker(event.x, event.y)
        if marker is not None:
            self.script_drag_marker = marker
            self.script_drag_start = self._world_raw(event.x, event.y)
            self.script_drag_delta = (0.0, 0.0)
            self.script_text.mark_set("insert", f"{marker.line}.0")
            self.script_text.see(f"{marker.line}.0")
            self.status_var.set(f"Dragging {marker.kind} on script line {marker.line}.")
            return
        hit = self._hit(event.x, event.y)
        if hit is None:
            self.x_var.set(str(self._world(event.x, event.y)[0]))
            self.z_var.set(str(self._world(event.x, event.y)[1]))
            self.add()
        else:
            self.select(hit)
        self.dragging = True
        self.drag_before = self._layout_snapshot()

    def mouse_drag(self, event: tk.Event) -> None:
        if self.mode_var.get() == "Map objects":
            if self.brush_cursor is not None:
                self.brush_drag(event.x, event.y)
                return
            if self.dragging and self.map_drag_start is not None:
                x, z = self._world_raw(event.x, event.y)
                dx, dz = x - self.map_drag_start[0], z - self.map_drag_start[1]
                if self.snap_var.get():
                    dx, dz = round(dx / 10) * 10, round(dz / 10) * 10
                changed = move_transforms(self.map_drag_originals, dx, dz)
                for index, transform in changed.items():
                    if index < len(self.map_instances):
                        self.project.setdefault("map_changes", {})[str(index)] = transform
                    else:
                        self.project["map_clones"][index - len(self.map_instances)]["transform"] = transform
                if self.map_selected is not None:
                    self.x_var.set(str(changed[self.map_selected][0]))
                    self.z_var.set(str(changed[self.map_selected][2]))
                self.draw()
            return
        if self.script_drag_marker is not None and self.script_drag_start is not None:
            x, z = self._world_raw(event.x, event.y)
            dx, dz = x - self.script_drag_start[0], z - self.script_drag_start[1]
            if self.snap_var.get():
                dx, dz = round(dx / 10) * 10, round(dz / 10) * 10
            self.script_drag_delta = (dx, dz)
            self.draw()
            return
        if self.dragging and self.selected is not None:
            x, z = self._world(event.x, event.y)
            self.project["spawns"][self.selected].update(x=x, z=z)
            self.x_var.set(str(x)); self.z_var.set(str(z))
            self.refresh_tree()
            self.draw()

    def mouse_up(self, event: tk.Event) -> None:
        if self.script_drag_marker is not None:
            marker = self.script_drag_marker
            dx, dz = self.script_drag_delta
            if dx or dz:
                start, end = f"{marker.line}.0", f"{marker.line}.end"
                old_line = self.script_text.get(start, end)
                try:
                    new_line = move_script_marker(old_line, marker, marker.x + dx, marker.z + dz)
                    old_auto = self.script_text.cget("autoseparators")
                    self.script_text.configure(autoseparators=False)
                    self.script_text.edit_separator()
                    self.script_text.delete(start, end)
                    self.script_text.insert(start, new_line)
                    self.script_text.edit_separator()
                    self.script_text.configure(autoseparators=old_auto)
                    self.status_var.set(f"Moved script line {marker.line} to X={marker.x + dx:g}, Z={marker.z + dz:g}.")
                except ValueError as error:
                    self.status_var.set(str(error))
            self.script_drag_marker = None
            self.script_drag_start = None
            self.script_drag_delta = (0.0, 0.0)
            self.draw()
            return
        if self.brush_cursor is not None:
            self.brush_drag(event.x, event.y)
            if self.drag_before is not None:
                self._record_layout(self.drag_before)
            self.drag_before = None
            self.brush_cursor = None
            self.brush_source = None
            self.brush_last = None
            if self.brush_count:
                self._select_map(self._map_total() - 1)
                self.status_var.set(f"Painted {self.brush_count} map objects in one undoable stroke.")
            return
        if self.drag_before is not None:
            self._record_layout(self.drag_before)
        self.drag_before = None
        self.dragging = False
        self.map_drag_start = None
        self.map_drag_originals = {}

    def _hit_script_marker(self, x: float, y: float) -> ScriptMarker | None:
        if self.mode_var.get() != "Scenario":
            return None
        closest = None
        distance = 14 ** 2
        for marker in script_markers(self.script_text.get("1.0", "end-1c")):
            px, py = self._script_marker_handle(marker, marker.x, marker.z)
            current = (px - x) ** 2 + (py - y) ** 2
            if current < distance:
                closest, distance = marker, current
        return closest

    def _script_marker_handle(self, marker: ScriptMarker, x: float, z: float) -> tuple[float, float]:
        px, py = self._point(x, z)
        if marker.kind == "place":
            return px - 16, py - 16
        if marker.kind == "spawn":
            return px + 16, py + 16
        return px, py

    def box_select_start(self, event: tk.Event) -> None:
        if self.mode_var.get() == "Map objects" and self.map_instances:
            self.box_start = self.box_end = (event.x, event.y)
            self.draw()

    def box_select_drag(self, event: tk.Event) -> None:
        if self.box_start is not None:
            self.box_end = (event.x, event.y)
            self.draw()

    def box_select_end(self, event: tk.Event) -> None:
        if self.box_start is None:
            return
        x1, y1 = self.box_start
        self.box_start = self.box_end = None
        wx1, wz1 = self._world_raw(x1, y1)
        wx2, wz2 = self._world_raw(event.x, event.y)
        self.map_selection = select_rectangle(
            [(self._map_position(index)[0], self._map_position(index)[2])
             for index in range(self._map_total())], (wx1, wz1, wx2, wz2))
        if self.map_selection:
            self._select_map(min(self.map_selection), keep_selection=True)
            self.status_var.set(f"Selected {len(self.map_selection)} map objects. Drag one to move the group.")
        else:
            self.map_selected = None
            self.status_var.set("No map objects in the selected area.")
            self.draw()

    def pan_start(self, event: tk.Event) -> None:
        self.pan_last = (event.x, event.y)

    def pan_drag(self, event: tk.Event) -> None:
        if self.pan_last is None:
            return
        self.origin = (self.origin[0] + event.x - self.pan_last[0],
                       self.origin[1] + event.y - self.pan_last[1])
        self.pan_last = (event.x, event.y)
        self.draw()

    def pan_end(self, _: tk.Event) -> None:
        self.pan_last = None

    def zoom(self, event: tk.Event) -> None:
        self.zoom_steps(event, 1 if event.delta > 0 else -1)

    def zoom_steps(self, event: tk.Event, direction: int) -> None:
        wx, wz = self._world_raw(event.x, event.y)
        self.scale = max(0.08, min(8.0, self.scale * (1.2 if direction > 0 else 1 / 1.2)))
        self.origin = (event.x - wx * self.scale, event.y + wz * self.scale)
        self.draw()

    def fit(self) -> None:
        if self.mode_var.get() == "Map objects" and self.map_instances:
            positions = [self._map_position(index) for index in range(self._map_total())]
            xs, zs = [s[0] for s in positions], [s[2] for s in positions]
        else:
            spawns = self.project["spawns"]
            xs, zs = [s["x"] for s in spawns], [s["z"] for s in spawns]
        if xs:
            self.scale = min(2.0, max(0.08, min((self.canvas.winfo_width()-100) / max(200, max(xs)-min(xs)),
                                               (self.canvas.winfo_height()-100) / max(200, max(zs)-min(zs)))))
            self.origin = (self.canvas.winfo_width()/2 - (min(xs)+max(xs))/2*self.scale,
                           self.canvas.winfo_height()/2 + (min(zs)+max(zs))/2*self.scale)
        else:
            self.scale = 0.6
            self.origin = (self.canvas.winfo_width()/2, self.canvas.winfo_height()/2)
        self.draw()

    def refresh_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, s in enumerate(self.project["spawns"]):
            self.tree.insert("", "end", iid=str(i), values=(s["type"], s["count"],
                             "Zone" if "trigger_radius" in s else f"{s.get('delay', 0):g}s",
                             f"{s['x']:g}, {s['z']:g}"))
        if self.selected is not None and self.selected < len(self.project["spawns"]):
            self.tree.selection_set(str(self.selected))

    def _update_area_controls(self) -> None:
        enabled = self.area_trigger_var.get()
        if enabled:
            self.delay_var.set("0")
            self.wait_clear_var.set(False)
        self.delay_entry.configure(state="disabled" if enabled else "normal")
        self.wait_clear_check.configure(state="disabled" if enabled else "normal")

    def select(self, index: int) -> None:
        self.selected = index
        s = self.project["spawns"][index]
        for var, key in ((self.type_var, "type"), (self.count_var, "count"),
                         (self.x_var, "x"), (self.y_var, "y"), (self.z_var, "z"),
                         (self.delay_var, "delay")):
            var.set(str(s.get(key, 0)))
        self.wait_clear_var.set(s.get("wait_clear", False))
        self.clear_max_var.set(str(s.get("clear_max_remaining", 0)))
        self.clear_timeout_var.set(str(s.get("clear_timeout", 0)))
        self.spacing_var.set(str(s.get("spacing", 5)))
        self.trigger_radius_var.set(str(s.get("trigger_radius", 30)))
        self.area_trigger_var.set("trigger_radius" in s)
        if self.tree.exists(str(index)) and self.tree.selection() != (str(index),):
            self.tree.selection_set(str(index))
        self.draw()

    def tree_select(self, _: tk.Event) -> None:
        selection = self.tree.selection()
        if selection and int(selection[0]) != self.selected:
            self.select(int(selection[0]))

    def _form(self) -> dict | None:
        try:
            item = {"type": self.type_var.get(), "count": int(self.count_var.get()),
                    "x": float(self.x_var.get()), "y": float(self.y_var.get()),
                    "z": float(self.z_var.get()), "delay": float(self.delay_var.get())}
            spacing = float(self.spacing_var.get())
            if not math.isfinite(spacing) or not 0.5 <= spacing <= 100:
                raise ValueError("Wave spacing must be 0.5..100")
            if spacing != 5:
                item["spacing"] = spacing
            if self.area_trigger_var.get():
                radius = float(self.trigger_radius_var.get())
                if not math.isfinite(radius) or not 0.1 <= radius <= 100000:
                    raise ValueError("Area radius must be 0.1..100000")
                item["delay"] = 0
                item["trigger_radius"] = radius
            elif self.wait_clear_var.get():
                item.update(wait_clear=True, clear_max_remaining=int(self.clear_max_var.get()),
                            clear_timeout=float(self.clear_timeout_var.get()))
            return item
        except ValueError as error:
            messagebox.showerror("Invalid placement", str(error) if str(error).startswith(("Area radius", "Wave spacing")) else
                                 "Count, coordinates, and clear-wave values must be numbers.")
            return None

    def add(self) -> None:
        if self.mode_var.get() == "Map objects":
            messagebox.showinfo("Map objects", "Select and move an existing map object, then export the map asset.")
            return
        item = self._form()
        if item is None:
            return
        before = self._layout_snapshot()
        self.project["spawns"].append(item)
        self._record_layout(before)
        self.refresh_tree()
        self.select(len(self.project["spawns"])-1)
        self.status_var.set("Added spawn. Save the project to keep your edits.")

    def open_script_commands(self) -> ScriptCommandPalette:
        def number(variable: tk.StringVar) -> float:
            try:
                value = float(variable.get())
                return value if math.isfinite(value) and -100000 <= value <= 100000 else 0.0
            except ValueError:
                return 0.0

        try:
            count = max(1, min(2000, int(self.count_var.get())))
        except ValueError:
            count = 1
        spacing = number(self.spacing_var)
        if not 0.5 <= spacing <= 100:
            spacing = 5
        commands = command_catalog(number(self.x_var), number(self.y_var), number(self.z_var),
                                   self.type_var.get() if self.type_var.get() in SPAWN_TYPES else "ant",
                                   count, self.mission_var.get() if re.fullmatch(r"M\d{3}", self.mission_var.get())
                                   else "M202", spacing)
        return ScriptCommandPalette(self, commands, self.insert_script_command)

    def open_menu_actions(self) -> tk.Toplevel:
        """Edit buttons shown in the game's F1 Map Lab section for this pack."""
        window = tk.Toplevel(self)
        window.title("Map Lab · in-game menu buttons")
        window.geometry("630x480")
        frame = ttk.Frame(window, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Each button runs its script in the selected mission. "
                  "Add up to eight buttons per pack.", wraplength=580).pack(anchor="w")
        listing = tk.Listbox(frame, height=7, exportselection=False)
        listing.pack(fill="x", pady=(10, 8))
        label_var = tk.StringVar()
        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Label(row, text="Button label").pack(side="left")
        ttk.Entry(row, textvariable=label_var).pack(side="left", fill="x", expand=True, padx=(9, 0))
        ttk.Label(frame, text="Console script").pack(anchor="w", pady=(10, 3))
        script = tk.Text(frame, height=10, undo=True, wrap="none")
        script.pack(fill="both", expand=True)
        def actions() -> list[dict]:
            return self.project.setdefault("menu_actions", [])

        def refresh(selected: int | None = None) -> None:
            listing.delete(0, "end")
            for index, action in enumerate(actions()):
                listing.insert("end", f"{index + 1}. {action['label']}")
            if selected is not None:
                listing.selection_set(selected)
                listing.see(selected)

        def select(_event: tk.Event | None = None) -> None:
            chosen = listing.curselection()
            if not chosen:
                return
            current = actions()
            if chosen[0] >= len(current):
                clear()
                return
            action = current[chosen[0]]
            label_var.set(action["label"])
            script.delete("1.0", "end")
            script.insert("1.0", action["script"])

        def clear() -> None:
            listing.selection_clear(0, "end")
            script.delete("1.0", "end")
            label_var.set("")

        def save_action() -> None:
            label = label_var.get().strip()
            body = script.get("1.0", "end-1c")
            if not label or len(label.encode("utf-8")) > 64 or any(ord(char) < 32 for char in label):
                messagebox.showerror("Menu button", "Use a printable label of at most 64 UTF-8 bytes.",
                                     parent=window)
                return
            if not body.strip() or len(body) > 16384:
                messagebox.showerror("Menu button", "Enter a script of 1..16384 characters.", parent=window)
                return
            chosen = listing.curselection()
            current = actions()
            if chosen and chosen[0] >= len(current):
                chosen = ()
            if not chosen and len(current) >= 8:
                messagebox.showerror("Menu button", "A pack can have up to eight buttons.", parent=window)
                return
            before = self._layout_snapshot()
            index = chosen[0] if chosen else len(current)
            action = {"label": label, "script": body}
            if chosen:
                current[index] = action
            else:
                current.append(action)
            self._record_layout(before)
            refresh(index)
            self.status_var.set(f"Saved in-game menu button: {label}. Build mod to use it.")

        def delete_action() -> None:
            chosen = listing.curselection()
            current = actions()
            if not chosen or chosen[0] >= len(current):
                refresh()
                clear()
                return
            before = self._layout_snapshot()
            del current[chosen[0]]
            self._record_layout(before)
            refresh()
            clear()
            self.status_var.set("Removed in-game menu button.")

        def check_action() -> None:
            issues = check_script(script.get("1.0", "end-1c"))
            if issues:
                messagebox.showwarning("Menu script check",
                                       "\n".join(f"Line {issue.line}: {issue.message}"
                                                 for issue in issues[:12]), parent=window)
            else:
                messagebox.showinfo("Menu script check",
                                    "No issues found in recognized commands. The game checks other commands at run time.",
                                    parent=window)

        listing.bind("<<ListboxSelect>>", select)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="New button", command=clear).pack(side="left")
        ttk.Button(buttons, text="Save button", command=save_action).pack(side="left", padx=(7, 0))
        ttk.Button(buttons, text="Delete selected", command=delete_action).pack(side="left", padx=(7, 0))
        ttk.Button(buttons, text="Check script", command=check_action).pack(side="left", padx=(7, 0))
        ttk.Button(buttons, text="Close", command=window.destroy).pack(side="right")
        refresh()
        return window

    def insert_script_command(self, command: str) -> None:
        cursor = self.script_text.index("insert")
        before = self.script_text.get(f"{cursor} linestart", cursor)
        prefix = "\n" if before.strip() else ""
        self.script_text.edit_separator()
        self.script_text.insert(cursor, f"{prefix}{command}\n")
        self.script_text.edit_separator()
        self.script_text.focus_set()
        self.status_var.set(f"Inserted {command.split()[0]} command into the scenario script.")
        self.draw()

    def insert_zone(self) -> None:
        if self.mode_var.get() != "Scenario":
            self.mode_var.set("Scenario")
        try:
            x, z = float(self.x_var.get()), float(self.z_var.get())
            if not all(-100000 <= value <= 100000 for value in (x, z)):
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid zone", "Set valid X and Z coordinates in the inspector.")
            return
        radius = simpledialog.askfloat("Area trigger", "Trigger radius in game units", initialvalue=30,
                                       minvalue=0.1, maxvalue=100000, parent=self)
        if radius is None:
            return
        self.script_text.insert("insert", f"waitnear {x:g} {z:g} {radius:g}\n")
        self.status_var.set("Inserted a player area trigger. Add its commands on the following lines.")
        self.draw()

    def insert_area_wave(self, independent: bool = False) -> None:
        if self.mode_var.get() != "Scenario":
            self.mode_var.set("Scenario")
        try:
            enemy = self.type_var.get()
            count = int(self.count_var.get())
            x, y, z = (float(var.get()) for var in (self.x_var, self.y_var, self.z_var))
            spacing = float(self.spacing_var.get())
            if enemy not in SPAWN_TYPES or not 1 <= count <= 2000 or not all(
                    -100000 <= value <= 100000 for value in (x, y, z)) or not 0.5 <= spacing <= 100:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid area wave", "Choose a spawn type, count 1..2000, valid X/Y/Z, and spacing 0.5..100.")
            return
        radius = simpledialog.askfloat("Area wave", "Trigger radius around X/Z in game units",
                                       initialvalue=30, minvalue=0.1, maxvalue=100000, parent=self)
        if radius is None:
            return
        insert = self.script_text.index("insert")
        if self.script_text.get(f"{insert} linestart", insert).strip():
            self.script_text.insert("insert", "\n")
        spread = f" {spacing:g}" if spacing != 5 else ""
        if independent:
            self.script_text.insert("insert", f"whennear {x:g} {z:g} {radius:g} "
                                  f"spawn {enemy} {count} {x:g} {y:g} {z:g}{spread}\n")
            self.status_var.set(f"Armed an independent {count} × {enemy} area wave.")
        else:
            self.script_text.insert("insert", f"waitnear {x:g} {z:g} {radius:g}\n"
                                  f"spawn {enemy} {count} {x:g} {y:g} {z:g}{spread}\n")
            self.status_var.set(f"Added a {count} × {enemy} wave when a player enters the area.")
        self.draw()

    def import_3d_placements(self) -> None:
        """Bring in the exact commands recorded by the live, game-rendered placement view."""
        chosen = filedialog.askopenfilename(
            title="Import in-game 3D placements", initialfile="map-lab-placements.cfg",
            filetypes=[("EDF2027 script", "*.cfg"), ("All files", "*.*")], parent=self)
        if not chosen:
            return
        try:
            lines = Path(chosen).read_text(encoding="utf-8").splitlines()
        except OSError as error:
            messagebox.showerror("Import 3D placements", str(error), parent=self)
            return
        accepted = []
        for line in lines:
            fields = line.split()
            if len(fields) != 6 or fields[0] != "place" or fields[1] not in {
                    "rock", "tank", "soldier", "helicopter", "bike"}:
                messagebox.showerror("Import 3D placements", f"Unexpected line: {line[:120]}", parent=self)
                return
            try:
                coordinates = [float(value) for value in fields[2:]]
            except ValueError:
                messagebox.showerror("Import 3D placements", f"Invalid position: {line[:120]}", parent=self)
                return
            if not all(math.isfinite(value) for value in coordinates):
                messagebox.showerror("Import 3D placements", f"Invalid position: {line[:120]}", parent=self)
                return
            accepted.append(line)
        if not accepted:
            messagebox.showinfo("Import 3D placements", "The draft has no placements yet.", parent=self)
            return
        current = self.script_text.get("1.0", "end-1c")
        self.script_text.insert("end", ("\n" if current and not current.endswith("\n") else "") +
                                "\n".join(accepted) + "\n")
        self.status_var.set(f"Imported {len(accepted)} game-rendered placements. Save the project to keep them.")
        self.draw()

    def insert_object(self) -> None:
        if self.mode_var.get() != "Scenario":
            self.mode_var.set("Scenario")
        asset = simpledialog.askstring("Place disc object",
                                       "Object: rock, tank, soldier, helicopter, or bike",
                                       initialvalue="tank", parent=self)
        if asset is None:
            return
        asset = asset.strip().casefold()
        if asset not in {"rock", "tank", "soldier", "helicopter", "bike"}:
            messagebox.showerror("Invalid object", "Choose rock, tank, soldier, helicopter, or bike.")
            return
        try:
            x, y, z = (float(var.get()) for var in (self.x_var, self.y_var, self.z_var))
            if not all(-100000 <= value <= 100000 for value in (x, y, z)):
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid position", "Set valid X, Y and Z coordinates in the inspector.")
            return
        yaw = simpledialog.askfloat("Object rotation", "Yaw in degrees", initialvalue=0,
                                    minvalue=-3600, maxvalue=3600, parent=self)
        if yaw is None:
            return
        self.script_text.insert("insert", f"place {asset} {x:g} {y:g} {z:g} {yaw:g}\n")
        self.status_var.set(f"Added {asset} to the scenario script at {x:g}, {y:g}, {z:g}.")
        self.draw()

    def add_collision_probe(self) -> None:
        if self.map_selected is None or not self.map_instances:
            messagebox.showinfo("Collision probe", "Select a map object first.", parent=self)
            return
        x, y, z = self._map_transform(self.map_selected)[:3]
        self.insert_script_command(f"groundprobe {x:g} {z:g} {y:g}")
        self.status_var.set(f"Added a game collision probe at X {x:g}, Z {z:g}.")

    def add_collision_scan(self) -> None:
        if self.map_selected is None or not self.map_instances:
            messagebox.showinfo("Collision scan", "Select a map object first.", parent=self)
            return
        x, y, z = self._map_transform(self.map_selected)[:3]
        profile = self._profile_for(self.map_selected)
        size = max(profile.bounds[3] - profile.bounds[0],
                   profile.bounds[5] - profile.bounds[2]) if profile else 50
        radius = min(300, max(10, math.ceil(size / 2 + 5)))
        if max(abs(x), abs(z)) + radius > 100000:
            messagebox.showerror("Collision scan", "Selected object is too close to the world limit.", parent=self)
            return
        self.insert_script_command(f"groundscan {x:g} {z:g} {radius:g} {y:g}")
        self.status_var.set(f"Added a 7×7 game collision scan centered at X {x:g}, Z {z:g}.")

    def import_collision_scan(self) -> None:
        if not self.map_instances:
            messagebox.showinfo("Collision scan", "Open a map before importing a scan.", parent=self)
            return
        chosen = filedialog.askopenfilename(title="Import groundscan game log",
                                            filetypes=[("Game log", "*.log"), ("Text", "*.txt"),
                                                       ("All files", "*.*")])
        if not chosen:
            return
        try:
            scans = collision_scans(Path(chosen).read_text(encoding="utf-8", errors="replace"))
        except OSError as error:
            messagebox.showerror("Collision scan", str(error), parent=self)
            return
        if not scans:
            messagebox.showerror("Collision scan", "No complete groundscan block found in this log.", parent=self)
            return
        number = len(scans)
        if number > 1:
            choices = "\n".join(f"{index + 1}: X {scans[index].x:g}, Z {scans[index].z:g}, "
                                f"radius {scans[index].radius:g}"
                                for index in range(max(0, number - 8), number))
            number = simpledialog.askinteger("Choose collision scan",
                                             f"{len(scans)} complete scans found. Choose a scan number:\n{choices}",
                                             initialvalue=len(scans), minvalue=1, maxvalue=len(scans), parent=self)
            if number is None:
                return
        scan = scans[number - 1]
        self.collision_scan = scan
        self.collision_baseline = None
        self.mode_var.set("Map objects")
        self.status_var.set(f"Loaded 7×7 collision scan {number}/{len(scans)}: "
                            f"{sum(sample.hit for sample in scan.samples)} hits."
                            " Blue is lower, orange is higher, red is no hit.")
        self.draw()

    def import_collision_baseline(self) -> None:
        if self.collision_scan is None:
            messagebox.showinfo("Collision comparison", "Import the edited map's scan log first.", parent=self)
            return
        chosen = filedialog.askopenfilename(title="Import original map groundscan log",
                                            filetypes=[("Game log", "*.log"), ("Text", "*.txt"),
                                                       ("All files", "*.*")])
        if not chosen:
            return
        try:
            scans = collision_scans(Path(chosen).read_text(encoding="utf-8", errors="replace"))
            if not scans:
                raise ValueError("No complete groundscan block found in this log.")
            matches = []
            for scan in scans:
                try:
                    changes = compare_collision_scans(scan, self.collision_scan)
                except ValueError:
                    continue
                matches.append((scan, changes))
            if not matches:
                raise ValueError("No baseline scan matches the selected center, radius, and base Y.")
            baseline, changes = matches[-1]
        except (OSError, ValueError) as error:
            messagebox.showerror("Collision comparison", str(error), parent=self)
            return
        self.collision_baseline = baseline
        counts = {kind: sum(change.kind == kind for change in changes)
                  for kind in ("raised", "lowered", "added", "removed")}
        self.status_var.set("Collision vs original: " + ", ".join(
            f"{counts[kind]} {kind}" for kind in counts) +
            ". Orange is raised, blue lowered, green added, pink removed.")
        self.draw()

    def open_collision_mesh(self) -> CollisionMeshView | None:
        if self.map_data is None or self.map_selected is None:
            messagebox.showinfo("Collision mesh", "Open a map and select an object first.", parent=self)
            return None
        index = self.map_selected
        source = (index if index < len(self.map_instances) else
                  self.project["map_clones"][index - len(self.map_instances)]["source_index"])
        model = self.map_models[source]
        groups = self.map_collision_bounds.get(model.casefold(), ())
        if not groups:
            messagebox.showinfo("Collision mesh", "This model has no readable SSC geometry.", parent=self)
            return None
        data = self.map_data
        factor = self._model_scale(model)
        scaled_groups = tuple(tuple(CollisionBounds(tuple(value * factor[axis]
                                                           for axis, value in enumerate(box.center)),
                                                     tuple(value * factor[axis]
                                                           for axis, value in enumerate(box.half)))
                                    for box in group) for group in groups)
        return CollisionMeshView(self, model, self._map_transform(index), scaled_groups,
                                 lambda group: model_collision_mesh(data, model, group), factor)

    def scale_selected_model(self) -> None:
        if self.map_selected is None or not self.map_instances or not self.map_source:
            messagebox.showinfo("Scale model", "Open a map and select an object first.", parent=self)
            return
        index = self.map_selected
        source = (index if index < len(self.map_instances) else
                  self.project["map_clones"][index - len(self.map_instances)]["source_index"])
        model = self.map_models[source]
        if not self.map_collision_bounds.get(model.casefold()) or \
                model.casefold() not in self.map_profiles or not self.resource_digest:
            messagebox.showinfo("Scale model", "Wait for both SSC collision and .xRes model data.", parent=self)
            return
        if self.project.get("res_sha256") and self.project["res_sha256"] != self.resource_digest and (
                self.project.get("texture_overrides") or self.project.get("model_scales")):
            messagebox.showerror("Scale model", "This project's .xRes source changed.", parent=self)
            return
        count = sum(name.casefold() == model.casefold() for name in self.map_models)
        current = self._model_scale(model)
        answer = simpledialog.askstring("Scale model", f"Scale every {model} instance in this map "
                                        f"({count} originals, plus clones).\n"
                                        "Enter X Y Z factors (0.25 to 4 each). 1 1 1 restores the original:",
                                        initialvalue=" ".join(f"{value:g}" for value in current), parent=self)
        if answer is None:
            return
        try:
            from xmap_collision import scale_axes
            factor = scale_axes(tuple(float(value) for value in answer.replace(",", " ").split()))
        except ValueError as error:
            messagebox.showerror("Scale model", str(error), parent=self)
            return
        before = self._layout_snapshot()
        scales = self.project.setdefault("model_scales", {})
        key = next((name for name in scales if name.casefold() == model.casefold()), model)
        if factor == (1, 1, 1):
            scales.pop(key, None)
        else:
            scales[key] = list(factor)
        self.project["res_sha256"] = self.resource_digest
        self._record_layout(before)
        self.status_var.set(f"{model} scale set to X {factor[0]:g}×, Y {factor[1]:g}×, "
                            f"Z {factor[2]:g}× for every instance. Build mod to apply it.")
        self.draw()

    def apply(self) -> None:
        if self.mode_var.get() == "Map objects":
            if self.map_selected is not None:
                try:
                    x, y, z = float(self.x_var.get()), float(self.y_var.get()), float(self.z_var.get())
                    rx, ry, rz = float(self.rx_var.get()), float(self.ry_var.get()), float(self.rz_var.get())
                    if not all(-100000 <= value <= 100000 for value in (x, y, z, rx, ry, rz)):
                        raise ValueError("transform values must be within +/-100000")
                    before = self._layout_snapshot()
                    if self.map_selected < len(self.map_instances):
                        self.project.setdefault("map_changes", {})[str(self.map_selected)] = [x, y, z, rx, ry, rz]
                    else:
                        self.project["map_clones"][self.map_selected - len(self.map_instances)]["transform"] = [
                            x, y, z, rx, ry, rz]
                    self._record_layout(before)
                    self.draw()
                except ValueError as error:
                    messagebox.showerror("Invalid position", str(error))
            return
        if self.selected is None:
            return
        item = self._form()
        if item is None:
            return
        before = self._layout_snapshot()
        self.project["spawns"][self.selected] = item
        self._record_layout(before)
        self.refresh_tree(); self.draw()

    def delete(self) -> None:
        if self.mode_var.get() == "Map objects":
            if self.map_selected is not None:
                before = self._layout_snapshot()
                originals = [index for index in self.map_selection if index < len(self.map_instances)]
                clones = sorted((index - len(self.map_instances) for index in self.map_selection
                                 if index >= len(self.map_instances)), reverse=True)
                removed = set(self.project.get("map_removed", []))
                for index in originals:
                    if self.map_instances[index].extra != 0xFFFFFFFF:
                        messagebox.showerror("Cannot remove", f"Object #{index} has linked metadata.")
                        return
                    if index in removed:
                        removed.remove(index)
                    else:
                        removed.add(index)
                if len(removed) >= len(self.map_instances):
                    messagebox.showerror("Cannot remove", "Keep at least one original map object.")
                    return
                self.project["map_removed"] = sorted(removed)
                for index in clones:
                    del self.project["map_clones"][index]
                self._record_layout(before)
                self.map_selected = None
                self.map_selection.clear()
                self.draw()
            return
        if self.selected is not None:
            before = self._layout_snapshot()
            del self.project["spawns"][self.selected]
            self._record_layout(before)
            self.selected = None
            self.refresh_tree(); self.draw()

    def new(self) -> None:
        self.project = {"format": "edf2027-map-v1", "name": "New scenario",
                        "mission": "M202", "spawns": [], "script": "", "menu_actions": [],
                        "map_clones": [], "map_removed": [], "model_scales": {}, "bvm_edits": {},
                        "xpath_edits": {}}
        self.path = self.selected = None
        self.history.clear()
        self.drag_before = None
        self.brush_cursor = None
        self.brush_source = None
        self.map_source = self.map_data = self.map_selected = None
        self.map_selection.clear()
        self.map_instances = []
        self.map_models = []
        self.map_collision_groups = {}
        self.map_collision_bounds = {}
        self.collision_scan = None
        self.collision_baseline = None
        self.safe_templates = {}
        self.map_profiles = {}
        self.map_textures = {}
        self.resource_digest = ""
        self._resource_request += 1
        self._resource_loading = False
        self.model_var.set("")
        self.model_choice.configure(values=())
        self.mode_var.set("Scenario")
        self.name_var.set(self.project["name"]); self.mission_var.set("M202")
        self.wait_clear_var.set(False); self.clear_max_var.set("0"); self.clear_timeout_var.set("0")
        self.area_trigger_var.set(False); self.trigger_radius_var.set("30")
        self.spacing_var.set("5")
        self.script_text.delete("1.0", "end")
        self.refresh_tree(); self.fit()

    def open(self, chosen=None) -> None:
        chosen = chosen or filedialog.askopenfilename(filetypes=[("EDF2027 project", "*.json")])
        if not chosen:
            return
        try:
            project = load_project(Path(chosen))
        except (OSError, ValueError, json.JSONDecodeError) as error:
            messagebox.showerror("Cannot open project", str(error)); return
        self.project, self.path, self.selected = project, Path(chosen), None
        self.history.clear()
        self.drag_before = None
        self.brush_cursor = None
        self.brush_source = None
        self.map_source = self.map_data = self.map_selected = None
        self.map_selection.clear()
        self.map_instances = []
        self.map_models = []
        self.map_collision_groups = {}
        self.map_collision_bounds = {}
        self.collision_scan = None
        self.collision_baseline = None
        self.safe_templates = {}
        self.map_profiles = {}
        self.map_textures = {}
        self.resource_digest = ""
        self._resource_request += 1
        self._resource_loading = False
        self.model_var.set("")
        self.model_choice.configure(values=())
        self.mode_var.set("Scenario")
        self.name_var.set(project["name"]); self.mission_var.set(project["mission"])
        self.wait_clear_var.set(False); self.clear_max_var.set("0"); self.clear_timeout_var.set("0")
        self.area_trigger_var.set(False); self.trigger_radius_var.set("30")
        self.spacing_var.set("5")
        self.script_text.delete("1.0", "end")
        self.script_text.insert("1.0", project.get("script", ""))
        self.refresh_tree(); self.fit()
        source_text = project.get("map_source_path")
        if source_text:
            source = Path(source_text)
            if not source.is_absolute():
                source = self.path.parent / source
            try:
                self._attach_xmap(source)
            except (OSError, ValueError) as error:
                self.status_var.set(f"Project opened; reopen its .xMap: {error}")
                return
        self.status_var.set(f"Opened {self.path}")

    def save(self) -> None:
        self._sync_project()
        if not self.path:
            chosen = filedialog.asksaveasfilename(defaultextension=".json",
                                                   filetypes=[("EDF2027 project", "*.json")])
            if not chosen:
                return
            self.path = Path(chosen)
        try:
            validate_project(self.project)
            self.path.write_text(json.dumps(self.project, indent=2) + "\n", encoding="utf-8")
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot save project", str(error)); return
        self.status_var.set(f"Saved {self.path}")

    def export(self) -> None:
        self._sync_project()
        chosen = filedialog.asksaveasfilename(defaultextension=".cfg",
                                               filetypes=[("EDF2027 console script", "*.cfg")])
        if not chosen:
            return
        try:
            validate_project(self.project)
            Path(chosen).write_text(compile_script(self.project), encoding="utf-8")
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot export", str(error)); return
        self.status_var.set(f"Exported {chosen}. Run: exec {chosen}")

    def preview_script(self) -> None:
        self._sync_project()
        try:
            validate_project(self.project)
            script = compile_script(self.project)
        except ValueError as error:
            messagebox.showerror("Cannot compile script", str(error)); return
        window = tk.Toplevel(self)
        window.title("Compiled EDF2027 script")
        window.geometry("700x500")
        preview = tk.Text(window, bg="#172632", fg="#e4f1f2", font=("Consolas", 10), wrap="none")
        preview.pack(fill="both", expand=True, padx=8, pady=8)
        preview.insert("1.0", script)
        preview.configure(state="disabled")

    def open_wave_timeline(self) -> WaveTimeline:
        return WaveTimeline(self, lambda: self.project["spawns"], self.select, self.retime_wave)

    def retime_wave(self, index: int, delay: float) -> None:
        if not 0 <= index < len(self.project["spawns"]) or not 0 <= delay <= 3600:
            raise ValueError("Invalid wave or delay")
        if "trigger_radius" in self.project["spawns"][index]:
            raise ValueError("Area waves run on player entry and cannot be retimed")
        before = self._layout_snapshot()
        self.project["spawns"][index]["delay"] = delay
        self._record_layout(before)
        self.refresh_tree()
        self.select(index)
        self.status_var.set(f"Wave #{index + 1} moved to {delay:g} s.")

    def check_script(self) -> None:
        issues = check_script(self.script_text.get("1.0", "end-1c"))
        if not issues:
            messagebox.showinfo("Script check", "No issues found in spawn, place, waitnear, waitclear, or wait commands.\n"
                                "Other console commands run through the game's validator.", parent=self)
            return
        window = tk.Toplevel(self)
        window.title(f"Script check: {len(issues)} issue(s)")
        window.geometry("700x300")
        listing = ttk.Treeview(window, columns=("line", "issue"), show="headings")
        listing.heading("line", text="Line")
        listing.heading("issue", text="Issue")
        listing.column("line", width=70, stretch=False)
        listing.column("issue", width=600)
        listing.pack(fill="both", expand=True, padx=10, pady=10)
        for issue in issues:
            listing.insert("", "end", values=(issue.line, issue.message))

        def go_to_line(_: tk.Event | None = None) -> None:
            selected = listing.selection()
            if not selected:
                return
            line = int(listing.item(selected[0], "values")[0])
            self.script_text.mark_set("insert", f"{line}.0")
            self.script_text.see(f"{line}.0")
            self.script_text.focus_set()
            window.destroy()

        listing.bind("<Double-1>", go_to_line)
        ttk.Button(window, text="Go to selected line", command=go_to_line).pack(pady=(0, 10))

    def scan_game(self) -> None:
        chosen = filedialog.askdirectory(title="Choose extracted EDF 2017 folder (contains default.xex)")
        if not chosen:
            return
        root = Path(chosen)
        if not (root / "default.xex").is_file():
            messagebox.showerror("Invalid game folder", "Choose the folder containing default.xex")
            return
        self.game_root = root
        missions = sorted(path.name for path in (root / "Mission").glob("M*") if path.is_dir())
        maps = sorted(path for path in root.glob("Map*/*.xMap") if path.is_file())
        self.mission_choice.configure(values=missions)
        window = tk.Toplevel(self)
        window.title("EDF 2017 game files")
        window.geometry("650x500")
        window.configure(bg="#101923")
        ttk.Label(window, text=f"{len(missions)} mission folders  •  {len(maps)} map files",
                  font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=12, pady=12)
        listing = tk.Text(window, bg="#172632", fg="#e4f1f2", font=("Consolas", 10),
                          padx=12, pady=10, wrap="none")
        listing.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        listing.insert("end", "MAP FILES\n")
        for path in maps:
            listing.insert("end", f"  {path.relative_to(root)}  {path.stat().st_size / 1048576:.1f} MiB\n")
        listing.insert("end", "\nMISSION → MAP\n")
        for mission in missions:
            try:
                path = mission_map(root, mission)
                label = path.parent.name
            except (OSError, ValueError):
                label = "unknown"
            listing.insert("end", f"  {mission}  {label}\n")
        listing.configure(state="disabled")
        file_actions = ttk.Frame(window)
        file_actions.pack(anchor="w", padx=12, pady=(0, 12))
        ttk.Button(file_actions, text="Browse retail debug scripts", command=self.browse_debug_scripts).pack(
            side="left")
        ttk.Button(file_actions, text="Edit mission BVM script", command=self.open_bvm_editor).pack(
            side="left", padx=(8, 0))
        ttk.Button(file_actions, text="Edit mission routes", command=self.open_xpath_editor).pack(
            side="left", padx=(8, 0))
        ttk.Button(file_actions, text="Choose another route…",
                   command=lambda: self.open_xpath_editor(choose=True)).pack(side="left", padx=(8, 0))
        ttk.Button(file_actions, text="Choose another BVM…",
                   command=lambda: self.open_bvm_editor(choose=True)).pack(side="left", padx=(8, 0))
        self.status_var.set(f"Loaded game inventory from {root}")

    def open_xpath_editor(self, choose: bool = False) -> None:
        from xpath_editor import XPathEditor

        mission = self.mission_var.get().strip()
        saved = self.project.get("xpath_edits", {}).get("Mission.xPath")
        preferred = (Path(saved["source_path"]) if saved and not self.game_root else
                     self.game_root / "Mission" / mission / "Mission.xPath" if self.game_root else None)
        if not choose and preferred is not None and preferred.is_file():
            source = preferred
        else:
            chosen = filedialog.askopenfilename(title="Open retail mission .xPath",
                                                filetypes=[("EDF mission route", "*.xPath")], parent=self)
            if not chosen:
                return
            source = Path(chosen)
        if source.parent.name != mission or source.name.casefold() not in ("mission.xpath", "before.xpath"):
            messagebox.showerror("Mission routes", f"Choose an .xPath inside Mission/{mission}.", parent=self)
            return
        filename = "Mission.xPath" if source.name.casefold() == "mission.xpath" else "Before.xPath"
        edit = self.project.get("xpath_edits", {}).get(filename)
        try:
            if edit and hashlib.sha256(source.read_bytes()).hexdigest() != edit["source_sha256"]:
                raise ValueError("This project's route edits belong to a different source file")

            def save_to_project(path: Path, digest: str,
                                changes: dict[int, tuple[float, float, float]],
                                link_changes: dict[tuple[int, int], int]) -> None:
                self._sync_project()
                before = self._layout_snapshot()
                edits = self.project.setdefault("xpath_edits", {})
                if changes or link_changes:
                    edits[filename] = {"source_path": str(path.resolve()), "source_sha256": digest,
                                       "points": {str(index): list(position)
                                                  for index, position in changes.items()},
                                       "links": {f"{source}:{slot}": target for (source, slot), target
                                                 in link_changes.items()}}
                else:
                    edits.pop(filename, None)
                self._record_layout(before)
                self.status_var.set(f"Saved {len(changes)} point moves and {len(link_changes)} link edits "
                                    f"from {filename} to this project.")

            return XPathEditor(self, source,
                               {int(index): tuple(position) for index, position in
                                edit.get("points", {}).items()} if edit else None, save_to_project,
                               {tuple(map(int, key.split(":"))): target for key, target in
                                edit.get("links", {}).items()} if edit else None)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot open mission routes", str(error), parent=self)
            return None

    def open_bvm_editor(self, choose: bool = False) -> None:
        from bvm_editor import BvmEditor

        preferred = (self.game_root / "Mission" / self.mission_var.get() / "Mission.bvm"
                     if self.game_root else None)
        if not choose and preferred is not None and preferred.is_file():
            source = preferred
        else:
            chosen = filedialog.askopenfilename(title="Open retail mission BVM",
                                                filetypes=[("EDF mission BVM", "*.bvm")], parent=self)
            if not chosen:
                return
            source = Path(chosen)
        try:
            mission = self.mission_var.get().strip()
            attach = source.parent.name == mission and source.name in ("Mission.bvm", "Before.bvm")
            edit = self.project.get("bvm_edits", {}).get(source.name) if attach else None
            if edit and hashlib.sha256(source.read_bytes()).hexdigest() != edit["source_sha256"]:
                raise ValueError("This project's BVM edits belong to a different source file")

            def save_to_project(path: Path, digest: str, replacements: dict[int, str],
                                operands: dict[int, bytes], insertions: dict[int, bytes],
                                removals: set[int], sources: dict[int, str]) -> None:
                self._sync_project()
                before = self._layout_snapshot()
                edits = self.project.setdefault("bvm_edits", {})
                if replacements or operands or insertions or removals:
                    edits[path.name] = {"source_path": str(path.resolve()),
                                        "source_sha256": digest,
                                        "strings": {str(offset): value for offset, value in replacements.items()},
                                        "operands": {str(offset): value.hex() for offset, value in operands.items()},
                                        "insertions": {str(offset): value.hex() for offset, value in insertions.items()},
                                        "removals": [str(offset) for offset in sorted(removals)],
                                        "insertion_source": {str(offset): text for offset, text in sources.items()}}
                else:
                    edits.pop(path.name, None)
                self._record_layout(before)
                self.status_var.set(f"Saved {len(replacements)} strings, {len(operands)} operands, "
                                    f"{len(insertions)} insertions, and {len(removals)} removals "
                                    f"from {path.name} to the Map Lab project.")

            BvmEditor(self, source,
                      {int(offset): value for offset, value in edit.get("strings", {}).items()} if edit else None,
                      save_to_project if attach else None,
                      {int(offset): bytes.fromhex(value) for offset, value in
                       edit.get("operands", {}).items()} if edit else None,
                      {int(offset): bytes.fromhex(value) for offset, value in
                       edit.get("insertions", {}).items()} if edit else None,
                      {int(offset) for offset in edit.get("removals", [])} if edit else None,
                      {int(offset): text for offset, text in edit.get("insertion_source", {}).items()} if edit else None)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot open BVM", str(error), parent=self)

    def browse_debug_scripts(self) -> None:
        if self.game_root is None:
            messagebox.showinfo("Game files", "Choose the extracted game folder first.")
            return
        folder = self.game_root / "Bat"
        scripts = sorted((path for path in folder.glob("*") if path.suffix.casefold() == ".bat"),
                         key=lambda path: path.name.casefold())
        if not scripts:
            messagebox.showinfo("Debug scripts", "No retail Bat/*.bat scripts were found.")
            return
        window = tk.Toplevel(self)
        window.title("Retail EDF 2017 debug scripts")
        window.geometry("900x620")
        window.configure(bg="#101923")
        ttk.Label(window, text=f"{len(scripts)} original debug scripts (read-only; not EDF2027 console scripts)",
                  font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=12, pady=12)
        frame = ttk.Frame(window)
        frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        names = tk.Listbox(frame, width=32, bg="#172632", fg="#e4f1f2",
                           selectbackground="#177f91", exportselection=False)
        names.pack(side="left", fill="y")
        content = tk.Text(frame, bg="#172632", fg="#e4f1f2", font=("Consolas", 10),
                          wrap="none", state="disabled")
        content.pack(side="left", fill="both", expand=True, padx=(8, 0))
        for path in scripts:
            names.insert("end", path.name)

        def show(_: tk.Event | None = None) -> None:
            selected = names.curselection()
            if not selected:
                return
            path = scripts[selected[0]]
            content.configure(state="normal")
            content.delete("1.0", "end")
            content.insert("1.0", path.read_text(encoding="utf-8", errors="replace"))
            content.configure(state="disabled")

        names.bind("<<ListboxSelect>>", show)
        names.selection_set(0)
        show()

    def _map_position(self, index: int) -> tuple[float, float, float]:
        return self._map_transform(index)[:3]

    def _map_total(self) -> int:
        return len(self.map_instances) + len(self.project.get("map_clones", []))

    def _map_transform(self, index: int) -> tuple[float, float, float, float, float, float]:
        if index >= len(self.map_instances):
            return tuple(self.project["map_clones"][index - len(self.map_instances)]["transform"])
        original = self.map_instances[index]
        current = self.project.get("map_changes", {}).get(str(index))
        if current is None:
            return original.x, original.y, original.z, original.rx, original.ry, original.rz
        if len(current) == 3:
            return *current, original.rx, original.ry, original.rz
        return tuple(current)

    def _map_point(self, index: int) -> tuple[float, float]:
        x, _, z = self._map_position(index)
        return self._point(x, z)

    def _select_map_at(self, x: float, y: float) -> None:
        best = None
        distance = 12**2
        for index in range(self._map_total()):
            px, py = self._map_point(index)
            d = (px-x)**2 + (py-y)**2
            if d < distance:
                best, distance = index, d
        if distance > 5**2 and self.footprints_var.get() and self.map_profiles:
            wx, wz = self._world_raw(x, y)
            smallest_area = float("inf")
            removed = set(self.project.get("map_removed", []))
            for index in range(self._map_total()):
                if index in removed:
                    continue
                profile = self._profile_for(index)
                if not profile or not point_in_profile(profile, self._map_transform(index), wx, wz):
                    continue
                bounds = profile.bounds
                area = (bounds[3] - bounds[0]) * (bounds[5] - bounds[2])
                if area < smallest_area:
                    best, smallest_area = index, area
        if best is None:
            self.map_selected = None
            self.map_selection.clear()
            self.draw()
        else:
            self._select_map(best, keep_selection=best in self.map_selection)

    def _select_map(self, index: int, center: bool = False, keep_selection: bool = False) -> None:
        self.map_selected = index
        if not keep_selection:
            self.map_selection = {index}
        self.object_id_var.set(str(index))
        x, y, z, rx, ry, rz = self._map_transform(index)
        self.x_var.set(str(x)); self.y_var.set(str(y)); self.z_var.set(str(z))
        self.rx_var.set(str(rx)); self.ry_var.set(str(ry)); self.rz_var.set(str(rz))
        if center:
            self.scale = max(self.scale, 0.7)
            self.origin = (self.canvas.winfo_width()/2 - x*self.scale,
                           self.canvas.winfo_height()/2 + z*self.scale)
        model = (self.map_models[index] if index < len(self.map_instances) else
                 self.map_models[self.project["map_clones"][index - len(self.map_instances)]["source_index"]])
        state = (" (new)" if index >= len(self.map_instances) else
                 " (removed; Delete restores)" if index in self.project.get("map_removed", []) else "")
        collision = self.map_collision_groups.get(model.casefold(), ())
        summary = " + ".join(str(count) for count in collision) if collision else "none found"
        self.status_var.set(f"Map object #{index}: {model}{state} · SSC entries: {summary}")
        self.draw()

    def go_to_object(self) -> None:
        if not self.map_instances:
            messagebox.showinfo("Open a map", "Open an extracted .xMap file first.")
            return
        try:
            index = int(self.object_id_var.get())
            if not 0 <= index < self._map_total():
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid object", f"Enter an object number from 0 to {self._map_total()-1}.")
            return
        self.mode_var.set("Map objects")
        self._select_map(index, center=True)

    def duplicate_map_object(self) -> None:
        if not self.map_instances or self.map_selected is None:
            messagebox.showinfo("Duplicate object", "Open a map and select an object first.")
            return
        source_index = (self.map_selected if self.map_selected < len(self.map_instances) else
                        self.project["map_clones"][self.map_selected - len(self.map_instances)]["source_index"])
        if self.map_instances[source_index].extra != 0xFFFFFFFF:
            messagebox.showerror("Cannot duplicate", "This object has linked metadata that is not supported yet.")
            return
        before = self._layout_snapshot()
        transform = list(self._map_transform(self.map_selected))
        transform[0] += 10
        self.project.setdefault("map_clones", []).append(
            {"source_index": source_index, "transform": transform})
        self._record_layout(before)
        self._select_map(self._map_total() - 1)
        self.status_var.set(f"Duplicated {self.map_models[source_index]} as object #{self.map_selected}; drag to move.")

    def _active_map_selection(self) -> list[int]:
        removed = set(self.project.get("map_removed", []))
        return sorted(index for index in self.map_selection
                      if index not in removed and 0 <= index < self._map_total())

    def duplicate_map_group(self) -> None:
        selected = self._active_map_selection()
        if not selected:
            messagebox.showinfo("Duplicate group", "Select map objects first. Right-drag to select a block.")
            return
        source_indices = [index if index < len(self.map_instances) else
                          self.project["map_clones"][index - len(self.map_instances)]["source_index"]
                          for index in selected]
        unsupported = [index for index, source in zip(selected, source_indices)
                       if self.map_instances[source].extra != 0xFFFFFFFF]
        if unsupported:
            messagebox.showerror("Cannot duplicate group",
                                 f"Object #{unsupported[0]} has linked metadata and cannot be cloned.")
            return
        before = self._layout_snapshot()
        first_new = self._map_total()
        clones = self.project.setdefault("map_clones", [])
        for index, source in zip(selected, source_indices):
            transform = list(self._map_transform(index))
            transform[0] = round(transform[0] + 20, 4)
            clones.append({"source_index": source, "transform": transform})
        self._record_layout(before)
        self.map_selection = set(range(first_new, self._map_total()))
        self._select_map(first_new, keep_selection=True)
        self.status_var.set(f"Duplicated {len(selected)} objects 20 units east. Drag the highlighted group to place it.")

    def rotate_map_group(self, degrees: int) -> None:
        selected = self._active_map_selection()
        if not selected:
            messagebox.showinfo("Rotate group", "Select map objects first. Right-drag to select a block.")
            return
        before = self._layout_snapshot()
        changed = rotate_transforms({index: self._map_transform(index) for index in selected}, degrees)
        for index, transform in changed.items():
            if index < len(self.map_instances):
                self.project.setdefault("map_changes", {})[str(index)] = transform
            else:
                self.project["map_clones"][index - len(self.map_instances)]["transform"] = transform
        self._record_layout(before)
        self._select_map(self.map_selected if self.map_selected in changed else selected[0], keep_selection=True)
        self.status_var.set(f"Rotated {len(selected)} map objects {degrees:+d}° around the group center.")

    def stamp_map_object(self, px: float, py: float) -> None:
        model = self.model_var.get()
        source_index = self.safe_templates.get(model.casefold())
        if source_index is None:
            self.status_var.set("Choose a stampable model from Model; models with linked metadata cannot be stamped.")
            return
        before = self._layout_snapshot()
        transform = list(self._map_transform(source_index))
        transform[0], transform[2] = self._world(px, py)
        self.project.setdefault("map_clones", []).append(
            {"source_index": source_index, "transform": transform})
        self._record_layout(before)
        self._select_map(self._map_total() - 1)
        self.status_var.set(f"Stamped {model} as object #{self.map_selected}. Click again to place another.")

    def _brush_append(self, x: float, z: float) -> bool:
        if self.brush_source is None or self.brush_count >= 500:
            return False
        if self.snap_var.get():
            x, z = round(x / 10) * 10, round(z / 10) * 10
        else:
            x, z = round(x, 1), round(z, 1)
        if not -100000 <= x <= 100000 or not -100000 <= z <= 100000 or (x, z) == self.brush_last:
            return False
        transform = list(self._map_transform(self.brush_source))
        transform[0], transform[2] = x, z
        self.project.setdefault("map_clones", []).append(
            {"source_index": self.brush_source, "transform": transform})
        self.brush_last = (x, z)
        self.brush_count += 1
        return True

    def brush_start(self, px: float, py: float) -> None:
        source = self.safe_templates.get(self.model_var.get().casefold())
        if source is None:
            self.status_var.set("Choose a stampable model before painting; linked objects cannot be cloned.")
            return
        try:
            spacing = float(self.brush_spacing_var.get())
            if not math.isfinite(spacing) or not 5 <= spacing <= 1000:
                raise ValueError
        except ValueError:
            self.status_var.set("Brush spacing must be 5..1000 game units.")
            return
        self.drag_before = self._layout_snapshot()
        self.brush_source = source
        self.brush_spacing = spacing
        self.brush_cursor = self._world_raw(px, py)
        self.brush_carry = 0.0
        self.brush_count = 0
        self.brush_last = None
        self._brush_append(*self.brush_cursor)
        self.draw()

    def brush_drag(self, px: float, py: float) -> None:
        if self.brush_cursor is None or self.brush_count >= 500:
            return
        end = self._world_raw(px, py)
        points, self.brush_carry = stroke_samples(self.brush_cursor, end,
                                                  self.brush_spacing, self.brush_carry)
        self.brush_cursor = end
        changed = False
        for x, z in points[:500 - self.brush_count]:
            changed = self._brush_append(x, z) or changed
        if changed:
            self.draw()

    def find_model(self) -> None:
        model = self.model_var.get()
        matches = [index for index, name in enumerate(self.map_models) if name == model]
        if not matches:
            return
        next_index = next((index for index in matches if self.map_selected is None or index > self.map_selected),
                          matches[0])
        self.mode_var.set("Map objects")
        self._select_map(next_index, center=True)
        stamp = "Stamp available" if model.casefold() in self.safe_templates else "Stamp unavailable (linked metadata)"
        self.status_var.set(f"{model}: object #{next_index} of {len(matches)} matches. {stamp}. Find next to cycle.")

    def open_object_browser(self) -> tk.Toplevel | None:
        if not self.map_instances:
            messagebox.showinfo("Object browser", "Open an extracted .xMap first.")
            return None
        window = tk.Toplevel(self)
        window.title("Map object browser")
        window.geometry("980x620")
        window.configure(bg="#101923")
        controls = ttk.Frame(window)
        controls.pack(fill="x", padx=10, pady=(10, 6))
        ttk.Label(controls, text="Search model, index, or metadata").pack(side="left")
        query = tk.StringVar()
        ttk.Entry(controls, textvariable=query, width=32).pack(side="left", padx=(7, 10))
        linked_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(controls, text="Linked metadata only", variable=linked_only).pack(side="left")
        columns = ("index", "model", "collision", "x", "y", "z", "yaw", "metadata", "state")
        list_frame = ttk.Frame(window)
        list_frame.pack(fill="both", expand=True, padx=10)
        listing = ttk.Treeview(list_frame, columns=columns, show="headings", selectmode="browse")
        headings = (("index", "#", 65), ("model", "Model", 210),
                    ("collision", "SSC entries", 85), ("x", "X", 90),
                    ("y", "Y", 90), ("z", "Z", 90), ("yaw", "Yaw", 90),
                    ("metadata", "Extra (raw)", 95), ("state", "State", 80))
        for column, label, width in headings:
            listing.heading(column, text=label)
            listing.column(column, width=width, stretch=column == "model")
        listing.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=listing.yview)
        scrollbar.pack(side="right", fill="y")
        listing.configure(yscrollcommand=scrollbar.set)
        footer = ttk.Frame(window)
        footer.pack(fill="x", padx=10, pady=(6, 10))
        count_text = tk.StringVar()
        ttk.Label(footer, textvariable=count_text).pack(side="left")

        def refresh(*_unused) -> None:
            listing.delete(*listing.get_children())
            search = query.get().strip().casefold()
            removed = set(self.project.get("map_removed", []))
            shown = matching = 0
            for index in range(self._map_total()):
                source = (index if index < len(self.map_instances) else
                          self.project["map_clones"][index - len(self.map_instances)]["source_index"])
                extra = self.map_instances[source].extra
                if linked_only.get() and extra == 0xFFFFFFFF:
                    continue
                model = self.map_models[source]
                collision = self.map_collision_groups.get(model.casefold(), ())
                collision_text = " + ".join(str(count) for count in collision) if collision else "—"
                metadata = "—" if extra == 0xFFFFFFFF else f"0x{extra:08X}"
                if search and not any(search in field.casefold() for field in
                                      (str(index), model, metadata)):
                    continue
                matching += 1
                if shown >= 500:
                    continue
                x, y, z, _, yaw, _ = self._map_transform(index)
                state = ("new" if index >= len(self.map_instances) else
                         "removed" if index in removed else
                         "edited" if str(index) in self.project.get("map_changes", {}) else "original")
                listing.insert("", "end", iid=str(index), values=(
                    index, model, collision_text, f"{x:g}", f"{y:g}", f"{z:g}",
                    f"{yaw:g}", metadata, state))
                shown += 1
            count_text.set(f"Showing {shown} of {matching} matching objects (500 row limit).")

        def go_to(_event=None) -> None:
            selected = listing.selection()
            if not selected:
                return
            index = int(selected[0])
            self.mode_var.set("Map objects")
            self._select_map(index, center=True)

        ttk.Button(footer, text="Refresh", command=refresh).pack(side="right")
        ttk.Button(footer, text="Go to object", command=go_to).pack(side="right", padx=(0, 7))
        listing.bind("<Double-1>", go_to)
        query.trace_add("write", refresh)
        linked_only.trace_add("write", refresh)
        refresh()
        return window

    def revert_map_moves(self) -> None:
        originals = [index for index in self.map_selection if index < len(self.map_instances)]
        if not originals:
            return
        before = self._layout_snapshot()
        for index in originals:
            self.project.setdefault("map_changes", {}).pop(str(index), None)
        self._record_layout(before)
        if self.map_selected is not None:
            self._select_map(self.map_selected)
        self.status_var.set(f"Reverted moves on {len(originals)} original objects.")

    def _attach_xmap(self, source: Path) -> None:
        self.brush_cursor = None
        self.brush_source = None
        data, _ = read_xmap(source)
        found = xmap_instances(data)
        models = instance_models(data)
        collisions = map_collision_groups(data)
        collision_bounds = map_collision_bounds(data)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        expected = self.project.get("map_sha256")
        has_map_edits = any(self.project.get(name) for name in
                            ("map_changes", "map_clones", "map_removed", "texture_overrides", "model_scales"))
        if expected and expected != digest and has_map_edits:
            raise ValueError("This project was made for a different source .xMap file")
        if any(int(index) >= len(found) for index in self.project.get("map_changes", {})):
            raise ValueError("This project refers to objects outside the selected .xMap")
        if any(clone["source_index"] >= len(found) or found[clone["source_index"]].extra != 0xFFFFFFFF
               for clone in self.project.get("map_clones", [])):
            raise ValueError("This project contains a clone with an invalid or unsupported source object")
        if any(index >= len(found) or found[index].extra != 0xFFFFFFFF
               for index in self.project.get("map_removed", [])):
            raise ValueError("This project contains an invalid or unsupported removal")
        self.map_source, self.map_data, self.map_instances = source, data, found
        self.map_models = models
        self.map_collision_groups = collisions
        self.map_collision_bounds = collision_bounds
        self.collision_scan = None
        self.collision_baseline = None
        self.safe_templates = {}
        for index, instance in enumerate(found):
            if instance.extra == 0xFFFFFFFF:
                self.safe_templates.setdefault(models[index].casefold(), index)
        self.map_profiles = {}
        self.map_textures = {}
        self.resource_digest = ""
        self.model_choice.configure(values=sorted(set(models), key=str.casefold))
        self.model_var.set("")
        self.map_selected = None
        self.map_selection.clear()
        self.project["map_asset"] = f"{source.parent.name}/{source.name}"
        self.project["map_sha256"] = digest
        self.project["map_source_path"] = str(source.resolve())
        self.mode_var.set("Map objects")
        self.fit()
        self.status_var.set(f"Loaded {len(found)} map objects from {source.name}")
        self._start_resource_load(source)

    def _start_resource_load(self, source: Path) -> None:
        self._resource_request += 1
        request = self._resource_request
        companion = source.with_suffix(".xRes")
        if not companion.is_file():
            self._resource_loading = False
            self.status_var.set("Map objects loaded. Open the extracted .xMap beside its .xRes for model footprints.")
            return
        self._resource_loading = True
        self.status_var.set("Reading models and textures from .xRes in the background…")

        def worker() -> None:
            try:
                result = load_map_resource_catalog(companion)
                self._resource_queue.put((request, result, None))
            except (OSError, ValueError) as error:
                self._resource_queue.put((request, None, str(error)))

        threading.Thread(target=worker, daemon=True).start()
        self.after(150, self._poll_resources)

    def _poll_resources(self) -> None:
        while not self._resource_queue.empty():
            request, catalog, error = self._resource_queue.get_nowait()
            if request != self._resource_request:
                continue
            self._resource_loading = False
            if error:
                self.status_var.set(f"Map resources unavailable: {error}")
            else:
                self.map_profiles = catalog.models
                self.map_textures = catalog.textures
                self.resource_digest = catalog.source_sha256
                found = len({model.casefold() for model in self.map_models} & catalog.models.keys())
                if (self.project.get("texture_overrides") or self.project.get("model_scales")) and \
                        self.project.get("res_sha256") != catalog.source_sha256:
                    self.status_var.set("The companion .xRes differs from this project's resource source.")
                else:
                    self.status_var.set(f"Loaded {found} map model outlines and {len(catalog.textures)} textures.")
                self.draw()
        if self._resource_loading:
            self.after(150, self._poll_resources)

    def open_3d_view(self) -> tk.Toplevel | None:
        if not self.map_instances:
            messagebox.showinfo("3D view", "Open an extracted .xMap first.", parent=self)
            return None
        if not self.map_profiles:
            messagebox.showinfo("3D view", "Wait for the companion .xRes model bounds to load.", parent=self)
            return None
        source = self.map_source
        if self.map_selected is not None:
            camera = list(self._map_transform(self.map_selected)[:3])
        else:
            x, z = self._world_raw(self.canvas.winfo_width() / 2, self.canvas.winfo_height() / 2)
            camera = [x, 0.0, z]
        window = tk.Toplevel(self)
        window.title("Map Lab isometric model bounds")
        window.geometry("1000x690")
        panel = ttk.Frame(window, padding=10)
        panel.pack(fill="both", expand=True)
        toolbar = ttk.Frame(panel)
        toolbar.pack(fill="x", pady=(0, 8))
        radius_var = tk.DoubleVar(value=250)
        angle_var = tk.StringVar(value="0°")
        info_var = tk.StringVar()
        ttk.Label(toolbar, text="Radius").pack(side="left")
        ttk.Scale(toolbar, from_=80, to=700, variable=radius_var, orient="horizontal",
                  length=150, command=lambda _: redraw()).pack(side="left", padx=(7, 15))
        ttk.Label(toolbar, text="View").pack(side="left")
        angle = ttk.Combobox(toolbar, textvariable=angle_var,
                             values=("0°", "90°", "180°", "270°"), state="readonly", width=6)
        angle.pack(side="left", padx=(7, 15))
        angle.bind("<<ComboboxSelected>>", lambda _: redraw())

        def center_selected() -> None:
            if self.map_selected is not None and self.map_source == source:
                camera[:] = self._map_transform(self.map_selected)[:3]
                redraw()

        ttk.Button(toolbar, text="Center selected", command=center_selected).pack(side="left")
        ttk.Button(toolbar, text="Refresh", command=lambda: redraw()).pack(side="left", padx=(7, 0))
        canvas = tk.Canvas(panel, bg="#101d29", highlightthickness=1,
                           highlightbackground="#35505c")
        canvas.pack(fill="both", expand=True)
        canvas.bind("<Configure>", lambda _: redraw())
        ttk.Label(panel, textvariable=info_var).pack(anchor="w", pady=(7, 0))
        edit_bar = ttk.Frame(panel)
        edit_bar.pack(fill="x", pady=(6, 0))

        def edit_selected(height: float = 0, yaw: float = 0) -> None:
            if self.map_selected is None or self.map_source != source:
                return
            index = self.map_selected
            current = self._map_transform(index)
            self.mode_var.set("Map objects")
            self._select_map(index)
            self.y_var.set(str(current[1] + height))
            self.ry_var.set(str(current[4] + yaw))
            self.apply()
            redraw()

        for label, height, yaw in (("Lower 5", -5, 0), ("Raise 5", 5, 0),
                                   ("Rotate -90°", 0, -90), ("Rotate +90°", 0, 90)):
            ttk.Button(edit_bar, text=label,
                       command=lambda h=height, y=yaw: edit_selected(h, y)).pack(side="left", padx=(0, 7))
        ttk.Label(edit_bar, text="Click to select; right or middle drag to pan; wheel to zoom. Undo works in Map Lab.").pack(side="left")

        def redraw() -> None:
            canvas.delete("all")
            if self.map_source != source:
                info_var.set("The source map changed. Reopen this view for the new map.")
                return
            width, height = canvas.winfo_width(), canvas.winfo_height()
            if width < 2 or height < 2:
                return
            radius = max(80, radius_var.get())
            scale = min(width / (radius * 3), height / (radius * 2))
            origin = (width / 2, height * .64)
            turn = int(angle_var.get().rstrip("°")) // 90
            for distance in range(-int(radius), int(radius) + 1, 50):
                for along_x in (True, False):
                    start = (camera[0] - radius, camera[1], camera[2] + distance) if along_x else (
                        camera[0] + distance, camera[1], camera[2] - radius)
                    end = (camera[0] + radius, camera[1], camera[2] + distance) if along_x else (
                        camera[0] + distance, camera[1], camera[2] + radius)
                    a = iso_point(*start, camera, origin, scale, turn)
                    b = iso_point(*end, camera, origin, scale, turn)
                    canvas.create_line(*a, *b, fill="#263a46")
            nearby = []
            removed = set(self.project.get("map_removed", []))
            changed = self.project.get("map_changes", {})
            for index in range(self._map_total()):
                if index in removed:
                    continue
                transform = self._map_transform(index)
                distance = max(abs(transform[0] - camera[0]), abs(transform[2] - camera[2]))
                if distance > radius:
                    continue
                profile = self._profile_for(index)
                if profile is None:
                    continue
                dx, dz = camera_axes(transform[0] - camera[0], transform[2] - camera[2], turn)
                nearby.append((distance, dx + dz, index, profile, transform))
            nearby.sort(key=lambda item: item[0])
            visible = sorted(nearby[:260], key=lambda item: item[1])
            for _, _, index, profile, transform in visible:
                sides, top = box_faces(profile, transform, tuple(camera), origin, scale, turn)
                selected = index == self.map_selected
                edited = str(index) in changed or index >= len(self.map_instances)
                top_color = "#42d5c6" if selected else "#c29261" if edited else "#708d9b"
                side_color = "#21867e" if selected else "#745536" if edited else "#3d5865"
                tag = f"mapobj_{index}"
                for side_number, (_, polygon) in enumerate(sides):
                    canvas.create_polygon(*polygon, fill=side_color if side_number % 2 else "#304b57",
                                          outline="#172d36", tags=(tag,))
                canvas.create_polygon(*top, fill=top_color, outline="#b7cbd0" if selected else "#405963",
                                      width=2 if selected else 1, tags=(tag,))
            info_var.set(f"{len(visible)} model bounds near X {camera[0]:.0f}, Z {camera[2]:.0f}"
                         + (f"  |  selected #{self.map_selected}" if self.map_selected is not None else ""))

        def select_from_view(_: tk.Event) -> None:
            if self.map_source != source:
                return
            for tag in canvas.gettags("current"):
                if tag.startswith("mapobj_"):
                    index = int(tag[7:])
                    self.mode_var.set("Map objects")
                    self._select_map(index, center=True)
                    camera[:] = self._map_transform(index)[:3]
                    redraw()
                    break

        drag_at: list[tuple[int, int] | None] = [None]

        def pan_start(event: tk.Event) -> None:
            drag_at[0] = (event.x, event.y)

        def pan_drag(event: tk.Event) -> None:
            if drag_at[0] is None:
                return
            before_x, before_y = drag_at[0]
            scale = min(canvas.winfo_width() / (max(80, radius_var.get()) * 3),
                        canvas.winfo_height() / (max(80, radius_var.get()) * 2))
            if scale <= 0:
                return
            turn = int(angle_var.get().rstrip("°")) // 90
            camera[:] = pan_camera(tuple(camera), event.x - before_x, event.y - before_y,
                                   scale, turn)
            drag_at[0] = (event.x, event.y)
            redraw()

        def zoom_steps(direction: int) -> None:
            radius_var.set(max(80, min(700, radius_var.get() * (0.8 if direction > 0 else 1.25))))
            redraw()

        canvas.bind("<Button-1>", select_from_view)
        for button in (2, 3):
            canvas.bind(f"<ButtonPress-{button}>", pan_start)
            canvas.bind(f"<B{button}-Motion>", pan_drag)
            canvas.bind(f"<ButtonRelease-{button}>", lambda _: drag_at.__setitem__(0, None))
        canvas.bind("<MouseWheel>", lambda event: zoom_steps(1 if event.delta > 0 else -1))
        canvas.bind("<Button-4>", lambda _: zoom_steps(1))
        canvas.bind("<Button-5>", lambda _: zoom_steps(-1))
        window.after(0, redraw)
        return window

    def open_textures(self) -> None:
        if not self.map_source:
            messagebox.showinfo("Open a map", "Open an extracted .xMap first.", parent=self)
            return
        if not self.map_textures:
            messagebox.showinfo("Textures loading", "Wait for the companion .xRes catalog to load.", parent=self)
            return
        window = tk.Toplevel(self)
        window.title("Map Lab textures")
        window.geometry("680x790")
        frame = ttk.Frame(window, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Map textures", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Replace a DDS with the same header and byte size; * marks a replacement.",
                  wraplength=590).pack(anchor="w", pady=(4, 10))
        filter_var = tk.StringVar()
        ttk.Entry(frame, textvariable=filter_var).pack(fill="x", pady=(0, 8))
        listing = ttk.Frame(frame)
        listing.pack(fill="both", expand=True)
        names = tk.Listbox(listing, bg="#172632", fg="#e4f1f2", selectbackground="#177f91")
        scrollbar = ttk.Scrollbar(listing, orient="vertical", command=names.yview)
        names.configure(yscrollcommand=scrollbar.set)
        names.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        detail_var = tk.StringVar()
        ttk.Label(frame, textvariable=detail_var, wraplength=590).pack(anchor="w", pady=(8, 0))
        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=(10, 0))
        preview_status = tk.StringVar(value="Choose Preview to inspect the selected DDS.")
        ttk.Label(frame, textvariable=preview_status).pack(anchor="w", pady=(12, 4))
        preview_label = ttk.Label(frame)
        preview_label.pack(anchor="center")
        visible: list[str] = []
        archive: list[bytes | None] = [None]
        archive_lock = threading.Lock()
        preview_busy = [False]
        source = self.map_source.with_suffix(".xRes")

        def selected_name() -> str | None:
            selection = names.curselection()
            return visible[selection[0]] if selection else None

        def show_detail(_event=None) -> None:
            name = selected_name()
            if name is None:
                detail_var.set("")
                return
            info = self.map_textures[name.casefold()]
            replacement = self.project.get("texture_overrides", {}).get(info.name)
            detail_var.set(f"{info.size:,} bytes  |  " + (replacement or "Original texture"))

        def refresh(keep: str | None = None) -> None:
            selected = keep or selected_name()
            visible[:] = [info.name for info in sorted(self.map_textures.values(), key=lambda item: item.name.casefold())
                          if filter_var.get().casefold() in info.name.casefold()]
            names.delete(0, "end")
            overrides = self.project.get("texture_overrides", {})
            for name in visible:
                names.insert("end", ("* " if name in overrides else "  ") + name)
            if visible:
                index = visible.index(selected) if selected in visible else 0
                names.selection_set(index)
                names.see(index)
            show_detail()

        def replace() -> None:
            name = selected_name()
            if name is None:
                return
            chosen = filedialog.askopenfilename(title=f"Choose replacement for {name}",
                                                filetypes=[("DDS texture", "*.dds"), ("All files", "*")],
                                                parent=window)
            if not chosen:
                return
            try:
                info = self.map_textures[name.casefold()]
                replacement = Path(chosen).read_bytes()
                if len(replacement) != info.size or dds_header(replacement) != info.header:
                    raise ValueError("Replacement needs the original DDS header and byte size")
                if self.project.get("texture_overrides") and self.project.get("res_sha256") != self.resource_digest:
                    raise ValueError("This project belongs to a different .xRes source")
                before = self._layout_snapshot()
                self.project.setdefault("texture_overrides", {})[name] = str(Path(chosen).resolve())
                self.project["res_sha256"] = self.resource_digest
                self._record_layout(before)
            except (OSError, ValueError) as error:
                messagebox.showerror("Cannot replace texture", str(error), parent=window)
                return
            refresh(name)
            self.status_var.set(f"Queued texture replacement: {name}")

        def remove() -> None:
            name = selected_name()
            if name is None or name not in self.project.get("texture_overrides", {}):
                return
            before = self._layout_snapshot()
            del self.project["texture_overrides"][name]
            self._record_layout(before)
            refresh(name)
            self.status_var.set(f"Removed texture replacement: {name}")

        def extract() -> None:
            name = selected_name()
            if name is None:
                return
            chosen = filedialog.asksaveasfilename(title=f"Export original {name}", initialfile=name,
                                                  defaultextension=".dds", parent=window,
                                                  filetypes=[("DDS texture", "*.dds")])
            if not chosen:
                return
            source = self.map_source.with_suffix(".xRes")
            self.status_var.set(f"Extracting {name} from .xRes…")

            def worker() -> None:
                try:
                    extract_texture(source, name, Path(chosen))
                    self.after(0, lambda: self.status_var.set(f"Exported original texture to {chosen}"))
                except (OSError, ValueError) as error:
                    self.after(0, lambda error=error: messagebox.showerror("Cannot export texture", str(error),
                                                                           parent=self))

            threading.Thread(target=worker, daemon=True).start()

        def preview() -> None:
            name = selected_name()
            if name is None or preview_busy[0]:
                return
            replacement = self.project.get("texture_overrides", {}).get(name)
            preview_busy[0] = True
            preview_status.set(f"Loading {'replacement' if replacement else 'original'} {name}…")

            def worker() -> None:
                try:
                    if replacement:
                        member = Path(replacement).read_bytes()
                    else:
                        with archive_lock:
                            if archive[0] is None:
                                archive[0] = decode(source.read_bytes())
                            member = texture_member(archive[0], name)
                    width, height, ppm = preview_ppm(member)
                    self.after(0, lambda: finish(name, replacement, width, height, ppm, None))
                except (OSError, ValueError) as error:
                    self.after(0, lambda error=error: finish(name, replacement, 0, 0, None, str(error)))

            def finish(name: str, replacement: str | None, width: int, height: int,
                       ppm: bytes | None, error: str | None) -> None:
                preview_busy[0] = False
                if not window.winfo_exists():
                    return
                if error:
                    preview_status.set(error)
                    return
                image = tk.PhotoImage(data=ppm, format="PPM", master=window)
                preview_label.configure(image=image)
                preview_label.image = image
                preview_status.set(f"{name}: {width} × {height} preview " +
                                   ("(replacement)" if replacement else "(original)"))

            threading.Thread(target=worker, daemon=True).start()

        def paint() -> None:
            name = selected_name()
            if name is None:
                return
            info = self.map_textures[name.casefold()]
            alpha_only = (info.header[84:88] == bytes(4) and
                          info.header[88:108] == struct.pack("<IIIII", 8, 0, 0, 0, 255))
            if info.header[84:88] not in (b"DXT1", b"DXT3", b"DXT5") and not alpha_only:
                messagebox.showinfo("Paint texture", "This DDS format cannot be painted yet.", parent=window)
                return
            original_map = self.map_source
            original_digest = self.resource_digest
            replacement = self.project.get("texture_overrides", {}).get(name)
            painter = tk.Toplevel(window)
            painter.title(f"Paint {name}")
            painter.geometry("430x490")
            panel = ttk.Frame(painter, padding=12)
            panel.pack(fill="both", expand=True)
            hint = ("Paint opacity on this 8-bit mask. Black clears it; white fills it." if alpha_only else
                    "Paint color on this texture. Alpha and DDS layout stay intact.")
            ttk.Label(panel, text=hint,
                      wraplength=400).pack(anchor="w")
            canvas = tk.Canvas(panel, width=320, height=320, bg="#27313a", highlightthickness=0)
            canvas.pack(pady=8)
            controls = ttk.Frame(panel)
            controls.pack(fill="x")
            color_var = tk.StringVar(value="#ffffff" if alpha_only else "#ff5533")
            size_var = tk.DoubleVar(value=16)
            ttk.Label(controls, text="Opacity" if alpha_only else "Color").pack(side="left")
            ttk.Entry(controls, textvariable=color_var, width=9).pack(side="left", padx=(5, 5))

            def choose_color() -> None:
                chosen = colorchooser.askcolor(color=color_var.get(), parent=painter)[1]
                if chosen:
                    color_var.set(chosen)

            ttk.Button(controls, text="Choose", command=choose_color).pack(side="left")
            ttk.Label(controls, text="Radius").pack(side="left", padx=(12, 4))
            ttk.Scale(controls, from_=2, to=60, variable=size_var, orient="horizontal",
                      length=100).pack(side="left")
            status = tk.StringVar(value="Loading DDS texture...")
            ttk.Label(panel, textvariable=status, wraplength=400).pack(anchor="w", pady=(8, 0))
            actions_paint = ttk.Frame(panel)
            actions_paint.pack(fill="x", pady=(8, 0))
            member: list[bytes | None] = [None]
            dimensions = [320, 320]
            strokes: list[BrushStroke] = []
            last = [None]
            last_saved: list[Path | None] = [None]
            saving = [False]
            save_result: queue.Queue[tuple[Path, str | None]] = queue.Queue()
            load_result: queue.Queue[tuple[bytes | None, int, int, bytes | None, str | None]] = queue.Queue()

            def redraw_strokes() -> None:
                canvas.delete("brush")
                width, height = dimensions
                for stroke in strokes:
                    px, py = stroke.x * width, stroke.y * height
                    radius = stroke.radius * max(width, height)
                    if alpha_only:
                        shade = sum(stroke.color) // 3
                        color = "#%02x%02x%02x" % (shade, shade, shade)
                    else:
                        color = "#%02x%02x%02x" % stroke.color
                    canvas.create_oval(px-radius, py-radius, px+radius, py+radius,
                                       fill=color, outline="", stipple="gray50", tags="brush")
                status.set(f"{len(strokes)} brush marks. Save DDS to use this texture in the mod.")

            def mark(event: tk.Event) -> None:
                if member[0] is None or saving[0]:
                    return
                color = color_var.get().strip()
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                    status.set("Color must be #RRGGBB.")
                    return
                width, height = dimensions
                px, py = min(max(event.x, 0), width), min(max(event.y, 0), height)
                if last[0] and (px-last[0][0]) ** 2 + (py-last[0][1]) ** 2 < 9:
                    return
                last[0] = (px, py)
                strokes.append(BrushStroke(px / width, py / height, size_var.get() / max(width, height),
                                           tuple(bytes.fromhex(color[1:]))))
                redraw_strokes()

            canvas.bind("<Button-1>", mark)
            canvas.bind("<B1-Motion>", mark)
            canvas.bind("<ButtonRelease-1>", lambda _: last.__setitem__(0, None))

            def undo_stroke() -> None:
                if strokes:
                    strokes.pop()
                    redraw_strokes()

            ttk.Button(actions_paint, text="Undo mark", command=undo_stroke).pack(side="left")

            def save_painted() -> None:
                if member[0] is None or not strokes or saving[0]:
                    return
                if self.map_source != original_map or self.resource_digest != original_digest or (
                    self.project.get("texture_overrides") and
                    self.project.get("res_sha256") != original_digest
                ):
                    status.set("The map resource source changed; reopen the texture before saving.")
                    return
                chosen = filedialog.asksaveasfilename(title=f"Save painted {name}",
                                                     initialfile=Path(name).stem + "-paint.dds",
                                                     defaultextension=".dds", parent=painter,
                                                     filetypes=[("DDS texture", "*.dds")])
                if not chosen:
                    return
                target = Path(chosen).resolve()
                if (replacement and target == Path(replacement).resolve()) or target == last_saved[0]:
                    status.set("Choose a new DDS filename to keep the previous replacement available for Undo.")
                    return
                saving[0] = True
                status.set("Encoding painted DDS and mip levels...")
                chosen_strokes = list(strokes)
                input_bytes = member[0]

                def encode_worker() -> None:
                    temporary: Path | None = None
                    try:
                        result = paint_dds(input_bytes, chosen_strokes)
                        if len(result) != info.size or dds_header(result) != info.header:
                            raise ValueError("Painted DDS no longer matches the source texture layout")
                        descriptor, path = tempfile.mkstemp(prefix=".edf2027-paint-", dir=target.parent)
                        temporary = Path(path)
                        with os.fdopen(descriptor, "wb") as handle:
                            handle.write(result)
                        os.replace(temporary, target)
                        temporary = None
                        save_result.put((target, None))
                    except (OSError, ValueError) as error:
                        if temporary is not None:
                            temporary.unlink(missing_ok=True)
                        save_result.put((target, str(error)))

                threading.Thread(target=encode_worker, daemon=True).start()
                self.after(50, poll_save)

            def poll_save() -> None:
                try:
                    target, error = save_result.get_nowait()
                except queue.Empty:
                    self.after(50, poll_save)
                    return
                finish_save(target, error)

            def finish_save(target: Path, error: str | None) -> None:
                saving[0] = False
                if error:
                    if painter.winfo_exists():
                        status.set(error)
                    return
                if self.map_source != original_map or self.resource_digest != original_digest:
                    self.status_var.set(f"Painted DDS saved to {target}; reopen its map to attach it.")
                    return
                before = self._layout_snapshot()
                self.project.setdefault("texture_overrides", {})[name] = str(target)
                self.project["res_sha256"] = original_digest
                self._record_layout(before)
                last_saved[0] = target
                if window.winfo_exists():
                    refresh(name)
                self.status_var.set(f"Painted texture queued: {name}")
                if painter.winfo_exists():
                    status.set(f"Saved and queued {target.name}")

            ttk.Button(actions_paint, text="Save DDS and use in mod", command=save_painted).pack(side="right")

            def load_worker() -> None:
                try:
                    if replacement:
                        data = Path(replacement).read_bytes()
                    else:
                        with archive_lock:
                            if archive[0] is None:
                                archive[0] = decode(source.read_bytes())
                            data = texture_member(archive[0], name)
                    width, height, ppm = preview_ppm(data)
                    load_result.put((data, width, height, ppm, None))
                except (OSError, ValueError) as error:
                    load_result.put((None, 0, 0, None, str(error)))

            def poll_load() -> None:
                if not painter.winfo_exists():
                    return
                try:
                    data, width, height, ppm, error = load_result.get_nowait()
                except queue.Empty:
                    painter.after(50, poll_load)
                    return
                finish_load(data, width, height, ppm, error)

            def finish_load(data: bytes | None, width: int, height: int,
                            ppm: bytes | None, error: str | None) -> None:
                if not painter.winfo_exists():
                    return
                if error:
                    status.set(error)
                    return
                member[0] = data
                dimensions[:] = [width, height]
                canvas.configure(width=width, height=height)
                image = tk.PhotoImage(data=ppm, format="PPM", master=painter)
                canvas.create_image(0, 0, image=image, anchor="nw")
                canvas.image = image
                status.set("Drag on the texture to paint opacity, then save the DDS." if alpha_only else
                           "Drag on the texture to paint color, then save the DDS.")

            threading.Thread(target=load_worker, daemon=True).start()
            painter.after(50, poll_load)

        ttk.Button(actions, text="Preview", command=preview).pack(side="left", padx=(0, 7))
        ttk.Button(actions, text="Paint", command=paint).pack(side="left", padx=(0, 7))
        ttk.Button(actions, text="Export original DDS", command=extract).pack(side="left")
        ttk.Button(actions, text="Use replacement DDS", command=replace).pack(side="left", padx=(7, 0))
        ttk.Button(actions, text="Remove replacement", command=remove).pack(side="left", padx=(7, 0))
        names.bind("<<ListboxSelect>>", show_detail)
        filter_var.trace_add("write", lambda *_: refresh())
        refresh()

    def open_xmap(self) -> None:
        chosen = filedialog.askopenfilename(title="Choose an extracted .xMap file",
                                             filetypes=[("EDF map", "*.xMap"), ("All files", "*")])
        if not chosen:
            return
        try:
            self._attach_xmap(Path(chosen))
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot open map", str(error))

    def open_mission_map(self) -> None:
        if self.game_root is None:
            messagebox.showinfo("Mission map", "Choose the extracted game folder through Game files first.")
            return
        mission = self.mission_var.get().strip()
        try:
            if any(Path(edit["source_path"]).parent.name != mission
                   for edit in self.project.get("bvm_edits", {}).values()):
                raise ValueError("This project has BVM edits for another mission; save them in that project first")
            source = mission_map(self.game_root, mission)
            self._attach_xmap(source)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot open mission map", str(error))

    def export_map(self) -> None:
        if not self.map_source:
            messagebox.showinfo("Open a map", "Open an extracted .xMap file first.")
            return
        changes = {int(key): tuple(value) for key, value in self.project.get("map_changes", {}).items()}
        clones = [(clone["source_index"], tuple(clone["transform"]))
                  for clone in self.project.get("map_clones", [])]
        removed = set(self.project.get("map_removed", []))
        scales = self.project.get("model_scales", {})
        if not changes and not clones and not removed and not scales:
            messagebox.showinfo("No map edits", "Move, duplicate, remove, or scale a map object first.")
            return
        chosen = filedialog.asksaveasfilename(title="Export to mod/assets/MapXX/MapXX.xMap",
                                               initialfile=self.map_source.name,
                                               defaultextension=".xMap",
                                               filetypes=[("EDF map", "*.xMap")])
        if not chosen:
            return
        try:
            validate_project(self.project)
            if hashlib.sha256(self.map_source.read_bytes()).hexdigest() != self.project["map_sha256"]:
                raise ValueError("the source .xMap changed since this project was saved")
            if scales:
                destination = Path(chosen).resolve()
                companion = destination.with_suffix(".xRes")
                source_res = self.map_source.with_suffix(".xRes")
                if not source_res.is_file():
                    raise ValueError("the companion .xRes is needed for model scaling")
                if destination == self.map_source.resolve() or companion == source_res.resolve():
                    raise ValueError("cannot overwrite the original .xMap or .xRes")
                if companion.exists():
                    raise ValueError(f"Choose a destination without an existing {companion.name}")
                with tempfile.TemporaryDirectory(prefix=".map-lab-export-", dir=destination.parent) as temp:
                    staged_map = Path(temp) / destination.name
                    staged_res = Path(temp) / companion.name
                    export_patch(self.map_source, staged_map, changes, clones, removed, scales)
                    export_resource_overrides(source_res, staged_res,
                                              {name: Path(path) for name, path in
                                               self.project.get("texture_overrides", {}).items()},
                                              scales, self.project["res_sha256"])
                    staged_res.replace(companion)
                    try:
                        staged_map.replace(destination)
                    except OSError:
                        companion.unlink(missing_ok=True)
                        raise
            else:
                export_patch(self.map_source, Path(chosen), changes, clones, removed)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot export map", str(error)); return
        self.status_var.set(f"Exported {len(changes)} moves, {len(clones)} new, {len(removed)} removed objects"
                            f" and {len(scales)} model scales to {chosen}"
                            + (" with companion .xRes" if scales else ""))

    def build_mod(self) -> None:
        if self._build_busy:
            return
        self._sync_project()
        parent = filedialog.askdirectory(title="Choose parent folder for the new mod")
        if not parent:
            return
        default_id = "".join(char if char.isalnum() and char.isascii() else "-"
                             for char in self.project["name"].lower()).strip("-") or "new-mod"
        mod_id = simpledialog.askstring("Mod ID", "Mod ID (lowercase letters, numbers, - . _)",
                                        initialvalue=default_id, parent=self)
        if not mod_id:
            return
        project, source = deepcopy(self.project), self.map_source
        self._build_busy = True
        self.status_var.set("Building mod pack and applying map resource edits…")

        def worker() -> None:
            try:
                output = build_project_mod(project, Path(parent) / mod_id, mod_id, source)
                self.after(0, lambda: finish(output, None))
            except (OSError, ValueError) as error:
                self.after(0, lambda error=error: finish(None, str(error)))

        def finish(output: Path | None, error: str | None) -> None:
            self._build_busy = False
            if error:
                self.status_var.set(f"Mod build failed: {error}")
                messagebox.showerror("Cannot build mod", error, parent=self)
            else:
                self.status_var.set(f"Built mod pack: {output}")
                messagebox.showinfo("Mod built", f"Created {output}\nUse tools/mods.py to stage or launch it.",
                                    parent=self)

        threading.Thread(target=worker, daemon=True).start()

    def open_mod_loader(self) -> None:
        from mod_loader_ui import ModLoader
        ModLoader(self, self.game_root)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="EDF2027 Map Lab")
    parser.add_argument("--city", type=Path, help="Open a project JSON or extracted xMap in City Studio")
    args = parser.parse_args()
    app = MapEditor()
    if args.city:
        try:
            if args.city.suffix.lower() == ".json":
                app.open(args.city)
            else:
                app._attach_xmap(args.city.resolve())
            if app.map_source:
                app.game_root = app.map_source.parent.parent
                app.after(100, app.open_city)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot open city", str(error), parent=app)
    app.mainloop()
