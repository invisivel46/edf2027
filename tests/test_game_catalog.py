from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from game_catalog import mission_map
from sgsl import encode_literals


def make_mission(root: Path, *names: str) -> None:
    data = bytearray(0x60)
    data[:4] = b" MVB"
    data.extend("\0".join(names).encode("cp932") + b"\0\xba\xba")
    struct.pack_into(">I", data, 0x38, 0x60)
    struct.pack_into(">I", data, 0x44, len(data))
    source = root / "Mission" / "M202" / "Mission.bvm"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(encode_literals(data))


def test_mission_map_reads_retail_bvm_reference(tmp_path: Path):
    make_mission(tmp_path, "Map01", "GiantAnt015")
    map_path = tmp_path / "Map01" / "Map01.xMap"
    map_path.parent.mkdir()
    map_path.write_bytes(b"map")
    assert mission_map(tmp_path, "M202") == map_path


def test_mission_map_rejects_missing_or_ambiguous_assets(tmp_path: Path):
    make_mission(tmp_path, "Map01", "Map02")
    with pytest.raises(ValueError, match="2 map assets"):
        mission_map(tmp_path, "M202")
    make_mission(tmp_path, "Map01")
    with pytest.raises(FileNotFoundError, match="Map01"):
        mission_map(tmp_path, "M202")
    with pytest.raises(ValueError, match="M###"):
        mission_map(tmp_path, "../M202")
