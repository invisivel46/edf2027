import hashlib
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_mod import build_project_mod, stage_assets, validate_project
from sgsl import decode, encode_literals
from xpath import group_labels, links, move_points, points


def sample_xpath() -> bytes:
    data = bytearray(b"XPTH" + struct.pack("<II", 1, 20) + bytes(8))
    data.extend(struct.pack("<III", 0, 2, 0))
    data.extend(bytes(4))
    data.extend(struct.pack("<3fIII", 10, 1, 20, 36, 1, 110))
    data.extend(struct.pack("<3fIII", 30, 2, 40, 0, 0, 130))
    data.extend(struct.pack("<i", -28))
    data.extend(b"unchanged links and names")
    return bytes(data)


def labeled_sample_xpath() -> bytes:
    data = bytearray(sample_xpath())
    if len(data) % 2:
        data.append(0)
    group_label = len(data)
    data.extend("Enemy\0".encode("utf-16le"))
    point_label = len(data)
    data.extend("East route\0".encode("utf-16le"))
    struct.pack_into("<i", data, 20, group_label - 20)
    struct.pack_into("<i", data, 56, point_label - 56)
    return bytes(data)


def test_route_labels_decode_without_changing_points_or_links():
    data = labeled_sample_xpath()
    assert group_labels(data) == ("Enemy",)
    assert [point.label for point in points(data)] == ["East route", None]
    assert [(link.source, link.target) for link in links(data)] == [(0, 1)]


def test_route_links_ignore_text_region_that_looks_like_a_point_pointer():
    data = bytearray(labeled_sample_xpath())
    first_label = 20 + struct.unpack_from("<i", data, 20)[0]
    struct.pack_into("<I", data, 52, (first_label - 84) // 4 + 1)
    text_region = len(data)
    data.extend(struct.pack("<i", 36 - (text_region + 4)))
    struct.pack_into("<II", data, 72, text_region - 72, 1)
    assert [(link.source, link.target) for link in links(data)] == [(0, 1)]


@pytest.mark.parametrize("wrapped", [False, True])
def test_move_points_preserves_every_noncoordinate_byte(tmp_path, wrapped):
    original = sample_xpath()
    source_bytes = encode_literals(original) if wrapped else original
    source = tmp_path / "Mission.xPath"
    source.write_bytes(source_bytes)
    edited = move_points(source, {1: (35, 3, 45)}, hashlib.sha256(source_bytes).hexdigest())
    decoded = decode(edited)
    assert len(decoded) == len(original)
    assert decoded[:60] == original[:60]
    assert decoded[72:] == original[72:]
    assert points(decoded)[1].x == 35
    assert points(decoded)[1].group == 0
    assert [(link.source, link.target, link.slot) for link in links(decoded)] == [(0, 1, 0)]
    assert source.read_bytes() == source_bytes
    with pytest.raises(ValueError, match="SHA-256"):
        move_points(source, {0: (0, 0, 0)}, "0" * 64)


def test_map_pack_can_stage_route_point_move(tmp_path):
    mission = tmp_path / "Mission" / "M202"
    mission.mkdir(parents=True)
    source = mission / "Mission.xPath"
    source.write_bytes(sample_xpath())
    project = validate_project({
        "format": "edf2027-map-v1", "name": "Route test", "mission": "M202",
        "spawns": [], "xpath_edits": {"Mission.xPath": {
            "source_path": str(source), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "points": {"0": [11, 1, 21]}, "links": {"0:0": 0}}}})
    mod = build_project_mod(project, tmp_path / "mod", "route-test")
    patched = mod / "assets" / "Mission" / "M202" / "Mission.xPath"
    assert points(decode(patched.read_bytes()))[0].x == 11
    assert links(decode(patched.read_bytes()))[0].target == 0
    assert source.read_bytes() == sample_xpath()
    project["xpath_edits"]["Mission.xPath"]["links"] = {"bad": 0}
    with pytest.raises(ValueError, match="source:slot"):
        validate_project(project)
    game = tmp_path / "game"
    (game / "Mission" / "M202").mkdir(parents=True)
    (game / "default.xex").write_bytes(b"xex")
    (game / "Mission" / "M202" / "Mission.xPath").write_bytes(sample_xpath())
    stage_assets(game, mod, tmp_path / "stage")
    assert points((tmp_path / "stage" / "Mission" / "M202" / "Mission.xPath").read_bytes())[0].x == 11
    assert links((tmp_path / "stage" / "Mission" / "M202" / "Mission.xPath").read_bytes())[0].target == 0


def test_existing_link_can_be_retargeted_without_touching_other_bytes(tmp_path):
    original = sample_xpath()
    source = tmp_path / "Mission.xPath"
    source.write_bytes(original)
    edited = move_points(source, {}, hashlib.sha256(original).hexdigest(), {(0, 0): 0})
    assert [(link.source, link.target) for link in links(edited)] == [(0, 0)]
    assert edited[:84] == original[:84]
    assert edited[88:] == original[88:]
    with pytest.raises(ValueError, match="resolved source slot"):
        move_points(source, {}, hashlib.sha256(original).hexdigest(), {(1, 0): 0})
