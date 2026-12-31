"""Map Lab browser for retail EDF 2017 BVM strings and instructions."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
import struct
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from bvm import (assemble_code, code_text, export_strings, functions, instructions,
                 replace_operands, replace_strings, strings)
from bvm_reflow import BRANCHES, rewrite_code
from sgsl import decode


class BvmEditor(tk.Toplevel):
    def __init__(self, parent: tk.Misc, source: Path,
                 initial: dict[int, str] | None = None,
                 on_save: Callable[[Path, str, dict[int, str], dict[int, bytes], dict[int, bytes], set[int], dict[int, str]], None] | None = None,
                 initial_operands: dict[int, bytes] | None = None,
                 initial_insertions: dict[int, bytes] | None = None,
                 initial_removals: set[int] | None = None,
                 initial_sources: dict[int, str] | None = None):
        compressed = source.read_bytes()
        self.decoded = decode(compressed)
        self.entries = strings(self.decoded)
        self.source = source
        self.source_sha256 = hashlib.sha256(compressed).hexdigest()
        self.replacements: dict[int, str] = dict(initial or {})
        replace_strings(self.decoded, self.replacements)
        self.operand_replacements: dict[int, bytes] = dict(initial_operands or {})
        replace_operands(self.decoded, self.operand_replacements)
        self.insertions: dict[int, bytes] = dict(initial_insertions or {})
        self.insertion_sources: dict[int, str] = dict(initial_sources or {})
        for offset, source_text in self.insertion_sources.items():
            if offset not in self.insertions or assemble_code(source_text) != self.insertions[offset]:
                raise ValueError(f"BVM insertion source at {offset:#x} does not match its bytecode")
        self.removals: set[int] = set(initial_removals or ())
        rewrite_code(replace_operands(self.decoded, self.operand_replacements),
                     self.insertions, self.removals)
        self.on_save = on_save
        super().__init__(parent)
        self.title(f"Map Lab mission BVM — {source.parent.name}/{source.name}")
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
        ttk.Button(actions, text="Inspect / edit code", command=self.open_code).pack(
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
        try:
            rewrite_code(replace_operands(self.decoded, self.operand_replacements),
                         self.insertions, self.removals)
        except ValueError as error:
            messagebox.showerror("Invalid BVM code", str(error), parent=self)
            return
        self.on_save(self.source, self.source_sha256, dict(self.replacements),
                     dict(self.operand_replacements), dict(self.insertions), set(self.removals),
                     dict(self.insertion_sources))
        messagebox.showinfo("Map Lab project", "BVM changes added to this Map Lab project. "
                            "Use Build mod to package them.", parent=self)

    def open_code(self) -> None:
        code = instructions(self.decoded, "constructor") + instructions(self.decoded)
        labels = {item.address: item.name for item in functions(self.decoded)}
        main_addresses = {item.address for item in code if item.section == "main"}
        window = tk.Toplevel(self)
        window.title("Mission BVM instructions")
        window.geometry("900x650")
        frame = ttk.Frame(window, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=f"{len(code)} instructions · code editing",
                  font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Change operands, insert assembly, or remove original main-code instructions.").pack(
            anchor="w", pady=(4, 8))
        filter_var = tk.StringVar()
        ttk.Entry(frame, textvariable=filter_var).pack(fill="x", pady=(0, 8))
        listing = ttk.Frame(frame)
        listing.pack(fill="both", expand=True)
        names = tk.Listbox(listing, bg="#172632", fg="#e4f1f2",
                           selectbackground="#177f91", exportselection=False,
                           font=("Consolas", 10))
        scrollbar = ttk.Scrollbar(listing, orient="vertical", command=names.yview)
        names.configure(yscrollcommand=scrollbar.set)
        names.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        detail_var = tk.StringVar()
        ttk.Label(frame, textvariable=detail_var, wraplength=870).pack(anchor="w", pady=(8, 5))
        operand_var = tk.StringVar()
        ttk.Entry(frame, textvariable=operand_var).pack(fill="x", pady=(0, 8))
        float_row = ttk.Frame(frame)
        float_row.pack(fill="x", pady=(0, 8))
        ttk.Label(float_row, text="Float32 push value").pack(side="left")
        float_var = tk.StringVar()
        float_entry = ttk.Entry(float_row, textvariable=float_var, width=18)
        float_entry.pack(side="left", padx=(8, 7))
        insert_row = ttk.Frame(frame)
        insert_row.pack(fill="x", pady=(0, 8))
        ttk.Label(insert_row, text="Insert assembly").pack(side="left")
        insert_var = tk.StringVar()
        ttk.Entry(insert_row, textvariable=insert_var).pack(side="left", fill="x", expand=True, padx=(8, 0))
        ttk.Label(frame, text="Use semicolons between instructions. Labels: loop: push_one; jmp @loop. "
                  "Constants: push 42i, push 3.5f. Raw hex remains available: push 0000803f.",
                  wraplength=870).pack(anchor="w", pady=(0, 7))
        actions = ttk.Frame(frame)
        actions.pack(fill="x")
        visible = []

        def selected():
            selection = names.curselection()
            return visible[selection[0]] if selection else None

        def branch_target(item):
            if item.section != "main" or item.mnemonic not in BRANCHES:
                return None
            operand = self.operand_replacements.get(item.offset, item.operand)
            return item.address + int.from_bytes(operand, "little", signed=True)

        def show(_event=None):
            item = selected()
            if item is None:
                detail_var.set("")
                operand_var.set("")
                float_var.set("")
                insert_var.set("")
                float_entry.configure(state="disabled")
                float_button.configure(state="disabled")
                insert_button.configure(state="disabled")
                remove_button.configure(state="disabled")
                restore_button.configure(state="disabled")
                change_button.configure(state="disabled")
                target_button.configure(state="disabled")
                return
            label = labels.get(item.address) if item.section == "main" else None
            detail_var.set(f"{item.section} {item.address:#x} · decoded offset {item.offset:#x} · "
                           f"opcode {item.opcode:#04x} {item.mnemonic} · {len(item.operand)} operand bytes" +
                           (f" · function {label}" if label else "") +
                           (" · queued for removal" if item.offset in self.removals else "") +
                           (f" · target {branch_target(item):#x} "
                            f"{labels.get(branch_target(item), '')}" if branch_target(item) is not None else ""))
            operand_var.set(self.operand_replacements.get(item.offset, item.operand).hex())
            insert_var.set(self.insertion_sources.get(item.offset,
                           code_text(self.insertions[item.offset]) if item.offset in self.insertions else ""))
            is_float = item.mnemonic == "push" and len(item.operand) == 4
            float_entry.configure(state="normal" if is_float and item.offset not in self.removals else "disabled")
            float_button.configure(state="normal" if is_float and item.offset not in self.removals else "disabled")
            insert_button.configure(state="normal" if item.section == "main" else "disabled")
            change_button.configure(state="normal" if item.offset not in self.removals else "disabled")
            remove_button.configure(state="normal" if item.section == "main" and
                                    item.offset not in self.removals else "disabled")
            restore_button.configure(state="normal" if item.offset in self.removals else "disabled")
            target_button.configure(state="normal" if branch_target(item) in main_addresses else "disabled")
            float_var.set(f"{struct.unpack('<f', self.operand_replacements.get(item.offset, item.operand))[0]:g}"
                          if is_float else "")

        def refresh(keep: int | None = None):
            current = keep if keep is not None else (selected().offset if selected() else None)
            query = filter_var.get().casefold()
            visible[:] = [item for item in code
                          if query in item.mnemonic.casefold() or query in f"{item.address:x}" or
                          query in labels.get(item.address, "").casefold()]
            names.delete(0, "end")
            for item in visible:
                label = labels.get(item.address, "") if item.section == "main" else ""
                operand = self.operand_replacements.get(item.offset, item.operand)
                target = branch_target(item)
                target_text = (f" -> {labels.get(target, f'{target:05x}')}" if target is not None else "")
                marker = ("R" if item.offset in self.insertions and item.offset in self.removals else
                          "-" if item.offset in self.removals else
                          "+" if item.offset in self.insertions else
                          "*" if item.offset in self.operand_replacements else " ")
                names.insert("end", f"{marker} "
                             f"{item.section[:1]}:{item.address:05x}  {item.mnemonic:11} "
                             f"{operand.hex():8}  {label}{target_text}")
            if visible:
                index = next((i for i, item in enumerate(visible) if item.offset == current), 0)
                names.selection_set(index)
                names.see(index)
            show()

        def change():
            item = selected()
            if item is None:
                return
            try:
                operand = bytes.fromhex(operand_var.get().strip())
                replace_operands(self.decoded, {item.offset: operand})
            except (ValueError, TypeError) as error:
                messagebox.showerror("Invalid operand", str(error), parent=window)
                return
            if operand == item.operand:
                self.operand_replacements.pop(item.offset, None)
            else:
                self.operand_replacements[item.offset] = operand
            refresh(item.offset)

        def revert():
            item = selected()
            if item is not None:
                self.operand_replacements.pop(item.offset, None)
                refresh(item.offset)

        def set_float():
            item = selected()
            if item is None or item.mnemonic != "push" or len(item.operand) != 4:
                return
            try:
                value = float(float_var.get())
                if not math.isfinite(value):
                    raise ValueError("Float value must be finite")
                operand = struct.pack("<f", value)
                replace_operands(self.decoded, {item.offset: operand})
            except (OverflowError, ValueError) as error:
                messagebox.showerror("Invalid float", str(error), parent=window)
                return
            if operand == item.operand:
                self.operand_replacements.pop(item.offset, None)
            else:
                self.operand_replacements[item.offset] = operand
            refresh(item.offset)

        def insert():
            item = selected()
            if item is None or item.section != "main":
                return
            try:
                candidate = dict(self.insertions)
                candidate[item.offset] = assemble_code(insert_var.get())
                patched = replace_operands(self.decoded, self.operand_replacements)
                rewrite_code(patched, candidate, self.removals)
            except (ValueError, TypeError) as error:
                messagebox.showerror("Invalid BVM insertion", str(error), parent=window)
                return
            self.insertions = candidate
            self.insertion_sources[item.offset] = insert_var.get()
            refresh(item.offset)

        def remove_insertion():
            item = selected()
            if item is not None:
                candidate = dict(self.insertions)
                candidate.pop(item.offset, None)
                try:
                    rewrite_code(replace_operands(self.decoded, self.operand_replacements),
                                 candidate, self.removals)
                except ValueError as error:
                    messagebox.showerror("Cannot remove insertion", str(error), parent=window)
                    return
                self.insertions = candidate
                self.insertion_sources.pop(item.offset, None)
                refresh(item.offset)

        def remove_original():
            item = selected()
            if item is None or item.section != "main":
                return
            candidate = self.removals | {item.offset}
            try:
                rewrite_code(replace_operands(self.decoded, self.operand_replacements),
                             self.insertions, candidate)
            except ValueError as error:
                messagebox.showerror("Cannot remove instruction", str(error), parent=window)
                return
            self.removals = candidate
            self.operand_replacements.pop(item.offset, None)
            refresh(item.offset)

        def restore_original():
            item = selected()
            if item is not None:
                candidate = self.removals - {item.offset}
                try:
                    rewrite_code(replace_operands(self.decoded, self.operand_replacements),
                                 self.insertions, candidate)
                except ValueError as error:
                    messagebox.showerror("Cannot restore instruction", str(error), parent=window)
                    return
                self.removals = candidate
                refresh(item.offset)

        def go_to_target():
            item = selected()
            target = branch_target(item) if item else None
            if target is None:
                return
            filter_var.set("")
            index = next((index for index, entry in enumerate(visible)
                          if entry.section == "main" and entry.address == target), None)
            if index is not None:
                names.selection_clear(0, "end")
                names.selection_set(index)
                names.see(index)
                show()

        float_button = ttk.Button(float_row, text="Set float", command=set_float)
        float_button.pack(side="left")
        change_button = ttk.Button(actions, text="Change operand", command=change)
        change_button.pack(side="left")
        ttk.Button(actions, text="Revert operand", command=revert).pack(side="left", padx=(7, 0))
        insert_button = ttk.Button(actions, text="Insert before", command=insert)
        insert_button.pack(side="left", padx=(7, 0))
        ttk.Button(actions, text="Remove insertion", command=remove_insertion).pack(
            side="left", padx=(7, 0))
        remove_button = ttk.Button(actions, text="Remove original", command=remove_original)
        remove_button.pack(side="left", padx=(7, 0))
        restore_button = ttk.Button(actions, text="Restore original", command=restore_original)
        restore_button.pack(side="left", padx=(7, 0))
        target_button = ttk.Button(float_row, text="Go to target", command=go_to_target)
        target_button.pack(side="right")
        names.bind("<<ListboxSelect>>", show)
        filter_var.trace_add("write", lambda *_: refresh())
        refresh()

    def export(self) -> None:
        if not self.replacements and not self.operand_replacements and not self.insertions and not self.removals:
            messagebox.showinfo("No changes", "Edit strings or code before exporting.", parent=self)
            return
        chosen = filedialog.asksaveasfilename(title="Export to mod/assets/Mission/M###/Mission.bvm",
                                              initialfile=self.source.name, defaultextension=".bvm",
                                              filetypes=[("EDF mission BVM", "*.bvm")], parent=self)
        if not chosen:
            return
        try:
            export_strings(self.source, Path(chosen), self.replacements, self.source_sha256,
                           self.operand_replacements, self.insertions, self.removals)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot export BVM", str(error), parent=self)
            return
        messagebox.showinfo("BVM exported", f"Created {chosen}\nStage this file as a mod asset.", parent=self)
