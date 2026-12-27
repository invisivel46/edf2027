from pathlib import Path
import sys
import tkinter as tk

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_editor import MapEditor
from tests.test_xpath import labeled_sample_xpath


def test_map_lab_route_editor_saves_and_undoes_point_moves(tmp_path):
    source = tmp_path / "Mission" / "M202" / "Mission.xPath"
    source.parent.mkdir(parents=True)
    source.write_bytes(labeled_sample_xpath())
    try:
        editor = MapEditor()
    except tk.TclError as error:
        pytest.skip(f"Tk unavailable: {error}")
    editor.withdraw()
    try:
        editor.game_root = tmp_path
        window = editor.open_xpath_editor()
        assert window is not None
        window.withdraw()
        assert [(link.source, link.target) for link in window.links] == [(0, 1)]
        assert "Enemy" in window.listing.get(0)
        assert "East route" in window.listing.get(0)
        assert "East route" in window.target_choice["values"][0]
        window.select(1)
        assert "1 incoming" in window.status_var.get()
        window.x_var.set("35")
        window.y_var.set("3")
        window.z_var.set("45")
        window.apply()
        window.select(0)
        window.link_list.selection_set(0)
        window.target_choice.current(0)
        window.retarget_link()
        assert window.link_changes == {(0, 0): 0}
        window.undo()
        assert window.link_changes == {}
        window.redo()
        assert window.link_changes == {(0, 0): 0}
        window.save_to_project()
        assert editor.project["xpath_edits"]["Mission.xPath"]["points"] == {"1": [35, 3, 45]}
        assert editor.project["xpath_edits"]["Mission.xPath"]["links"] == {"0:0": 0}
        editor.undo_layout()
        assert editor.project["xpath_edits"] == {}
        window.destroy()
    finally:
        editor.destroy()
