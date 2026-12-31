from dataclasses import replace
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from collision_scan import collision_scans, compare_collision_scans, latest_collision_scan
from map_script_check import check_script


def _scan(x=340, z=-150, radius=30, hits=49):
    lines = [f"[game] groundscan: begin x={x:.2f} z={z:.2f} "
             f"radius={radius:.2f} base_y=0.00 n=7"]
    for iz in range(-3, 4):
        for ix in range(-3, 4):
            index = (iz + 3) * 7 + ix + 3
            hit = index < hits
            lines.append(f"[game] groundscan: sample x={x + radius * ix / 3:.2f} "
                         f"z={z + radius * iz / 3:.2f} hit={'yes' if hit else 'no'} "
                         f"y={index:.2f}")
    lines.append(f"[game] groundscan: end samples=49 hits={hits}")
    return "\n".join(lines)


def test_latest_complete_scan_ignores_interrupted_and_inconsistent_blocks():
    first = _scan(hits=48)
    second = _scan(x=360, hits=35)
    interrupted = _scan(x=400).rsplit("\n", 1)[0]
    scan = latest_collision_scan(first + "\n" + second + "\n" + interrupted)
    assert scan is not None
    assert len(collision_scans(first + "\n" + second + "\n" + interrupted)) == 2
    assert (scan.x, scan.z, scan.radius, len(scan.samples)) == (360, -150, 30, 49)
    assert sum(sample.hit for sample in scan.samples) == 35
    assert latest_collision_scan(_scan().replace("hits=49", "hits=48")) is None
    assert latest_collision_scan(_scan().replace("sample x=310.00", "sample x=311.00", 1)) is None


def test_groundscan_script_arguments_match_game_limits():
    assert not check_script("groundscan 340 -150 30 0")
    assert not check_script("groundscan 340f -150f 30f 0f")
    assert "radius" in check_script("groundscan 0 0 301")[0].message
    assert "beyond" in check_script("groundscan 99990 0 30")[0].message


def test_collision_comparison_classifies_height_and_hit_changes():
    baseline = latest_collision_scan(_scan())
    assert baseline is not None
    samples = list(baseline.samples)
    samples[0] = replace(samples[0], y=samples[0].y + 0.65)
    samples[1] = replace(samples[1], y=samples[1].y - 0.4)
    samples[2] = replace(samples[2], hit=False)
    samples[3] = replace(samples[3], y=samples[3].y + 0.02)
    edited = replace(baseline, samples=tuple(samples))
    changes = compare_collision_scans(baseline, edited)
    assert [change.kind for change in changes[:4]] == ["raised", "lowered", "removed", "same"]
    assert changes[0].delta_y == pytest.approx(0.65)
    missing = list(baseline.samples)
    missing[4] = replace(missing[4], hit=False)
    assert compare_collision_scans(replace(baseline, samples=tuple(missing)), edited)[4].kind == "added"


def test_collision_comparison_rejects_mismatched_grids():
    baseline = latest_collision_scan(_scan())
    other = latest_collision_scan(_scan(x=360))
    assert baseline is not None and other is not None
    with pytest.raises(ValueError, match="same 7×7"):
        compare_collision_scans(baseline, other)
