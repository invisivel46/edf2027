import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from mod_manager import (combine_scripts, discover_mods, preview_assets, read_mod,
                         resolve_mods, resolve_selected_mods, stage_mods)


def make_mod(folder: Path, mod_id: str, requires=(), asset: bytes | None = None) -> None:
    folder.mkdir(parents=True)
    (folder / "mod.json").write_text(json.dumps({
        "format": "edf2027-mod-v1", "id": mod_id, "name": mod_id,
        "version": "1.0", "requires": list(requires),
    }), encoding="utf-8")
    if asset is not None:
        target = folder / "assets" / "Map01" / "Map01.xMap"
        target.parent.mkdir(parents=True)
        target.write_bytes(asset)


class ModManagerTests(unittest.TestCase):
    def test_dependency_order_conflict_and_staging(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            (game / "Map01").mkdir(parents=True)
            (game / "default.xex").write_bytes(b"xex")
            (game / "Map01" / "Map01.xMap").write_bytes(b"original")
            mods = root / "mods"
            make_mod(mods / "base", "base", asset=b"base")
            make_mod(mods / "city", "city", requires=("base",), asset=b"city")
            (mods / "city" / "scripts").mkdir()
            (mods / "city" / "scripts" / "mission.cfg").write_text("spawn ant 1 0 0 0\n")
            discovered = discover_mods(mods)
            ordered = resolve_selected_mods(discovered, ["city"])
            self.assertEqual([mod.id for mod in ordered], ["base", "city"])
            self.assertEqual(preview_assets(ordered),
                             (1, ["Map01/Map01.xMap: base -> city"]))
            self.assertIn("spawn ant", combine_scripts(ordered, "mission"))
            output = root / "staged"
            count, overrides, conflicts = stage_mods(game, ordered, output)
            self.assertEqual((count, overrides), (1, 1))
            self.assertEqual((output / "Map01" / "Map01.xMap").read_bytes(), b"city")
            self.assertEqual((game / "Map01" / "Map01.xMap").read_bytes(), b"original")
            self.assertEqual(len(conflicts), 1)
            self.assertEqual((output / "edf2027.mods.txt").read_text(encoding="utf-8"),
                             "EDF2027_MOD_STAGE_V1\nbase\tbase\t1.0\ncity\tcity\t1.0\n")
            self.assertEqual((output / "edf2027_mod_scripts" / "city.cfg").read_text(),
                             "spawn ant 1 0 0 0\n")
            self.assertFalse((output / "edf2027_mod_scripts" / "base.cfg").exists())

    def test_mod_assets_cannot_override_staged_script_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            game.mkdir()
            (game / "default.xex").write_bytes(b"xex")
            mod_root = root / "mod"
            make_mod(mod_root, "pack")
            reserved = mod_root / "assets" / "edf2027_mod_scripts"
            reserved.mkdir(parents=True)
            (reserved / "pack.cfg").write_text("mark unexpected\n")
            with self.assertRaisesRegex(ValueError, "cannot replace edf2027_mod_scripts"):
                stage_mods(game, [read_mod(mod_root)], root / "output")

    def test_pack_menu_actions_stage_named_scripts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            game.mkdir()
            (game / "default.xex").write_bytes(b"xex")
            mod_root = root / "mod"
            make_mod(mod_root, "city")
            menu = mod_root / "scripts" / "menu"
            menu.mkdir(parents=True)
            (menu / "reinforcements.cfg").write_text("requiremission M202\nspawn ant 5 30\n")
            data = json.loads((mod_root / "mod.json").read_text())
            data["menu_actions"] = [{"label": "Call reinforcements", "script": "reinforcements.cfg"}]
            (mod_root / "mod.json").write_text(json.dumps(data))
            mod = read_mod(mod_root)
            output = root / "staged"
            stage_mods(game, [mod], output)
            self.assertEqual((output / "edf2027.menu.txt").read_text(),
                             "EDF2027_MOD_MENU_V1\ncity\tCall reinforcements\tcity__0.cfg\n")
            self.assertEqual((output / "edf2027_mod_scripts" / "menu" / "city__0.cfg").read_text(),
                             "requiremission M202\nspawn ant 5 30\n")
            self.assertFalse((output / "edf2027_mod_scripts" / "city__0.cfg").exists())
            data["menu_actions"][0]["script"] = "../outside.cfg"
            (mod_root / "mod.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "script must be a .cfg filename"):
                read_mod(mod_root)

    def test_missing_dependency_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_mod(root / "city", "city", requires=("base",))
            with self.assertRaises(ValueError):
                resolve_mods(discover_mods(root))
            with self.assertRaisesRegex(ValueError, "missing mod base"):
                resolve_selected_mods(discover_mods(root), ["city"])

    def test_catalog_rejects_duplicate_ids_and_dependency_cycles(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_mod(root / "first", "duplicate")
            make_mod(root / "second", "duplicate")
            with self.assertRaisesRegex(ValueError, "duplicate mod id"):
                resolve_selected_mods(discover_mods(root), ["duplicate"])

    def test_combined_mission_scripts_keep_pack_boundaries(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for mod_id, mission in (("other", "M301"), ("city", "M202")):
                root = folder / mod_id
                make_mod(root, mod_id)
                (root / "scripts").mkdir()
                (root / "scripts" / "mission.cfg").write_text(
                    f"requiremission {mission}\nmark {mod_id}-ran\n", encoding="utf-8")
            mods = discover_mods(folder)
            combined = combine_scripts(mods, "mission")
            self.assertIn("modbegin city\nrequiremission M202\n", combined)
            self.assertIn("modbegin other\nrequiremission M301\n", combined)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_mod(root / "a", "a", requires=("b",))
            make_mod(root / "b", "b", requires=("a",))
            with self.assertRaisesRegex(ValueError, "dependency cycle"):
                resolve_selected_mods(discover_mods(root), ["a"])


if __name__ == "__main__":
    unittest.main()
