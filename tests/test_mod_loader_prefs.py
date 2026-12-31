from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from mod_loader_prefs import LoaderPreferences, load_preferences, save_preferences


def test_loader_preferences_roundtrip_without_session_credentials():
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "edf" / "mod-loader.json"
        expected = LoaderPreferences("E:/game", "C:/mods", "C:/edf2027.exe",
                                     ("city", "weather"), ("weather", "city"))
        save_preferences(expected, path)
        assert load_preferences(path) == expected
        assert list(path.parent.iterdir()) == [path]
        assert "token" not in path.read_text(encoding="utf-8")


def test_invalid_loader_preferences_fall_back_to_empty():
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "mod-loader.json"
        path.write_text('{"format":"old"}', encoding="utf-8")
        assert load_preferences(path) == LoaderPreferences()
        path.write_text('{"format":"edf2027-mod-loader-v1","enabled":"city"}', encoding="utf-8")
        assert load_preferences(path) == LoaderPreferences()
