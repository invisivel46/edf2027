"""Top-down editor for existing mission XPTH route points."""

from __future__ import annotations

from pathlib import Path
import hashlib
import math
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from sgsl import decode
from xpath import PathLink, PathPoint, group_labels, links, move_points, points


class XPathEditor(tk.Toplevel):
    def __init__(self, parent: tk.Misc, source: Path,
                 initial: dict[int, tuple[float, float, float]] | None = None,
                 on_save: Callable[[Path, str, dict[int, tuple[float, float, float]],
                                    dict[tuple[int, int], int]], None] | None = None,
                 initial_links: dict[tuple[int, int], int] | None = None):
        compressed = source.read_bytes()
        self.source = source
        self.source_sha256 = hashlib.sha256(compressed).hexdigest()
        decoded = decode(compressed)
        self.entries = points(decoded)
        self.group_labels = group_labels(decoded)
        self.links = links(decoded)
        self.changes = dict(initial or {})
        self.link_changes = dict(initial_links or {})
        self.links_by_slot = {(link.source, link.slot): link for link in self.links}
        if any(index < 0 or index >= len(self.entries) for index in self.changes):
            raise ValueError("saved XPTH point index is outside the source file")
        if any(key not in self.links_by_slot or not 0 <= target < len(self.entries)
               for key, target in self.link_changes.items()):
            raise ValueError("saved XPTH link does not resolve in the source file")
        self.on_save = on_save
        self.selected: int | None = None
        self.scale = 0.6
        self.origin = (450.0, 330.0)
        self.drag_before: tuple[dict, dict] | None = None
        self.drag_start: tuple[float, float] | None = None
        self.pan_last: tuple[int, int] | None = None
        self.undo_stack: list[tuple[dict, dict]] = []
        self.redo_stack: list[tuple[dict, dict]] = []
        super().__init__(parent)
        self.title(f"Map Lab mission routes — {source.parent.name}/{source.name}")
        self.geometry("1000x700")
        self.minsize(700, 460)
        self.x_var = tk.StringVar()
        self.y_var = tk.StringVar()
        self.z_var = tk.StringVar()
        self.target_var = tk.StringVar()
        self.status_var = tk.StringVar(value=f"{len(self.entries)} existing route points, "
                                           f"{len(self.links)} resolved links")
        self._build()
        self.after_idle(self.fit)

    def _build(self) -> None:
        frame = ttk.Frame(self, padding=10)
        frame.pack(fill="both", expand=True)
        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", pady=(0, 8))
        ttk.Label(toolbar, text="Mission routes", font=("Segoe UI", 13, "bold")).pack(side="left")
        for label, action in (("Fit", self.fit), ("Undo", self.undo), ("Redo", self.redo),
                              ("Export .xPath", self.export), ("Use in Map Lab mod", self.save_to_project)):
            ttk.Button(toolbar, text=label, command=action).pack(side="right", padx=(5, 0))
        ttk.Label(frame, text="Move points and retarget resolved links. Labels come from the game file. "
                  "Drag a point or enter X/Y/Z; middle-drag pans and the wheel zooms.").pack(anchor="w", pady=(0, 8))
        body = ttk.Panedwindow(frame, orient="horizontal")
        body.pack(fill="both", expand=True)
        canvas_frame = ttk.Frame(body)
        body.add(canvas_frame, weight=4)
        self.canvas = tk.Canvas(canvas_frame, bg="#101d29", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind("<Button-1>", self.mouse_down)
        self.canvas.bind("<B1-Motion>", self.mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self.mouse_up)
        self.canvas.bind("<ButtonPress-2>", self.pan_start)
        self.canvas.bind("<B2-Motion>", self.pan_drag)
        self.canvas.bind("<ButtonRelease-2>", lambda _: setattr(self, "pan_last", None))
        self.canvas.bind("<MouseWheel>", self.zoom)
        self.canvas.bind("<Button-4>", lambda event: self.zoom_steps(event, 1))
        self.canvas.bind("<Button-5>", lambda event: self.zoom_steps(event, -1))
        side = ttk.Frame(body, padding=(8, 0, 0, 0))
        body.add(side, weight=1)
        list_frame = ttk.Frame(side)
        list_frame.pack(fill="both", expand=True)
        self.listing = tk.Listbox(list_frame, bg="#172632", fg="#e4f1f2",
                                  selectbackground="#177f91", exportselection=False,
                                  font=("Consolas", 10))
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.listing.yview)
        self.listing.configure(yscrollcommand=scroll.set)
        self.listing.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.listing.bind("<<ListboxSelect>>", self.list_select)
        for point in self.entries:
            group_name = self.group_labels[point.group]
            self.listing.insert("end", f"G{point.group + 1} {group_name or ''} · #{point.index:03d}"
                                f" {point.label or ''}")
        fields = ttk.Frame(side)
        fields.pack(fill="x", pady=(10, 0))
        for row, (label, var) in enumerate((("X", self.x_var), ("Y", self.y_var), ("Z", self.z_var))):
            ttk.Label(fields, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(fields, textvariable=var, width=14).grid(row=row, column=1, sticky="ew", pady=3)
        fields.columnconfigure(1, weight=1)
        actions = ttk.Frame(side)
        actions.pack(fill="x", pady=(6, 0))
        ttk.Button(actions, text="Apply", command=self.apply).pack(side="left")
        ttk.Button(actions, text="Revert point", command=self.revert).pack(side="left", padx=(5, 0))
        ttk.Label(side, text="Outgoing links").pack(anchor="w", pady=(10, 3))
        self.link_list = tk.Listbox(side, height=5, exportselection=False)
        self.link_list.pack(fill="x")
        self.link_list.bind("<<ListboxSelect>>", self.select_link)
        self.link_rows: list[PathLink] = []
        self.target_choice = ttk.Combobox(side, textvariable=self.target_var, state="readonly",
                                          values=[f"#{point.index} · G{point.group + 1}"
                                                  f" {point.label or ''}"
                                                  for point in self.entries])
        self.target_choice.pack(fill="x", pady=(5, 0))
        link_actions = ttk.Frame(side)
        link_actions.pack(fill="x", pady=(5, 0))
        ttk.Button(link_actions, text="Retarget link", command=self.retarget_link).pack(side="left")
        ttk.Button(link_actions, text="Revert link", command=self.revert_link).pack(side="left", padx=(5, 0))
        ttk.Label(frame, textvariable=self.status_var).pack(anchor="w", pady=(8, 0))

    def position(self, point: PathPoint) -> tuple[float, float, float]:
        return self.changes.get(point.index, (point.x, point.y, point.z))

    def _point(self, x: float, z: float) -> tuple[float, float]:
        return self.origin[0] + x * self.scale, self.origin[1] - z * self.scale

    def _world(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.origin[0]) / self.scale, (self.origin[1] - y) / self.scale

    def fit(self) -> None:
        if not self.entries:
            return
        xs = [self.position(point)[0] for point in self.entries]
        zs = [self.position(point)[2] for point in self.entries]
        width, height = max(200, self.canvas.winfo_width()), max(200, self.canvas.winfo_height())
        self.scale = max(0.03, min(4, min((width - 90) / max(100, max(xs) - min(xs)),
                                          (height - 90) / max(100, max(zs) - min(zs)))))
        self.origin = (width / 2 - (min(xs) + max(xs)) / 2 * self.scale,
                       height / 2 + (min(zs) + max(zs)) / 2 * self.scale)
        self.draw()

    def draw(self) -> None:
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
        colors = ("#62d4f2", "#fca43a", "#98dc79", "#c996f1", "#fa7e8f", "#ffe078")
        for link in self.links:
            source = self.entries[link.source]
            target_index = self.link_changes.get((link.source, link.slot), link.target)
            target = self.entries[target_index]
            sx, _, sz = self.position(source)
            tx, _, tz = self.position(target)
            x1, y1 = self._point(sx, sz)
            x2, y2 = self._point(tx, tz)
            highlighted = self.selected in (link.source, target_index)
            c.create_line(x1, y1, x2, y2, fill="#dce8ee" if highlighted else "#45616e",
                          width=2 if highlighted else 1,
                          arrow=tk.LAST if highlighted and link.source == self.selected else tk.NONE)
        for point in self.entries:
            x, _, z = self.position(point)
            px, py = self._point(x, z)
            color = colors[point.group % len(colors)]
            radius = 7 if point.index == self.selected else 4
            c.create_oval(px-radius, py-radius, px+radius, py+radius, fill=color,
                          outline="#ffffff" if point.index == self.selected else "")
            if point.index == self.selected or point.index in self.changes:
                c.create_text(px+10, py-10, anchor="w",
                              text=f"#{point.index} {point.label or ''}", fill=color)

    def select(self, index: int) -> None:
        self.selected = index
        point = self.entries[index]
        x, y, z = self.position(point)
        self.x_var.set(f"{x:g}")
        self.y_var.set(f"{y:g}")
        self.z_var.set(f"{z:g}")
        if self.listing.curselection() != (index,):
            self.listing.selection_clear(0, "end")
            self.listing.selection_set(index)
            self.listing.see(index)
        outgoing = sum(link.source == index for link in self.links)
        incoming = sum(self.link_changes.get((link.source, link.slot), link.target) == index
                       for link in self.links)
        self.status_var.set(f"Group {point.group + 1} {self.group_labels[point.group] or ''}, "
                            f"point #{index} {point.label or ''} · "
                            f"{outgoing} outgoing / {incoming} incoming resolved links · "
                            f"source offset 0x{point.offset:x}")
        self.refresh_links()
        self.draw()

    def list_select(self, _event=None) -> None:
        choice = self.listing.curselection()
        if choice and choice[0] != self.selected:
            self.select(choice[0])

    def refresh_links(self) -> None:
        self.link_rows = [link for link in self.links if link.source == self.selected]
        self.link_list.delete(0, "end")
        for link in self.link_rows:
            target = self.link_changes.get((link.source, link.slot), link.target)
            changed = "*" if (link.source, link.slot) in self.link_changes else " "
            self.link_list.insert("end", f"{changed} slot {link.slot} → #{target}")
        self.target_var.set("")

    def select_link(self, _event=None) -> None:
        selected = self.link_list.curselection()
        if selected and selected[0] < len(self.link_rows):
            link = self.link_rows[selected[0]]
            target = self.link_changes.get((link.source, link.slot), link.target)
            self.target_choice.current(target)

    def _selected_link(self) -> PathLink | None:
        selected = self.link_list.curselection()
        return self.link_rows[selected[0]] if selected and selected[0] < len(self.link_rows) else None

    def retarget_link(self) -> None:
        link = self._selected_link()
        target = self.target_choice.current()
        if link is None or target < 0:
            return
        before = self._state()
        key = (link.source, link.slot)
        if target == link.target:
            self.link_changes.pop(key, None)
        else:
            self.link_changes[key] = target
        self._record(before)
        self.refresh_links()
        self.link_list.selection_set(self.link_rows.index(link))
        self.select_link()
        self.draw()

    def revert_link(self) -> None:
        link = self._selected_link()
        if link is None:
            return
        before = self._state()
        self.link_changes.pop((link.source, link.slot), None)
        self._record(before)
        self.refresh_links()
        self.link_list.selection_set(self.link_rows.index(link))
        self.select_link()
        self.draw()

    def _state(self) -> tuple[dict, dict]:
        return dict(self.changes), dict(self.link_changes)

    def _record(self, before: tuple[dict, dict]) -> None:
        if before != self._state():
            self.undo_stack.append(before)
            self.redo_stack.clear()

    def apply(self) -> None:
        if self.selected is None:
            return
        try:
            position = tuple(float(var.get()) for var in (self.x_var, self.y_var, self.z_var))
            if not all(math.isfinite(value) and abs(value) <= 100000 for value in position):
                raise ValueError
        except ValueError:
            messagebox.showerror("Route point", "X/Y/Z must be finite within +/-100000.", parent=self)
            return
        before = self._state()
        point = self.entries[self.selected]
        if position == (point.x, point.y, point.z):
            self.changes.pop(self.selected, None)
        else:
            self.changes[self.selected] = position
        self._record(before)
        self.draw()

    def revert(self) -> None:
        if self.selected is None:
            return
        before = self._state()
        self.changes.pop(self.selected, None)
        self._record(before)
        self.select(self.selected)

    def undo(self) -> None:
        if not self.undo_stack:
            return
        self.redo_stack.append(self._state())
        self.changes, self.link_changes = self.undo_stack.pop()
        if self.selected is not None:
            self.select(self.selected)
        else:
            self.draw()

    def redo(self) -> None:
        if not self.redo_stack:
            return
        self.undo_stack.append(self._state())
        self.changes, self.link_changes = self.redo_stack.pop()
        if self.selected is not None:
            self.select(self.selected)
        else:
            self.draw()

    def mouse_down(self, event: tk.Event) -> None:
        nearest, distance = None, 12 ** 2
        for point in self.entries:
            px, py = self._point(self.position(point)[0], self.position(point)[2])
            current = (event.x - px) ** 2 + (event.y - py) ** 2
            if current < distance:
                nearest, distance = point.index, current
        if nearest is not None:
            self.select(nearest)
            self.drag_before = self._state()
            self.drag_start = self._world(event.x, event.y)

    def mouse_drag(self, event: tk.Event) -> None:
        if self.selected is None or self.drag_start is None or self.drag_before is None:
            return
        point = self.entries[self.selected]
        ox, oy, oz = self.drag_before[0].get(self.selected, (point.x, point.y, point.z))
        wx, wz = self._world(event.x, event.y)
        x = max(-100000, min(100000, ox + wx - self.drag_start[0]))
        z = max(-100000, min(100000, oz + wz - self.drag_start[1]))
        self.changes[self.selected] = (round(x, 2), oy, round(z, 2))
        self.x_var.set(f"{x:.2f}")
        self.z_var.set(f"{z:.2f}")
        self.draw()

    def mouse_up(self, _event: tk.Event) -> None:
        if self.drag_before is not None:
            self._record(self.drag_before)
        self.drag_before = None
        self.drag_start = None

    def pan_start(self, event: tk.Event) -> None:
        self.pan_last = (event.x, event.y)

    def pan_drag(self, event: tk.Event) -> None:
        if self.pan_last is None:
            return
        self.origin = (self.origin[0] + event.x - self.pan_last[0],
                       self.origin[1] + event.y - self.pan_last[1])
        self.pan_last = (event.x, event.y)
        self.draw()

    def zoom(self, event: tk.Event) -> None:
        self.zoom_steps(event, 1 if event.delta > 0 else -1)

    def zoom_steps(self, event: tk.Event, direction: int) -> None:
        wx, wz = self._world(event.x, event.y)
        self.scale = max(0.03, min(8, self.scale * (1.2 if direction > 0 else 1 / 1.2)))
        self.origin = (event.x - wx * self.scale, event.y + wz * self.scale)
        self.draw()

    def save_to_project(self) -> None:
        if self.on_save is None:
            return
        self.on_save(self.source, self.source_sha256, dict(self.changes), dict(self.link_changes))
        self.status_var.set(f"Saved {len(self.changes)} point moves and "
                            f"{len(self.link_changes)} link edits to Map Lab. Build mod to apply them.")

    def export(self) -> None:
        chosen = filedialog.asksaveasfilename(parent=self, defaultextension=".xPath",
                                              filetypes=[("EDF mission path", "*.xPath")])
        if not chosen:
            return
        destination = Path(chosen)
        if destination.resolve() == self.source.resolve():
            messagebox.showerror("Route export", "Choose a new file; the source stays intact.", parent=self)
            return
        try:
            destination.write_bytes(move_points(self.source, self.changes, self.source_sha256,
                                                self.link_changes))
        except (OSError, ValueError) as error:
            messagebox.showerror("Route export", str(error), parent=self)
            return
        self.status_var.set(f"Exported {destination}")
