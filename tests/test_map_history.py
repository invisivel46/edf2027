import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from map_history import LayoutHistory


class LayoutHistoryTests(unittest.TestCase):
    def test_drag_records_one_edit_and_redo_is_cleared_by_new_edit(self):
        history = LayoutHistory()
        initial = {"spawns": [], "map_changes": {}}
        moved = {"spawns": [], "map_changes": {"3": [10, 0, 20]}}
        rotated = {"spawns": [], "map_changes": {"3": [10, 0, 20, 0, 90, 0]}}
        history.record(initial, moved)
        self.assertEqual(history.undo(moved), initial)
        self.assertEqual(history.redo(initial), moved)
        self.assertEqual(history.undo(moved), initial)
        history.record(initial, rotated)
        self.assertIsNone(history.redo(rotated))
        self.assertEqual(history.undo(rotated), initial)

    def test_snapshot_is_detached_from_live_project(self):
        history = LayoutHistory()
        before = {"spawns": [], "map_changes": {}}
        after = {"spawns": [{"x": 1}], "map_changes": {}}
        history.record(before, after)
        after["spawns"][0]["x"] = 99
        self.assertEqual(history.undo(after), before)
        self.assertEqual(history.redo(before)["spawns"][0]["x"], 99)


if __name__ == "__main__":
    unittest.main()
