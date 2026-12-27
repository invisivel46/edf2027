from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_script_check import ScriptIssue, check_script


def test_map_demo_commands_check_clean():
    script = ("// City wave\nwait 5s; waitnear 340 -150 25 30s; waitclear 2 10s\n"
              "spawn ant 2 340 0 -150 # street wave\nplace tank 350 0 -145 90\n"
              "echo custom command remains available\n")
    assert check_script(script) == []


def test_invalid_map_commands_report_original_line_numbers():
    script = ("# setup\nspawn ant 2 340 0\nwaitnear 1 2 0\n"
              "place helicopter 1 2 3 9000; wait -5s\n")
    issues = check_script(script)
    assert [issue.line for issue in issues] == [2, 3, 4, 4]
    assert "spawn needs" in issues[0].message
    assert "radius" in issues[1].message
    assert "yaw" in issues[2].message
    assert "duration" in issues[3].message


def test_comments_and_quoted_semicolons_do_not_create_false_commands():
    assert check_script('echo "spawn ant 0; wait -1s" // comment\n# place rock 1 2 3') == []
    assert check_script('spawn "ant" +2 1.0f 0 0; wait 500MS') == []


def test_nonfinite_coordinates_and_excessive_wait_are_rejected():
    assert check_script("spawn ant 2 nan 0 0\nwait 3601s") == [
        ScriptIssue(1, "spawn x y z must each be within +/-100000"),
        ScriptIssue(2, "wait needs one duration of at most 3600 seconds")]


@pytest.mark.parametrize("command,message", [
    ("requiremission M000", "retail M###"),
    ("requiremission M202 extra", "retail M###"),
    ("waitmission 5s -1s", "timeout and settle"),
    ("waitclear -1", "max remaining"),
    ("waitclear 0 3601s", "timeout"),
    ("teleport 1 2", "teleport needs"),
    ("teleport nan 0 0", "teleport needs"),
    ("groundprobe 1", "groundprobe needs"),
    ("groundprobe 1 nan", "groundprobe needs"),
    ("god maybe", "optional on or off"),
    ("ammo refill extra", "optional on, off, or refill"),
    ("timescale 5", "0.1..4"),
    ("effects 0", "count from 1 to 5000"),
    ("effects 2 30 1 0", "per_tick"),
    ("stats verbose", "optional all"),
    ("players now", "takes no arguments"),
    ("mark", "needs a label"),
    ("exec a.cfg b.cfg", "one script file"),
])
def test_registered_command_errors_reported(command, message):
    issues = check_script(f"echo setup\n{command}\n")
    assert len(issues) == 1
    assert issues[0].line == 2
    assert message in issues[0].message


def test_valid_mission_and_debug_commands():
    script = ("requiremission M202\nwaitmission 15s 2s\nteleport 100 0 -25\n"
              "groundprobe 340 -150 0\n"
              "god on; ammo refill\neffects 5 30 1.5 2\nstats all\n"
              "mark wave start\nexec extra.cfg\n")
    assert check_script(script) == []


def test_independent_area_event_checks_zone_and_nested_command():
    assert check_script("whennear 456 -124 50 spawn ant 6 340 0 -150") == []
    assert "radius" in check_script("whennear 456 -124 0 spawn ant 6 340 0 -150")[0].message
    assert "spawn count" in check_script("whennear 456 -124 50 spawn ant 0 340 0 -150")[0].message
    assert "immediate" in check_script("whennear 456 -124 50 wait 2s")[0].message


def test_fixed_spawn_spacing_is_checked():
    assert check_script("spawn ant 8 340 0 -150 12\n"
                        "whennear 340 -150 30 spawn redant 3 340 0 -150 10") == []
    assert "spacing" in check_script("spawn ant 8 340 0 -150 0.1")[0].message
