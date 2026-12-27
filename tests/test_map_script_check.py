from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_script_check import ScriptIssue, check_script


def test_map_demo_commands_check_clean():
    script = ("// City wave\nwait 5s; waitnear 340 -150 25 30s\n"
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
