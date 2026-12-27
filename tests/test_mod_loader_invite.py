import gc
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from lan_session import parse_join_command
from mod_loader_ui import ModLoader


def _widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _widgets(child)


def test_host_can_change_invite_address_and_copy_updated_command(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError as error:
        if any(part in str(error).lower() for part in
               ("display", "tcl_findlibrary", "usable tk.tcl")):
            pytest.skip(f"Tk unavailable: {error}")
        raise
    root.withdraw()
    loader = None
    try:
        loader = ModLoader(root, preferences_file=tmp_path / "prefs.json")
        session = SimpleNamespace(token="0123456789abcdef", pad_port=42001,
                                  video_port=42002, audio_port=42003)
        with patch("mod_loader_ui.lan_addresses", return_value=("192.168.1.20", "10.0.0.4")):
            window = loader.show_lan_invite(session)
        assert parse_join_command(window.clipboard_get()).host == "192.168.1.20"
        address = next(widget for widget in _widgets(window) if isinstance(widget, ttk.Combobox))
        address.set("10.0.0.4")
        copy = next(widget for widget in _widgets(window)
                    if isinstance(widget, ttk.Button) and widget.cget("text") == "Copy invite")
        copy.invoke()
        details = parse_join_command(window.clipboard_get())
        assert details.host == "10.0.0.4"
        assert (details.pad_port, details.video_port, details.audio_port) == (42001, 42002, 42003)
        window.destroy()
        session.process = SimpleNamespace(poll=lambda: None)
        loader.lan_session = session
        with patch("mod_loader_ui.lan_addresses", return_value=("192.168.1.20",)):
            loader.run(True, lan=True)
        reopened = next(widget for widget in loader.winfo_children()
                        if isinstance(widget, tk.Toplevel) and widget.title() == "EDF2027 LAN host invite")
        assert parse_join_command(reopened.clipboard_get()).host == "192.168.1.20"
        reopened.destroy()
    finally:
        if loader is not None:
            loader.destroy()
            del loader
        gc.collect()
        root.destroy()
        gc.collect()
