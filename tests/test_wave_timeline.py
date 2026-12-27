from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from wave_timeline import MAX_DELAY, time_x, x_time


def test_timeline_coordinates_snap_and_clamp():
    assert x_time(time_x(12, 10), 10) == 12
    assert x_time(time_x(12.5, 10), 10) == 13
    assert x_time(time_x(12.36, 10), 10, snap=False) == 12.4
    assert x_time(-100, 10) == 0
    assert x_time(time_x(MAX_DELAY + 100, 10), 10) == MAX_DELAY
