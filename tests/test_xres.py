import hashlib
import struct
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dxm import dxb_entries, load_map_resource_catalog
from sgsl import decode, encode_literals
from xres import export_texture_overrides, extract_texture, replace_textures, texture_member
from tests.test_dxm import sample_dxm
from tests.test_xmap import sample_xmap
from map_mod import build_project_mod, validate_project


def sample_dds(payload: bytes = b"old pixels") -> bytes:
    header = bytearray(128)
    header[:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<II", header, 12, 4, 4)
    struct.pack_into("<I", header, 76, 32)
    header[84:88] = b"DXT1"
    return bytes(header) + payload


def sample_archive() -> bytes:
    members = [("model", "House.Dxm", sample_dxm()),
               ("texture", "Wall.dds", sample_dds())]
    data = bytearray(16 + 32 * len(members))
    struct.pack_into("<4sI", data, 0, b"DXB\0", len(members))
    for index, (kind, name, payload) in enumerate(members):
        record = 16 + index * 32
        kind_at = len(data); data.extend(kind.encode("utf-16-le") + b"\0\0")
        name_at = len(data); data.extend(name.encode("utf-16-le") + b"\0\0")
        member_at = len(data); data.extend(payload)
        struct.pack_into("<II", data, record, kind_at - record, name_at - record)
        struct.pack_into("<II", data, record + 16, len(payload), member_at - record)
    return bytes(data)


def test_texture_patch_keeps_dxb_layout_and_other_members():
    archive = sample_archive()
    changed = replace_textures(archive, {"wall.DDS": sample_dds(b"new pixels")})
    assert [(e.offset, e.size) for e in dxb_entries(changed)] == [
        (e.offset, e.size) for e in dxb_entries(archive)]
    assert texture_member(changed, "Wall.dds") == sample_dds(b"new pixels")
    model = dxb_entries(archive)[0]
    assert changed[model.offset:model.offset + model.size] == archive[model.offset:model.offset + model.size]
    with pytest.raises(ValueError, match="size or header"):
        replace_textures(archive, {"Wall.dds": sample_dds(b"short")})
    with pytest.raises(ValueError, match="size or header"):
        replace_textures(archive, {"Wall.dds": sample_dds().replace(b"DXT1", b"DXT5")})


def test_catalog_and_exported_texture_roundtrip_without_changing_source():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source, output = root / "Map01.xRes", root / "mod" / "Map01.xRes"
        replacement, extracted = root / "new.dds", root / "original.dds"
        source.write_bytes(encode_literals(sample_archive()))
        replacement.write_bytes(sample_dds(b"new pixels"))
        catalog = load_map_resource_catalog(source, root / "cache")
        assert catalog.textures["wall.dds"].size == len(sample_dds())
        assert "house.dxm" in load_map_resource_catalog(source, root / "cache").models
        extract_texture(source, "wall.DDS", extracted)
        assert extracted.read_bytes() == sample_dds()
        export_texture_overrides(source, output, {"Wall.dds": replacement}, catalog.source_sha256)
        assert texture_member(decode(output.read_bytes()), "wall.dds") == replacement.read_bytes()
        assert texture_member(decode(source.read_bytes()), "wall.dds") == sample_dds()
        with pytest.raises(ValueError, match="cannot overwrite"):
            export_texture_overrides(source, source, {"Wall.dds": replacement})


def test_map_mod_packages_texture_override_with_matching_resource_source():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        game = root / "game" / "Map01"
        game.mkdir(parents=True)
        xmap, xres = game / "Map01.xMap", game / "Map01.xRes"
        xmap.write_bytes(encode_literals(sample_xmap()))
        xres.write_bytes(encode_literals(sample_archive()))
        replacement = root / "painted.dds"
        replacement.write_bytes(sample_dds(b"new pixels"))
        project = {"format": "edf2027-map-v1", "name": "Painted City", "mission": "M202",
                   "spawns": [], "script": "", "map_asset": "Map01/Map01.xMap",
                   "map_sha256": hashlib.sha256(xmap.read_bytes()).hexdigest(),
                   "res_sha256": hashlib.sha256(xres.read_bytes()).hexdigest(),
                   "texture_overrides": {"Wall.dds": str(replacement)}}
        output = build_project_mod(project, root / "mods" / "painted-city", "painted-city", xmap)
        changed = decode((output / "assets" / "Map01" / "Map01.xRes").read_bytes())
        assert texture_member(changed, "wall.dds") == replacement.read_bytes()
        assert not (output / "assets" / "Map01" / "Map01.xMap").exists()
        assert texture_member(decode(xres.read_bytes()), "wall.dds") == sample_dds()
        del project["res_sha256"]
        with pytest.raises(ValueError, match="source .xRes SHA-256"):
            validate_project(project)
