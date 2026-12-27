import gc
from pathlib import Path
import struct
import sys
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dxm import TextureInfo
from map_editor import MapEditor


def _widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from _widgets(child)


def _sample_dds(alpha_only=False):
    header = bytearray(128)
    header[:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<II", header, 12, 32, 32)
    struct.pack_into("<I", header, 76, 32)
    if alpha_only:
        struct.pack_into("<IIIII", header, 88, 8, 0, 0, 0, 255)
        return bytes(header) + bytes(32 * 32)
    header[84:88] = b"DXT1"
    return bytes(header) + struct.pack("<HHI", 0xF800, 0x07E0, 0) * 64


def _until(editor, condition):
    for _ in range(200):
        editor.update()
        if condition():
            return
        time.sleep(.01)
    pytest.fail("Map Lab paint UI did not complete")


def test_painted_textures_become_mod_overrides(tmp_path):
    try:
        editor = MapEditor()
    except tk.TclError as error:
        if any(part in str(error).lower() for part in
               ("display", "tcl_findlibrary", "usable tk.tcl")):
            pytest.skip(f"Tk unavailable: {error}")
        raise
    editor.withdraw()
    try:
        source = tmp_path / "Map01.xMap"
        source.with_suffix(".xRes").write_bytes(b"archive")
        editor.map_source = source
        editor.resource_digest = "a" * 64
        editor.project["map_sha256"] = "b" * 64
        for alpha_only in (False, True):
            name = "water.dds" if alpha_only else "wall.dds"
            member = _sample_dds(alpha_only)
            editor.map_textures = {name: TextureInfo(name, len(member), member[:128])}
            with patch("map_editor.decode", return_value=b"archive"), \
                 patch("map_editor.texture_member", return_value=member):
                editor.open_textures()
                browser = next(child for child in editor.winfo_children()
                               if isinstance(child, tk.Toplevel) and child.title() == "Map Lab textures")
                paint = next(child for child in _widgets(browser)
                             if isinstance(child, ttk.Button) and child.cget("text") == "Paint")
                paint.invoke()
                painter = next(child for child in browser.winfo_children()
                               if isinstance(child, tk.Toplevel) and child.title() == f"Paint {name}")
                canvas = next(child for child in _widgets(painter) if isinstance(child, tk.Canvas))
                _until(editor, lambda: bool(canvas.find_all()))
                canvas.event_generate("<Button-1>", x=16, y=16)
                editor.update()
                output = tmp_path / f"{name}-paint.dds"
                save = next(child for child in _widgets(painter)
                            if isinstance(child, ttk.Button) and child.cget("text") == "Save DDS and use in mod")
                with patch("map_editor.filedialog.asksaveasfilename", return_value=str(output)):
                    save.invoke()
                _until(editor, lambda: editor.project.get("texture_overrides", {}).get(name) == str(output))
                painted = output.read_bytes()
                assert len(painted) == len(member)
                assert painted[:128] == member[:128]
                assert painted != member
                assert editor.project["res_sha256"] == "a" * 64
                browser.destroy()
    finally:
        editor.destroy()
        del editor
        gc.collect()
