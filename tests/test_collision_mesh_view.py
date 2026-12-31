from pathlib import Path
import sys
import tkinter as tk

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from collision_mesh_view import CollisionMeshView
from xmap_collision import CollisionBounds, CollisionMesh, CollisionTriangle


def test_mesh_view_draws_and_switches_payload_groups():
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"Tk unavailable: {error}")
    root.withdraw()
    groups = ((CollisionBounds((0, 1, 0), (2, 1, 2)),),
              (CollisionBounds((0, 1, 0), (1, 1, 1)),))
    calls = []

    def load(group):
        calls.append(group)
        triangle = CollisionTriangle(((0, 0, 0), (1, 0, 0), (0, 0, 1)), 0)
        return CollisionMesh((triangle,), 1, 1)

    try:
        view = CollisionMeshView(root, "building.Dxm", (10, 0, 20, 0, 0, 0), groups, load)
        view.update()
        view.redraw()
        assert "showing 1 of 1 triangles" in view.info.get()
        assert len(view.canvas.find_withtag("all")) == 1
        view.group.set("2")
        view._switch_group(None)
        assert calls == [0, 1]
        assert len(view.canvas.find_withtag("all")) == 1
    finally:
        root.destroy()
