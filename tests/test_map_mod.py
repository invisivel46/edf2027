import math
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_mod import build_project_mod, compile_script, formation_offsets, stage_assets, validate_project
from mod_manager import read_mod


class MapModTests(unittest.TestCase):
    def test_script_orders_spawns_and_preserves_absolute_coordinates(self):
        project = validate_project({
            "format": "edf2027-map-v1", "name": "Test", "mission": "M202",
            "spawns": [
                {"type": "spider", "count": 2, "x": 40, "y": 0, "z": -30, "delay": 5},
                {"type": "ant", "count": 1, "x": 10, "y": 0, "z": 20, "delay": 0},
            ], "script": "god on",
        })
        script = compile_script(project)
        self.assertIn("waitmission 0 2s\nrequiremission M202\n", script)
        self.assertLess(script.index("spawn ant 1 10 0 20"), script.index("spawn spider 2 40 0 -30"))
        self.assertIn("wait 5s", script)
        self.assertTrue(script.endswith("god on\n"))

    def test_wave_can_wait_for_invaders_to_clear(self):
        project = validate_project({
            "format": "edf2027-map-v1", "name": "Clear gate", "mission": "M202",
            "spawns": [{"type": "ant", "count": 2, "x": 0, "y": 0, "z": 0},
                       {"type": "spider", "count": 1, "x": 10, "y": 0, "z": 0,
                        "delay": 5, "wait_clear": True, "clear_max_remaining": 1,
                        "clear_timeout": 30}],
        })
        script = compile_script(project)
        self.assertIn("spawn ant 2 0 0 0\nwait 5s\nwaitclear 1 30s\n"
                      "spawn spider 1 10 0 0", script)
        project["spawns"][1]["clear_max_remaining"] = -1
        with self.assertRaisesRegex(ValueError, "clear_max_remaining"):
            validate_project(project)

    def test_area_waves_arm_before_timed_waves_without_blocking_them(self):
        project = validate_project({
            "format": "edf2027-map-v1", "name": "Crossroads", "mission": "M202",
            "spawns": [
                {"type": "ant", "count": 2, "x": 340, "y": 0, "z": -150, "delay": 5},
                {"type": "spider", "count": 3, "x": 456, "y": 0, "z": -124,
                 "delay": 0, "trigger_radius": 50},
            ]})
        script = compile_script(project)
        self.assertLess(script.index("whennear 456 -124 50 spawn spider 3 456 0 -124"),
                        script.index("wait 5s\nspawn ant 2 340 0 -150"))
        project["spawns"][1]["delay"] = 1
        with self.assertRaisesRegex(ValueError, "cannot also use a delay"):
            validate_project(project)
        project["spawns"][1]["delay"] = 0
        project["spawns"][1]["trigger_radius"] = 0
        with self.assertRaisesRegex(ValueError, "trigger radius"):
            validate_project(project)

    def test_fixed_wave_spacing_compiles_and_matches_ring_preview(self):
        project = validate_project({
            "format": "edf2027-map-v1", "name": "Formation", "mission": "M202",
            "spawns": [
                {"type": "ant", "count": 8, "x": 10, "y": 0, "z": 20,
                 "delay": 2, "spacing": 12},
                {"type": "redant", "count": 3, "x": 30, "y": 0, "z": 40,
                 "trigger_radius": 25, "spacing": 10},
            ]})
        script = compile_script(project)
        self.assertIn("spawn ant 8 10 0 20 12", script)
        self.assertIn("whennear 30 40 25 spawn redant 3 30 0 40 10", script)
        offsets = formation_offsets(8, 12)
        self.assertEqual(len(offsets), 8)
        self.assertEqual(offsets[0], (0, 0))
        self.assertAlmostEqual(max(math.hypot(x, z) for x, z in offsets), 26.4)
        project["spawns"][0]["spacing"] = 0.1
        with self.assertRaisesRegex(ValueError, "spacing"):
            validate_project(project)

    def test_staging_keeps_original_and_applies_override(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            mod = root / "mod"
            output = root / "staged"
            (game / "Map01").mkdir(parents=True)
            (mod / "assets" / "Map01").mkdir(parents=True)
            (game / "default.xex").write_bytes(b"xex")
            (game / "Map01" / "Map01.xMap").write_bytes(b"original")
            (mod / "assets" / "Map01" / "Map01.xMap").write_bytes(b"modded")
            linked, copied = stage_assets(game, mod, output)
            self.assertEqual((linked, copied), (1, 1))
            self.assertEqual((output / "Map01" / "Map01.xMap").read_bytes(), b"modded")
            self.assertEqual((game / "Map01" / "Map01.xMap").read_bytes(), b"original")
            with self.assertRaises(ValueError):
                stage_assets(game, mod, output)

    def test_rejects_unbounded_spawn(self):
        with self.assertRaises(ValueError):
            validate_project({"format": "edf2027-map-v1", "name": "Test", "mission": "M202",
                              "spawns": [{"type": "ant", "count": 3000, "x": 0, "y": 0, "z": 0}]})

    def test_map_pack_runs_on_each_matching_mission_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            project = validate_project({"format": "edf2027-map-v1", "name": "Test",
                                        "mission": "M202", "spawns": [{"type": "ant", "count": 1,
                                        "x": 0, "y": 0, "z": 0}]})
            output = build_project_mod(project, Path(temp) / "map-pack", "map-pack")
            script = (output / "scripts" / "mission.cfg").read_text(encoding="utf-8")
            self.assertIn("requiremission M202\nspawn ant", script)
            self.assertFalse((output / "scripts" / "startup.cfg").exists())

    def test_map_pack_builds_in_game_menu_action(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = validate_project({"format": "edf2027-map-v1", "name": "City demo",
                                        "mission": "M202", "spawns": [],
                                        "menu_actions": [{"label": "More ants",
                                                          "script": "spawn ant 5 30\nmark extra-wave"}]})
            mod = build_project_mod(project, root / "city", "city")
            self.assertEqual(len(read_mod(mod).menu_actions), 1)
            action = mod / "scripts" / "menu" / "action0.cfg"
            self.assertEqual(action.read_text(),
                             "requiremission M202\nspawn ant 5 30\nmark extra-wave\n")
            game = root / "game"
            game.mkdir()
            (game / "default.xex").write_bytes(b"xex")
            stage_assets(game, mod, root / "stage")
            self.assertIn("city\tMore ants\tcity__0.cfg",
                          (root / "stage" / "edf2027.menu.txt").read_text())
            self.assertEqual((root / "stage" / "edf2027_mod_scripts" / "menu" / "city__0.cfg").read_bytes(),
                             action.read_bytes())

    def test_rejects_nonretail_mission_label(self):
        with self.assertRaises(ValueError):
            validate_project({"format": "edf2027-map-v1", "name": "Test",
                              "mission": "Map01", "spawns": []})

    def test_failed_build_leaves_no_partial_mod_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "mods" / "broken"
            project = {"format": "edf2027-map-v1", "name": "Broken",
                       "mission": "M202", "spawns": [], "script": "",
                       "bvm_edits": {"Mission.bvm": {
                           "source_path": str(root / "M202" / "Mission.bvm"),
                           "source_sha256": "0" * 64,
                           "strings": {"1": "A"}}}}
            with self.assertRaises(OSError):
                build_project_mod(project, output, "broken")
            self.assertFalse(output.exists())
            self.assertEqual(list(output.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
