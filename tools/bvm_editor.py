"""Map Lab browser for same-length retail EDF 2017 BVM string edits."""

from __future__ import annotations

import hashlib
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from bvm import export_strings, replace_strings, strings
from sgsl import decode


class BvmEditor(tk.Toplevel):
    def __init__(self, parent: tk.Misc, source: Path,
                 initial: dict[int, str] | None = None,
                 on_save: Callable[[Path, str, dict[int, str]], None] | None = None):
        compressed = source.read_bytes()
        self.decoded = decode(compressed)
        self.entries = strings(self.decoded)
        self.source = source
        self.source_sha256 = hashlib.sha256(compressed).hexdigest()
        self.replacements: dict[int, str] = dict(initial or {})
        replace_strings(self.decoded, self.replacements)
        self.on_save = on_save
        super().__init__(parent)
        self.title(f"Map Lab BVM strings — {source.parent.name}/{source.name}")
        self.geometry("820x650")
        self.configure(bg="#101923")
        self.filter_var = tk.StringVar()
        self.edit_var = tk.StringVar()
        self.detail_var = tk.StringVar()
        self.visible = []
        self._build()
        self.refresh()

    def _build(self) -> None:
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=f"Retail BVM strings: {len(self.entries)} entries",
                  font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Edit names and labels using exactly the original CP932 byte length. "
                  "The source file is preserved.", wraplength=790).pack(anchor="w", pady=(5, 10))
        ttk.Entry(frame, textvariable=self.filter_var).pack(fill="x", pady=(0, 8))
        listing = ttk.Frame(frame)
        listing.pack(fill="both", expand=True)
        self.names = tk.Listbox(listing, bg="#172632", fg="#e4f1f2",
                                selectbackground="#177f91", exportselection=False,
                                font=("Consolas", 10))
        scrollbar = ttk.Scrollbar(listing, orient="vertical", command=self.names.yview)
        self.names.configure(yscrollcommand=scrollbar.set)
        self.names.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        ttk.Label(frame, textvariable=self.detail_var, wraplength=790).pack(anchor="w", pady=(10, 5))
        ttk.Entry(frame, textvariable=self.edit_var).pack(fill="x", pady=(0, 10))
        actions = ttk.Frame(frame)
        actions.pack(fill="x")
        ttk.Button(actions, text="Change selected", command=self.change).pack(side="left")
        ttk.Button(actions, text="Revert selected", command=self.revert).pack(side="left", padx=(7, 0))
        if self.on_save is not None:
            ttk.Button(actions, text="Use in Map Lab mod", command=self.save_to_project).pack(
                side="left", padx=(7, 0))
        ttk.Button(actions, text="Export patched BVM", command=self.export).pack(side="right")
        self.names.bind("<<ListboxSelect>>", self.show)
        self.filter_var.trace_add("write", lambda *_: self.refresh())

    def selected(self):
        selection = self.names.curselection()
        return self.visible[selection[0]] if selection else None

    def refresh(self, keep: int | None = None) -> None:
        selected = keep if keep is not None else (self.selected().offset if self.selected() else None)
        query = self.filter_var.get().casefold()
        self.visible = [item for item in self.entries
                        if query in item.text.casefold() or query in self.replacements.get(item.offset, "").casefold()]
        self.names.delete(0, "end")
        for item in self.visible:
            self.names.insert("end", f"{'*' if item.offset in self.replacements else ' '} "
                              f"{item.offset:06x}  {item.text}")
        if self.visible:
            index = next((i for i, item in enumerate(self.visible) if item.offset == selected), 0)
            self.names.selection_set(index)
            self.names.see(index)
        self.show()

    def show(self, _event=None) -> None:
        item = self.selected()
        if item is None:
            self.detail_var.set("")
            self.edit_var.set("")
            return
        self.detail_var.set(f"Offset {item.offset:#x} · {len(item.raw)} encoded bytes · "
                            f"Original: {item.text}")
        self.edit_var.set(self.replacements.get(item.offset, item.text))

    def change(self) -> None:
        item = self.selected()
        if item is None:
            return
        text = self.edit_var.get()
        try:
            replace_strings(self.decoded, {item.offset: text})
        except (UnicodeError, ValueError) as error:
            messagebox.showerror("Invalid BVM string", str(error), parent=self)
            return
        if text == item.text:
            self.replacements.pop(item.offset, None)
        else:
            self.replacements[item.offset] = text
        self.refresh(item.offset)

    def revert(self) -> None:
        item = self.selected()
        if item is not None:
            self.replacements.pop(item.offset, None)
            self.refresh(item.offset)

    def save_to_project(self) -> None:
        self.on_save(self.source, self.source_sha256, dict(self.replacements))
        messagebox.showinfo("Map Lab project", "BVM changes added to this Map Lab project. "
                            "Use Build mod to package them.", parent=self)

    def export(self) -> None:
        if not self.replacements:
            messagebox.showinfo("No changes", "Change a string before exporting.", parent=self)
            return
        chosen = filedialog.asksaveasfilename(title="Export to mod/assets/Mission/M###/Mission.bvm",
                                              initialfile=self.source.name, defaultextension=".bvm",
                                              filetypes=[("EDF mission BVM", "*.bvm")], parent=self)
        if not chosen:
            return
        try:
            export_strings(self.source, Path(chosen), self.replacements, self.source_sha256)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot export BVM", str(error), parent=self)
            return
        messagebox.showinfo("BVM exported", f"Created {chosen}\nStage this file as a mod asset.", parent=self)
