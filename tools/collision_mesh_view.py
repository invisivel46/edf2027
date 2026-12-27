"""Read-only isometric preview of a selected XMAP model's SSC triangles."""

from __future__ import annotations

from collections.abc import Callable
import tkinter as tk
from tkinter import ttk

from map_iso import camera_axes, iso_point, pan_camera
from xmap_collision import (CollisionBounds, CollisionMesh, transform_collision_vertex)


class CollisionMeshView(tk.Toplevel):
    def __init__(self, parent: tk.Misc, model: str, transform: tuple[float, ...],
                 groups: tuple[tuple[CollisionBounds, ...], ...],
                 load_mesh: Callable[[int], CollisionMesh],
                 model_scale: tuple[float, float, float] = (1, 1, 1)) -> None:
        super().__init__(parent)
        self.title(f"SSC collision mesh · {model}")
        self.geometry("980x680")
        self.minsize(580, 400)
        self.transform = transform
        self.model_scale = model_scale
        self.groups = groups
        self.load_mesh = load_mesh
        self.meshes: dict[int, CollisionMesh] = {}
        self.angle = tk.StringVar(value="0°")
        self.group = tk.StringVar(value="1")
        self.wireframe = tk.BooleanVar(value=True)
        self.info = tk.StringVar()
        self.zoom = 1.0
        self.drag_at: tuple[int, int] | None = None
        self.camera = list(self._group_center(0))

        frame = ttk.Frame(self, padding=10)
        frame.pack(fill="both", expand=True)
        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", pady=(0, 7))
        ttk.Label(toolbar, text="SSC group").pack(side="left")
        choices = [str(index + 1) for index in range(len(groups))]
        selector = ttk.Combobox(toolbar, textvariable=self.group, values=choices,
                                width=5, state="readonly")
        selector.pack(side="left", padx=(6, 12))
        selector.bind("<<ComboboxSelected>>", self._switch_group)
        ttk.Label(toolbar, text="View").pack(side="left")
        angle = ttk.Combobox(toolbar, textvariable=self.angle,
                             values=("0°", "90°", "180°", "270°"), width=6, state="readonly")
        angle.pack(side="left", padx=(6, 12))
        angle.bind("<<ComboboxSelected>>", lambda _: self.redraw())
        ttk.Checkbutton(toolbar, text="Wireframe", variable=self.wireframe,
                        command=self.redraw).pack(side="left")
        ttk.Button(toolbar, text="Center", command=self._center).pack(side="left", padx=(12, 0))
        ttk.Label(frame, text="Read-only SSC triangles · yaw applied · drag to pan · wheel to zoom",
                  wraplength=880).pack(anchor="w", pady=(0, 7))
        self.canvas = tk.Canvas(frame, bg="#101d29", highlightthickness=1,
                                highlightbackground="#35505c")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.redraw())
        self.canvas.bind("<ButtonPress-1>", self._pan_start)
        self.canvas.bind("<B1-Motion>", self._pan_drag)
        self.canvas.bind("<ButtonRelease-1>", lambda _: setattr(self, "drag_at", None))
        self.canvas.bind("<MouseWheel>", lambda event: self._zoom(1 if event.delta > 0 else -1))
        self.canvas.bind("<Button-4>", lambda _: self._zoom(1))
        self.canvas.bind("<Button-5>", lambda _: self._zoom(-1))
        ttk.Label(frame, textvariable=self.info).pack(anchor="w", pady=(7, 0))
        self.after(0, self.redraw)

    def _group_center(self, group: int) -> tuple[float, float, float]:
        bounds = self.groups[group]
        minima = [min(box.center[axis] - box.half[axis] for box in bounds) for axis in range(3)]
        maxima = [max(box.center[axis] + box.half[axis] for box in bounds) for axis in range(3)]
        local = tuple((minima[axis] + maxima[axis]) / 2 for axis in range(3))
        return transform_collision_vertex(local, self.transform)

    def _size(self, group: int) -> float:
        bounds = self.groups[group]
        return max(max(box.center[axis] + box.half[axis] for box in bounds) -
                   min(box.center[axis] - box.half[axis] for box in bounds)
                   for axis in range(3))

    def _scale(self) -> float:
        size = max(2.0, self._size(int(self.group.get()) - 1))
        return min(self.canvas.winfo_width(), self.canvas.winfo_height()) / (size * 2.3) * self.zoom

    def _center(self) -> None:
        self.camera[:] = self._group_center(int(self.group.get()) - 1)
        self.redraw()

    def _switch_group(self, _event: tk.Event) -> None:
        self._center()

    def _zoom(self, direction: int) -> None:
        self.zoom = max(0.08, min(30, self.zoom * (1.2 if direction > 0 else 1 / 1.2)))
        self.redraw()

    def _pan_start(self, event: tk.Event) -> None:
        self.drag_at = (event.x, event.y)

    def _pan_drag(self, event: tk.Event) -> None:
        if self.drag_at is None:
            return
        previous_x, previous_y = self.drag_at
        self.camera[:] = pan_camera(tuple(self.camera), event.x - previous_x,
                                     event.y - previous_y, self._scale(),
                                     int(self.angle.get().rstrip("°")) // 90)
        self.drag_at = (event.x, event.y)
        self.redraw()

    def redraw(self) -> None:
        self.canvas.delete("all")
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 2 or height < 2:
            return
        group = int(self.group.get()) - 1
        try:
            if group not in self.meshes:
                self.meshes[group] = self.load_mesh(group)
            mesh = self.meshes[group]
        except ValueError as error:
            self.info.set(str(error))
            return
        origin = (width / 2, height / 2)
        scale = self._scale()
        turn = int(self.angle.get().rstrip("°")) // 90
        rendered = []
        for triangle in mesh.triangles:
            vertices = [transform_collision_vertex(tuple(value * self.model_scale[axis]
                                                         for axis, value in enumerate(vertex)),
                                                   self.transform)
                        for vertex in triangle.vertices]
            depth = sum(sum(camera_axes(point[0] - self.camera[0], point[2] - self.camera[2], turn))
                        for point in vertices) / 3
            polygon = [coordinate for point in vertices
                       for coordinate in iso_point(*point, tuple(self.camera), origin, scale, turn)]
            rendered.append((depth, triangle.part, polygon))
        palette = ("#53c5c1", "#a1c7ef", "#c9a0ed", "#e7b879")
        for _, part, polygon in sorted(rendered, key=lambda item: item[0]):
            color = palette[part % len(palette)]
            self.canvas.create_polygon(*polygon, fill="" if self.wireframe.get() else "#24414c",
                                       outline=color, width=1)
        self.info.set(f"SSC group {group + 1}: showing {len(mesh.triangles):,} of {mesh.total:,} "
                      f"triangles across {mesh.parts} entries. This is a sampled geometry preview.")
