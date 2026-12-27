import gc
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_editor import MapEditor


def _widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _widgets(child)


def test_script_issue_dialog_goes_to_source_line():
    try:
        editor = MapEditor()
    except tk.TclError:
        pytest.skip("Tk display unavailable")
    editor.withdraw()
    try:
        editor.script_text.insert("1.0", "// setup\nspawn ant 2 10 0\n")
        editor.check_script()
        dialog = next(child for child in editor.winfo_children()
                      if isinstance(child, tk.Toplevel) and child.title().startswith("Script check:"))
        listing = next(child for child in _widgets(dialog) if isinstance(child, ttk.Treeview))
        assert listing.item(listing.get_children()[0], "values")[0] == "2"
        listing.selection_set(listing.get_children()[0])
        button = next(child for child in _widgets(dialog)
                      if isinstance(child, ttk.Button) and child.cget("text") == "Go to selected line")
        button.invoke()
        assert editor.script_text.index("insert") == "2.0"
        assert not dialog.winfo_exists()
    finally:
        editor.destroy()
        del editor
        gc.collect()
