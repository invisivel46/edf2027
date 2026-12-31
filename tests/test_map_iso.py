from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dxm import ModelProfile
from map_iso import box_faces, camera_axes, iso_point, pan_camera


def test_isometric_projection_keeps_height_and_quarter_turns():
    camera = (0, 0, 0)
    origin = (100, 100)
    ground = iso_point(10, 0, 0, camera, origin, 2)
    raised = iso_point(10, 20, 0, camera, origin, 2)
    assert raised[0] == ground[0]
    assert raised[1] < ground[1]
    assert camera_axes(10, 0, 1) == (0, 10)
    assert camera_axes(10, 0, 4) == (10, 0)


def test_isometric_box_uses_yaw_and_model_height():
    profile = ModelProfile((-5, 0, -5, 5, 20, 5), ())
    original = box_faces(profile, (10, 3, 20, 0, 0, 0), (10, 3, 20), (200, 200), 2)
    rotated = box_faces(profile, (10, 3, 20, 0, 45, 0), (10, 3, 20), (200, 200), 2)
    sides, top = original
    assert len(sides) == 4
    assert len(top) == 8
    assert [depth for depth, _ in sides] == sorted(depth for depth, _ in sides)
    assert top != rotated[1]


def test_drag_pan_keeps_ground_point_under_cursor_at_every_view_angle():
    point = (120, 0, -75)
    camera = (20, 0, 30)
    origin = (400, 280)
    for turn in range(4):
        before = iso_point(*point, camera, origin, 1.8, turn)
        moved = pan_camera(camera, 45, -30, 1.8, turn)
        after = iso_point(*point, moved, origin, 1.8, turn)
        assert abs(after[0] - before[0] - 45) < 1e-9
        assert abs(after[1] - before[1] + 30) < 1e-9
