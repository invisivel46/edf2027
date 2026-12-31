import struct
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from sgsl import SgslError, decode, encode_literals
from xmap import clone_instances, edit_instances, entries, export_patch, instance_models, instances, patch_instances
from map_mod import build_project_mod, main as map_mod_main, validate_project
from mod_manager import read_mod
import hashlib


def sample_xmap() -> bytes:
    data = bytearray(0xA0)
    data[:4] = b"XMAP"
    struct.pack_into("<III", data, 4, 0x102, 1, 0x30)
    struct.pack_into("<II", data, 16, 1, 0x80)
    struct.pack_into("<III", data, 0x30, 0x40, 0x30, 4)
    data[0x60:0x64] = b"DXM!"
    data[0x70:0x70 + len("Tree.Dxm\0".encode("utf-16le"))] = "Tree.Dxm\0".encode("utf-16le")
    struct.pack_into("<6fII", data, 0x80, 10, 2, -20, 0, 90, 0, 0xFFFFFFF0, 0xFFFFFFFF)
    return bytes(data)


class XmapTests(unittest.TestCase):
    def test_sgsl_literal_roundtrip_and_truncation(self):
        data = sample_xmap()
        self.assertEqual(decode(encode_literals(data)), data)
        with self.assertRaises(SgslError):
            decode(b"SGSL\x05\x00\x00\x00\xff\x01")

    def test_directory_and_transform_patch_preserve_other_bytes(self):
        data = sample_xmap()
        self.assertEqual(entries(data)[0].name, "Tree.Dxm")
        self.assertEqual(instance_models(data), ["Tree.Dxm"])
        self.assertEqual((instances(data)[0].x, instances(data)[0].z), (10, -20))
        patched = patch_instances(data, {0: (25, 3, -40)})
        self.assertEqual(patched[:0x80], data[:0x80])
        self.assertEqual(patched[0x8c:], data[0x8c:])
        self.assertEqual((instances(patched)[0].x, instances(patched)[0].y,
                          instances(patched)[0].z), (25, 3, -40))
        rotated = patch_instances(data, {0: (25, 3, -40, 10, 180, -5)})
        self.assertEqual((instances(rotated)[0].rx, instances(rotated)[0].ry,
                          instances(rotated)[0].rz), (10, 180, -5))
        self.assertEqual(rotated[0x98:], data[0x98:])

    def test_export_never_overwrites_source(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source.xMap"
            output = Path(temp) / "mod" / "Map01.xMap"
            source.write_bytes(encode_literals(sample_xmap()))
            with self.assertRaises(ValueError):
                export_patch(source, source, {0: (1, 2, 3)})
            export_patch(source, output, {0: (1, 2, 3)})
            self.assertEqual(instances(decode(output.read_bytes()))[0].x, 1)
            self.assertEqual(instances(decode(source.read_bytes()))[0].x, 10)

    def test_clone_rebases_the_model_name_reference(self):
        data = sample_xmap()
        cloned = clone_instances(data, [(0, (25, 3, -40, 0, 180, 0))])
        self.assertEqual(instance_models(cloned), ["Tree.Dxm", "Tree.Dxm"])
        self.assertEqual(len(instances(cloned)), 2)
        self.assertEqual((instances(cloned)[1].x, instances(cloned)[1].z,
                          instances(cloned)[1].ry), (25, -40, 180))
        self.assertEqual(cloned[24:len(data)], data[24:])
        self.assertNotEqual(instances(cloned)[0].object_ref, instances(data)[0].object_ref)
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source.xMap"
            output = Path(temp) / "clone.xMap"
            source.write_bytes(encode_literals(data))
            export_patch(source, output, {}, [(0, (25, 3, -40, 0, 180, 0))])
            self.assertEqual(instance_models(decode(output.read_bytes())), ["Tree.Dxm", "Tree.Dxm"])

    def test_remove_rebases_remaining_model_name_references(self):
        data = clone_instances(sample_xmap(), [(0, (25, 3, -40, 0, 180, 0))])
        edited = edit_instances(data, [], {0})
        self.assertEqual(instance_models(edited), ["Tree.Dxm"])
        self.assertEqual(instances(edited)[0].x, 25)
        combined = edit_instances(data, [(0, (45, 0, -50, 0, 0, 0))], {1})
        self.assertEqual(instance_models(combined), ["Tree.Dxm", "Tree.Dxm"])
        self.assertEqual([item.x for item in instances(combined)], [10, 45])
        with self.assertRaisesRegex(ValueError, "every XMAP"):
            edit_instances(sample_xmap(), [], {0})

    def test_project_mod_contains_map_script_and_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "game" / "Map01" / "Map01.xMap"
            source.parent.mkdir(parents=True)
            source.write_bytes(encode_literals(sample_xmap()))
            project = {"format": "edf2027-map-v1", "name": "Test City", "mission": "M001",
                       "spawns": [{"type": "ant", "count": 1, "x": 0, "y": 0, "z": 0}],
                       "script": "", "map_asset": "Map01/Map01.xMap",
                       "map_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                       "map_changes": {"0": [25, 3, -40]}}
            output = build_project_mod(project, root / "mods" / "test-city", "test-city", source)
            self.assertEqual(read_mod(output).id, "test-city")
            self.assertEqual(instances(decode((output / "assets" / "Map01" / "Map01.xMap").read_bytes()))[0].x, 25)
            self.assertIn("spawn ant 1 0 0 0", (output / "scripts" / "mission.cfg").read_text())
            self.assertEqual(instances(decode(source.read_bytes()))[0].x, 10)

    def test_project_mod_exports_a_persistent_clone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "game" / "Map01" / "Map01.xMap"
            source.parent.mkdir(parents=True)
            source.write_bytes(encode_literals(sample_xmap()))
            project = {"format": "edf2027-map-v1", "name": "New Tree", "mission": "M001",
                       "spawns": [], "script": "", "map_asset": "Map01/Map01.xMap",
                       "map_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                       "map_clones": [{"source_index": 0,
                                       "transform": [25, 3, -40, 0, 180, 0]}]}
            output = build_project_mod(project, root / "mods" / "tree", "tree", source)
            data = decode((output / "assets" / "Map01" / "Map01.xMap").read_bytes())
            self.assertEqual(instance_models(data), ["Tree.Dxm", "Tree.Dxm"])
            self.assertEqual(instances(data)[1].x, 25)

    def test_project_rejects_invalid_removal_indices(self):
        project = {"format": "edf2027-map-v1", "name": "Unsafe", "mission": "M001",
                   "spawns": [], "script": "", "map_removed": [-1]}
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            validate_project(project)

    def test_project_mod_exports_a_removal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "game" / "Map01" / "Map01.xMap"
            source.parent.mkdir(parents=True)
            two = clone_instances(sample_xmap(), [(0, (25, 3, -40, 0, 180, 0))])
            source.write_bytes(encode_literals(two))
            project = {"format": "edf2027-map-v1", "name": "Remove Tree", "mission": "M001",
                       "spawns": [], "script": "", "map_asset": "Map01/Map01.xMap",
                       "map_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                       "map_removed": [0]}
            output = build_project_mod(project, root / "mods" / "remove-tree", "remove-tree", source)
            data = decode((output / "assets" / "Map01" / "Map01.xMap").read_bytes())
            self.assertEqual(instance_models(data), ["Tree.Dxm"])
            self.assertEqual(instances(data)[0].x, 25)

    def test_cli_build_uses_saved_map_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "game" / "Map01" / "Map01.xMap"
            source.parent.mkdir(parents=True)
            source.write_bytes(encode_literals(sample_xmap()))
            project_path = root / "city.json"
            project_path.write_text(json.dumps({
                "format": "edf2027-map-v1", "name": "City", "mission": "M001",
                "spawns": [], "script": "", "map_asset": "Map01/Map01.xMap",
                "map_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "map_source_path": str(source),
                "map_changes": {"0": [60, 0, -80, 0, 45, 0]},
            }), encoding="utf-8")
            output = root / "mods" / "city"
            self.assertEqual(map_mod_main(["build", str(project_path), str(output), "city"]), 0)
            changed = instances(decode((output / "assets" / "Map01" / "Map01.xMap").read_bytes()))
            self.assertEqual(len(changed), 1)
            self.assertEqual(changed[0].x, 60)


if __name__ == "__main__":
    unittest.main()
