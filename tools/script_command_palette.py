"""Searchable console command examples for Map Lab's mission script editor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
import tkinter as tk
from tkinter import ttk


@dataclass(frozen=True)
class ScriptCommand:
    category: str
    name: str
    usage: str
    description: str
    example: str


def command_catalog(x: float, y: float, z: float, enemy: str, count: int,
                    mission: str, spacing: float = 5) -> tuple[ScriptCommand, ...]:
    """Examples correspond to commands registered in console.cpp/console_game.cpp."""
    spread = f" {spacing:g}" if spacing != 5 else ""
    return (
        ScriptCommand("Mission", "requiremission", "requiremission M###",
                      "Run this script only in the selected retail mission.", f"requiremission {mission}"),
        ScriptCommand("Mission", "waitmission", "waitmission [timeout] [settle]",
                      "Wait for a live mission and player. Default settle is 2 seconds.", "waitmission"),
        ScriptCommand("Timing", "wait", "wait <ticks | Ns | Nms>",
                      "Pause this script for simulation ticks or a time value.", "wait 5s"),
        ScriptCommand("Timing", "waitnear", "waitnear <x> <z> <radius> [timeout]",
                      "Continue when any live player enters this X/Z circle.", f"waitnear {x:g} {z:g} 30"),
        ScriptCommand("Timing", "whennear", "whennear <x> <z> <radius> <command...>",
                      "Arm a one-shot area event without pausing later script lines.",
                      f"whennear {x:g} {z:g} 30 spawn {enemy} {count} {x:g} {y:g} {z:g}{spread}"),
        ScriptCommand("Timing", "waitclear", "waitclear [max_remaining] [timeout]",
                      "Continue when live invaders fall to this count. Zero waits for all invaders to clear.",
                      "waitclear 0"),
        ScriptCommand("Wave", "spawn", "spawn <type|list> [count] [distance | x y z [spacing]]",
                      "Create an enemy wave at the inspector coordinates.",
                      f"spawn {enemy} {count} {x:g} {y:g} {z:g}{spread}"),
        ScriptCommand("Wave", "killall", "killall [type|class|all|spawned] [remove]",
                      "Defeat enemies created by console scripts.", "killall spawned"),
        ScriptCommand("Object", "place", "place <asset> <x> <y> <z> [yaw]",
                      "Place a disc object at the inspector coordinates.", f"place tank {x:g} {y:g} {z:g} 0"),
        ScriptCommand("Player", "teleport", "teleport <x> <y> <z>",
                      "Move player 1 to the inspector coordinates.", f"teleport {x:g} {y:g} {z:g}"),
        ScriptCommand("Player", "god", "god [on|off]",
                      "Keep the player invulnerable during a test.", "god on"),
        ScriptCommand("Player", "ammo", "ammo [on|off|refill]",
                      "Enable infinite ammunition during a test.", "ammo on"),
        ScriptCommand("Debug", "pos", "pos",
                      "Print the player's position, heading, and health.", "pos"),
        ScriptCommand("Debug", "players", "players",
                      "List live player objects and positions.", "players"),
        ScriptCommand("Debug", "groundprobe", "groundprobe <x> <z> [base_y]",
                      "Ask the running game for the first collision height below these coordinates.",
                      f"groundprobe {x:g} {z:g} {y:g}"),
        ScriptCommand("Debug", "groundscan", "groundscan <x> <z> [radius] [base_y]",
                      "Measure a 7×7 collision-height grid; import the game log to show it on the map.",
                      f"groundscan {x:g} {z:g} 30 {y:g}"),
        ScriptCommand("Debug", "mission", "mission",
                      "Print the currently loaded retail mission ID.", "mission"),
        ScriptCommand("Debug", "stats", "stats [all]",
                      "Print frame, simulation, and object counts.", "stats all"),
        ScriptCommand("Debug", "mark", "mark <label...>",
                      "Write a labeled tick marker to the game log.", "mark wave-start"),
        ScriptCommand("Debug", "echo", "echo <text...>",
                      "Print a message to the console and log.", "echo City wave started"),
        ScriptCommand("Debug", "effects", "effects <count> [radius] [scale] [per_tick]",
                      "Create visual explosion effects without damage.", "effects 5 30"),
        ScriptCommand("Debug", "destroy", "destroy <radius R | all | nearest [n] | R> [max]",
                      "Collapse nearby buildings in the current mission.", "destroy nearest 1"),
        ScriptCommand("Debug", "timescale", "timescale [scale]",
                      "Adjust simulation speed between 0.1 and 4.", "timescale 0.5"),
    )


class ScriptCommandPalette(tk.Toplevel):
    def __init__(self, parent: tk.Misc, commands: tuple[ScriptCommand, ...],
                 insert: Callable[[str], None]) -> None:
        super().__init__(parent)
        self.title("Script commands")
        self.geometry("740x490")
        self.minsize(560, 350)
        self.commands = commands
        self.insert_command = insert
        self.query = tk.StringVar()
        self.detail = tk.StringVar()
        self.example = tk.StringVar()
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Search game console commands").pack(anchor="w")
        search = ttk.Entry(frame, textvariable=self.query)
        search.pack(fill="x", pady=(4, 8))
        self.tree = ttk.Treeview(frame, columns=("category", "name", "usage"), show="headings")
        for key, title, width in (("category", "Group", 90), ("name", "Command", 105),
                                  ("usage", "Syntax", 480)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, stretch=key == "usage")
        self.tree.pack(fill="both", expand=True)
        ttk.Label(frame, textvariable=self.detail, wraplength=690).pack(anchor="w", pady=(10, 2))
        ttk.Label(frame, textvariable=self.example, font=("Consolas", 10)).pack(anchor="w")
        ttk.Button(frame, text="Insert example", command=self.insert_selected).pack(anchor="e", pady=(10, 0))
        self.query.trace_add("write", lambda *_: self.refresh())
        self.tree.bind("<<TreeviewSelect>>", self._selected)
        self.tree.bind("<Double-1>", lambda _: self.insert_selected())
        self.refresh()
        search.focus_set()

    def refresh(self) -> None:
        term = self.query.get().strip().casefold()
        self.tree.delete(*self.tree.get_children())
        for index, command in enumerate(self.commands):
            if term and term not in (command.category + " " + command.name + " " +
                                    command.usage + " " + command.description).casefold():
                continue
            self.tree.insert("", "end", iid=str(index), values=(command.category,
                             command.name, command.usage))
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children[0])
        else:
            self.detail.set("No matching commands")
            self.example.set("")

    def _selected(self, _event: tk.Event | None = None) -> None:
        selected = self.tree.selection()
        if selected:
            command = self.commands[int(selected[0])]
            self.detail.set(command.description)
            self.example.set(command.example)

    def insert_selected(self) -> None:
        selected = self.tree.selection()
        if not selected:
            return
        self.insert_command(self.commands[int(selected[0])].example)
        self.destroy()
