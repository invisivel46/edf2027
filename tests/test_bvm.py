import hashlib
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from bvm import export_strings, replace_strings, strings
from map_mod import build_project_mod, validate_project
from sgsl import decode, encode_literals


def sample_bvm() -> bytes:
    data = bytearray(0x60)
    data[:4] = b" MVB"
    data[0x60:] = b"Map01\0GiantAnt015\0\xba\xba"
    struct.pack_into(">I", data, 0x38, 0x60)
    struct.pack_into(">I", data, 0x44, len(data))
    return bytes(data)


def test_string_slots_keep_offsets_and_layout():
    source = sample_bvm()
    found = strings(source)
    assert [(item.offset, item.text) for item in found] == [(0x60, "Map01"), (0x66, "GiantAnt015")]
    patched = replace_strings(source, {0x60: "Map02", 0x66: "GiantAnt025"})
    assert len(patched) == len(source)
    assert [(item.offset, item.text) for item in strings(patched)] == [(0x60, "Map02"), (0x66, "GiantAnt025")]
    assert patched[0x72:] == source[0x72:]


def test_rejects_length_change_and_bad_slot():
    with pytest.raises(ValueError, match="exactly 5"):
        replace_strings(sample_bvm(), {0x60: "longer"})
    with pytest.raises(ValueError, match="does not exist"):
        replace_strings(sample_bvm(), {0x61: "Map02"})


def test_archive_export_preserves_source_and_checks_hash(tmp_path):
    source, output = tmp_path / "Mission.bvm", tmp_path / "mod" / "Mission.bvm"
    compressed = encode_literals(sample_bvm())
    source.write_bytes(compressed)
    export_strings(source, output, {0x60: "Map02"}, hashlib.sha256(compressed).hexdigest())
    assert source.read_bytes() == compressed
    assert strings(decode(output.read_bytes()))[0].text == "Map02"
    with pytest.raises(ValueError, match="changed"):
        export_strings(source, tmp_path / "bad.bvm", {0x60: "Map02"}, "0" * 64)


def test_map_lab_mod_packages_bvm_without_map_edits(tmp_path):
    source = tmp_path / "game" / "Mission" / "M202" / "Mission.bvm"
    source.parent.mkdir(parents=True)
    source.write_bytes(encode_literals(sample_bvm()))
    project = {"format": "edf2027-map-v1", "name": "BVM mod", "mission": "M202",
               "spawns": [], "script": "",
               "bvm_edits": {"Mission.bvm": {"source_path": str(source),
                                               "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                                               "strings": {"96": "Map02"}}}}
    validate_project(project)
    output = build_project_mod(project, tmp_path / "mod", "bvm-mod")
    patched = output / "assets" / "Mission" / "M202" / "Mission.bvm"
    assert strings(decode(patched.read_bytes()))[0].text == "Map02"
    assert strings(decode(source.read_bytes()))[0].text == "Map01"


def test_map_lab_rejects_bvm_from_wrong_mission(tmp_path):
    project = {"format": "edf2027-map-v1", "name": "BVM mod", "mission": "M202",
               "spawns": [], "script": "",
               "bvm_edits": {"Mission.bvm": {"source_path": str(tmp_path / "M203" / "Mission.bvm"),
                                               "source_sha256": "0" * 64,
                                               "strings": {"96": "Map02"}}}}
    with pytest.raises(ValueError, match="source inside M202"):
        validate_project(project)
