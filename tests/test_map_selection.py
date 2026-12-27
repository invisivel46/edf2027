from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from map_selection import (move_script_marker, move_transforms, rotate_transforms,
                           script_markers, script_objects, script_zones, select_rectangle)


def test_rectangle_selects_the_same_objects_in_either_drag_direction():
    points = [(0, 0), (10, 20), (20, 10), (30, 30)]
    assert select_rectangle(points, (0, 0, 20, 20)) == {0, 1, 2}
    assert select_rectangle(points, (20, 20, 0, 0)) == {0, 1, 2}


def test_group_move_preserves_height_and_rotation():
    transforms = {2: (10, 4, 20, 1, 2, 3), 7: (-5, 0, 8, 0, 90, 0)}
    assert move_transforms(transforms, 15, -10) == {
        2: [25, 4, 10, 1, 2, 3],
        7: [10, 0, -2, 0, 90, 0],
    }


def test_group_rotation_preserves_spacing_and_turns_model_yaw():
    transforms = {2: (0, 4, 10, 1, 15, 3), 7: (20, 0, 10, 0, 90, 0)}
    assert rotate_transforms(transforms, 90) == {
        2: [10, 4, 0, 1, 105, 3],
        7: [10, 0, 20, 0, 180, 0],
    }
    assert rotate_transforms(transforms, -90) == {
        2: [10, 4, 20, 1, -75, 3],
        7: [10, 0, 0, 0, 0, 0],
    }
    assert transforms[2] == (0, 4, 10, 1, 15, 3)


def test_waitnear_zones_only_include_valid_commands():
    assert script_zones("// waitnear 1 2 3\nwaitnear 10 -20 30 5s\nwaitnear nan 0 10\n") == [
        (10, -20, 30)
    ]


def test_whennear_zone_can_move_without_changing_event_command():
    script = "whennear 10 -20 30 spawn ant 6 340 0 -150\n"
    assert script_zones(script) == [(10, -20, 30)]
    marker = script_markers(script)[0]
    assert (marker.kind, marker.label) == ("whennear", "event: spawn")
    assert move_script_marker(script.strip(), marker, 40, 50) == \
        "whennear 40 50 30 spawn ant 6 340 0 -150"


def test_place_objects_preview_only_finite_commands():
    assert script_objects("// place rock 1 2 3\nplace tank 10 0 -20 90\n"
                          "place rock nan 0 5\nplace soldier 4 2 8\n") == [
        ("tank", 10, -20), ("soldier", 4, 8)
    ]


def test_script_markers_move_only_position_words():
    markers = script_markers("// comment\n  waitnear 10 -20 30 5s\nplace tank 1 2 3 45\n")
    assert [(marker.line, marker.kind, marker.x, marker.z) for marker in markers] == [
        (2, "waitnear", 10, -20), (3, "place", 1, 3),
    ]
    assert move_script_marker("  waitnear 10   -20  30 5s", markers[0], 40, 50) == \
        "  waitnear 40   50  30 5s"
    assert move_script_marker("place tank 1 2 3 45", markers[1], -8, 7) == \
        "place tank -8 2 7 45"


def test_fixed_spawn_marker_moves_wave_without_changing_count_or_height():
    markers = script_markers("spawn ant 8 30 4 50\nspawn spider 3 45\nspawn ufo 2 nan 0 10\n")
    assert [(marker.line, marker.kind, marker.label, marker.x, marker.z) for marker in markers] == [
        (1, "spawn", "ant ×8", 30, 50),
    ]
    assert move_script_marker("  spawn ant 8 30  4 50", markers[0], -10, 80) == \
        "  spawn ant 8 -10  4 80"


def test_fixed_spawn_marker_preserves_spacing_when_dragged():
    script = "spawn ant 8 30 4 50 12"
    marker = script_markers(script)[0]
    assert move_script_marker(script, marker, -10, 80) == "spawn ant 8 -10 4 80 12"
    assert script_markers("spawn ant 8 30 4 50 0.1") == []
