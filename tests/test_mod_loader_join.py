import gc
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from mod_loader_ui import ModLoader


def _widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _widgets(child)


def test_join_dialog_launches_guest_with_parsed_argv(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display unavailable")
    root.withdraw()
    try:
        loader = ModLoader(root, preferences_file=tmp_path / "prefs.json")
        dialog = loader.join_lan()
        entry = next(widget for widget in _widgets(dialog) if isinstance(widget, ttk.Entry))
        entry.insert(0, "python tools/lan_client.py 192.168.1.20 --token 0123456789abcdef "
                        "--pad-port 42001 --video-port 42002 --audio-port 42003")
        join = next(widget for widget in _widgets(dialog)
                    if isinstance(widget, ttk.Button) and widget.cget("text") == "Join")
        with patch("mod_loader_ui.subprocess.Popen") as popen:
            join.invoke()
        args = popen.call_args.args[0]
        assert args[:3] == [sys.executable,
                            str(Path(__file__).resolve().parents[1] / "tools" / "lan_client.py"),
                            "192.168.1.20"]
        assert args[3:] == ["--token", "0123456789abcdef", "--pad-port", "42001",
                            "--video-port", "42002", "--audio-port", "42003", "--slot", "0"]
        assert popen.call_args.kwargs == {}
        assert not dialog.winfo_exists()
    finally:
        loader.destroy()
        del loader
        gc.collect()
        root.destroy()
        gc.collect()
