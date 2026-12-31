"""Drag scenario wave markers to edit their mission-script delays."""

from __future__ import annotations

from collections.abc import Callable
import math
import tkinter as tk
from tkinter import ttk


MAX_DELAY = 3600.0
LEFT_MARGIN = 145
HEADER_HEIGHT = 48
ROW_HEIGHT = 36


def time_x(seconds: float, pixels_per_second: float) -> float:
    return LEFT_MARGIN + seconds * pixels_per_second


def x_time(x: float, pixels_per_second: float, snap: bool = True) -> float:
    seconds = min(MAX_DELAY, max(0.0, (x - LEFT_MARGIN) / pixels_per_second))
    return float(math.floor(seconds + .5)) if snap else round(seconds, 1)


class WaveTimeline(tk.Toplevel):
    def __init__(self, parent: tk.Misc, get_waves: Callable[[], list[dict]],
                 on_select: Callable[[int], None], on_retime: Callable[[int, float], None]) -> None:
        super().__init__(parent)
        self.title("Map Lab wave timeline")
        self.geometry("1000x620")
        self.get_waves, self.on_select, self.on_retime = get_waves, on_select, on_retime
        self.scale_var = tk.DoubleVar(value=10)
        self.horizon_var = tk.StringVar(value="300 s")
        self.snap_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Drag a wave marker to change its delay.")
        self.selected: int | None = None
        self.dragging: int | None = None
        self.drag_x = 0.0
        self.drag_time = 0.0
        frame = ttk.Frame(self, padding=10)
        frame.pack(fill="both", expand=True)
        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", pady=(0, 8))
        ttk.Label(toolbar, text="Time zoom").pack(side="left")
        ttk.Scale(toolbar, from_=2, to=30, variable=self.scale_var, orient="horizontal",
                  length=180, command=lambda _: self.draw()).pack(side="left", padx=(8, 15))
        ttk.Checkbutton(toolbar, text="Snap 1 s", variable=self.snap_var).pack(side="left")
        ttk.Label(toolbar, text="Range").pack(side="left", padx=(15, 5))
        horizon = ttk.Combobox(toolbar, textvariable=self.horizon_var,
                               values=("60 s", "300 s", "900 s", "3600 s"),
                               state="readonly", width=7)
        horizon.pack(side="left")
        horizon.bind("<<ComboboxSelected>>", lambda _: self.draw())
        ttk.Button(toolbar, text="Refresh", command=self.draw).pack(side="left", padx=(15, 0))
        ttk.Label(toolbar, text="Time begins after the mission script's waitmission step.").pack(
            side="left", padx=(15, 0))
        holder = ttk.Frame(frame)
        holder.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(holder, bg="#101d29", highlightthickness=0)
        horizontal = ttk.Scrollbar(holder, orient="horizontal", command=self.canvas.xview)
        vertical = ttk.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        self.canvas.bind("<Button-1>", self._down)
        self.canvas.bind("<B1-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-1>", self._up)
        ttk.Label(frame, textvariable=self.status_var).pack(anchor="w", pady=(7, 0))
        self.after(0, self.draw)

    def draw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        waves = self.get_waves()
        scale = self.scale_var.get()
        end = max(int(self.horizon_var.get().split()[0]),
                  min(MAX_DELAY, max((wave.get("delay", 0) for wave in waves), default=0) + 30))
        full_width = time_x(end, scale) + 100
        full_height = HEADER_HEIGHT + max(1, len(waves)) * ROW_HEIGHT + 20
        canvas.configure(scrollregion=(0, 0, full_width, full_height))
        for second in range(0, int(end) + 1, 10):
            x = time_x(second, scale)
            canvas.create_line(x, 18, x, full_height, fill="#29414d")
            canvas.create_text(x + 3, 16, anchor="w", text=f"{second}s", fill="#a8bec7")
        if not waves:
            canvas.create_text(20, HEADER_HEIGHT + 20, anchor="w", text="Add a spawn wave in Map Lab first.",
                               fill="#b9ced7")
            return
        colors = {"ant": "#fca43a", "spider": "#db6ac5", "ufo": "#58d6ec",
                  "hector": "#e96b6b", "civilian": "#a6d96a"}
        for index, wave in enumerate(waves):
            y = HEADER_HEIGHT + index * ROW_HEIGHT + ROW_HEIGHT / 2
            x = time_x(float(wave.get("delay", 0)), scale)
            color = next((value for name, value in colors.items()
                          if wave["type"].startswith(name)), "#f4d87a")
            tag = f"wave_{index}"
            area = "trigger_radius" in wave
            canvas.create_line(0, y + ROW_HEIGHT / 2, full_width, y + ROW_HEIGHT / 2, fill="#223744")
            canvas.create_text(12, y, anchor="w", text=f"#{index + 1}  {wave['type']} ×{wave['count']}",
                               fill="#dce8ee", tags=(f"select_{index}",))
            canvas.create_oval(x - 9, y - 9, x + 9, y + 9, fill=color,
                               outline="#ffffff" if index == self.selected else "#101d29",
                               width=2, tags=(f"select_{index}",) if area else (tag,))
            condition = (f" · area radius {wave['trigger_radius']:g}"
                         if area else f" · wait until ≤{wave.get('clear_max_remaining', 0)} invaders"
                         if wave.get("wait_clear", False) else "")
            timing = "Area" if area else f"{wave.get('delay', 0):g}s"
            canvas.create_text(x + 15, y, anchor="w",
                               text=f"{timing} · {wave['type']} ×{wave['count']}{condition}",
                               fill="#dce8ee", tags=(f"select_{index}",) if area else (tag,))

    def _down(self, event: tk.Event) -> None:
        for tag in self.canvas.gettags("current"):
            if tag.startswith("select_"):
                index = int(tag[7:])
                if index < len(self.get_waves()):
                    self.selected = index
                    self.on_select(index)
                    self.draw()
                return
            if tag.startswith("wave_"):
                index = int(tag[5:])
                if index >= len(self.get_waves()):
                    return
                self.selected = self.dragging = index
                self.drag_time = float(self.get_waves()[index].get("delay", 0))
                self.drag_x = time_x(self.drag_time, self.scale_var.get())
                self.on_select(index)
                self.draw()
                return

    def _move(self, event: tk.Event) -> None:
        if self.dragging is None:
            return
        seconds = x_time(self.canvas.canvasx(event.x), self.scale_var.get(), self.snap_var.get())
        new_x = time_x(seconds, self.scale_var.get())
        self.canvas.move(f"wave_{self.dragging}", new_x - self.drag_x, 0)
        self.drag_x = new_x
        self.status_var.set(f"Wave #{self.dragging + 1}: {seconds:g} s (was {self.drag_time:g} s)")

    def _up(self, event: tk.Event) -> None:
        if self.dragging is None:
            return
        index = self.dragging
        self.dragging = None
        seconds = x_time(self.canvas.canvasx(event.x), self.scale_var.get(), self.snap_var.get())
        if seconds != self.drag_time:
            self.on_retime(index, seconds)
            self.status_var.set(f"Wave #{index + 1} moved to {seconds:g} s.")
        self.draw()
