import hashlib
import math
import struct
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dxm import dxb_entries, dxm_profile, load_map_resource_catalog
from sgsl import decode, encode_literals
from xres import (export_texture_overrides, extract_texture, replace_models,
                  replace_resources, replace_textures, scale_dxm_model, texture_member)
from tests.test_dxm import sample_dxm
from tests.test_xmap import sample_xmap
from tests.test_xmap_collision import _triangle_ssc
from map_mod import build_project_mod, validate_project
from xmap_collision import model_collision_mesh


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


def sample_collision_xmap() -> bytes:
    payload = b"SGO\0\0\0\0\0" + _triangle_ssc()
    data = bytearray(0x100 + len(payload))
    data[:4] = b"XMAP"
    struct.pack_into("<III", data, 4, 0x102, 1, 0x30)
    struct.pack_into("<III", data, 0x30, 0x40, 0xD0, len(payload))
    name = "House.Dxm\0".encode("utf-16le")
    data[0x70:0x70 + len(name)] = name
    data[0x100:] = payload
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


def test_model_scale_keeps_dxb_layout_and_texture():
    original = sample_archive()
    model = sample_dxm()
    scaled = scale_dxm_model(model, 1.5)
    assert len(scaled) == len(model)
    assert dxm_profile(scaled).bounds == (-7.5, 0, -15, 7.5, 30, 15)
    patched = replace_resources(original, {"Wall.dds": sample_dds(b"new pixels")},
                                {"House.Dxm": 1.5})
    assert [(entry.offset, entry.size) for entry in dxb_entries(patched)] == [
        (entry.offset, entry.size) for entry in dxb_entries(original)]
    assert texture_member(patched, "Wall.dds") == sample_dds(b"new pixels")
    assert replace_models(original, {"house.dxm": 1.5}) != original
    with pytest.raises(ValueError, match="not in this archive"):
        replace_models(original, {"Missing.Dxm": 1.5})


def test_model_axis_scale_bounds():
    assert dxm_profile(scale_dxm_model(sample_dxm(), [2, 0.5, 3])).bounds == (
        -10, 0, -30, 10, 10, 30)


def test_axis_scale_transforms_normal_and_tangent():
    model = bytearray(224)
    model[:116] = sample_dxm()[:116]
    mesh = 72
    struct.pack_into("<IIIII", model, mesh + 8, 3, 44, 2, 80, 36)
    for index, semantic in enumerate((0, 1, 3)):
        struct.pack_into("<III", model, mesh + 44 + index * 12, index * 12, 2, semantic)
    for index, x in enumerate((-5, 5)):
        offset = mesh + 80 + index * 36
        struct.pack_into("<3f", model, offset, x, 0, 10)
        struct.pack_into("<3f", model, offset + 12, 0.6, 0.8, 0)
        struct.pack_into("<3f", model, offset + 24, 0.8, -0.6, 0)
    changed = scale_dxm_model(bytes(model), [2, 1, 0.5])
    assert struct.unpack_from("<3f", changed, 152) == (-10, 0, 5)
    normal = struct.unpack_from("<3f", changed, 164)
    tangent = struct.unpack_from("<3f", changed, 176)
    assert normal == pytest.approx(tuple(value / math.hypot(0.3, 0.8)
                                         for value in (0.3, 0.8, 0)), abs=1e-6)
    assert tangent == pytest.approx(tuple(value / math.hypot(1.6, 0.6)
                                          for value in (1.6, -0.6, 0)), abs=1e-6)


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


def test_map_mod_packages_matching_visible_and_collision_model_scale(tmp_path):
    game = tmp_path / "game" / "Map01"
    game.mkdir(parents=True)
    xmap, xres = game / "Map01.xMap", game / "Map01.xRes"
    xmap.write_bytes(encode_literals(sample_collision_xmap()))
    xres.write_bytes(encode_literals(sample_archive()))
    project = {"format": "edf2027-map-v1", "name": "Scaled City", "mission": "M202",
               "spawns": [], "script": "", "map_asset": "Map01/Map01.xMap",
               "map_sha256": hashlib.sha256(xmap.read_bytes()).hexdigest(),
               "res_sha256": hashlib.sha256(xres.read_bytes()).hexdigest(),
               "model_scales": {"House.Dxm": [1.5, 2, 0.5]}}
    output = build_project_mod(project, tmp_path / "mods" / "scaled-city", "scaled-city", xmap)
    changed_map = decode((output / "assets" / "Map01" / "Map01.xMap").read_bytes())
    changed_res = decode((output / "assets" / "Map01" / "Map01.xRes").read_bytes())
    assert model_collision_mesh(changed_map, "House.Dxm").triangles[0].vertices[1] == (1.5, 0, 0)
    model = next(entry for entry in dxb_entries(changed_res) if entry.name == "House.Dxm")
    assert dxm_profile(changed_res[model.offset:model.offset + model.size]).bounds == (
        -7.5, 0, -5, 7.5, 40, 5)
    assert model_collision_mesh(decode(xmap.read_bytes()), "House.Dxm").triangles[0].vertices[1] == (1, 0, 0)
    del project["res_sha256"]
    with pytest.raises(ValueError, match="source .xRes SHA-256"):
        validate_project(project)
