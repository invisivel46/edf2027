import gc
from pathlib import Path
import re
import sys
import tkinter as tk
from tkinter import ttk

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_editor import MapEditor
from map_mod import compile_script
from map_script_check import check_script
from script_command_palette import command_catalog


def _widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _widgets(child)


def test_examples_match_registered_game_commands_and_inspector():
    source = (Path(__file__).resolve().parents[1] / "src" / "console" / "console.cpp").read_text()
    source += (Path(__file__).resolve().parents[1] / "src" / "console" /
               "console_game.cpp").read_text()
    registered = set(re.findall(r'\.name = "([a-z]+)"', source))
    catalog = command_catalog(340, 0, -150, "ant", 2, "M202")
    assert len({command.name for command in catalog}) == len(catalog)
    assert {command.name for command in catalog} <= registered
    assert all(command.example.startswith(command.name) for command in catalog)
    assert all(not check_script(command.example) for command in catalog)
    assert next(command.example for command in catalog if command.name == "spawn") == (
        "spawn ant 2 340 0 -150")
    spaced = command_catalog(340, 0, -150, "ant", 2, "M202", 12)
    assert next(command.example for command in spaced if command.name == "spawn") == (
        "spawn ant 2 340 0 -150 12")


def test_palette_search_inserts_at_script_cursor():
    try:
        editor = MapEditor()
    except tk.TclError:
        pytest.skip("Tk display unavailable")
    editor.withdraw()
    try:
        editor.x_var.set("340")
        editor.z_var.set("-150")
        editor.count_var.set("2")
        editor.script_text.insert("1.0", "echo before\necho after\n")
        editor.script_text.mark_set("insert", "2.0")
        dialog = editor.open_script_commands()
        dialog.query.set("create an enemy wave")
        rows = dialog.tree.get_children()
        assert len(rows) == 1
        assert dialog.tree.item(rows[0], "values")[1] == "spawn"
        button = next(widget for widget in _widgets(dialog)
                      if isinstance(widget, ttk.Button) and widget.cget("text") == "Insert example")
        button.invoke()
        assert not dialog.winfo_exists()
        assert editor.script_text.get("1.0", "end-1c") == (
            "echo before\nspawn ant 2 340 0 -150\necho after\n")
        editor._sync_project()
        assert "spawn ant 2 340 0 -150" in compile_script(editor.project)
    finally:
        editor.destroy()
        del editor
        gc.collect()
