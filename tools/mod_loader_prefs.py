"""Local path and load-order preferences for the desktop mod loader."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile


@dataclass(frozen=True)
class LoaderPreferences:
    game_root: str = ""
    mods_folder: str = ""
    executable: str = ""
    enabled: tuple[str, ...] = ()
    order: tuple[str, ...] = ()


def preference_path() -> Path:
    base = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    return base / "EDF2027" / "mod-loader.json"


def load_preferences(path: Path | None = None) -> LoaderPreferences:
    path = path or preference_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("format") != "edf2027-mod-loader-v1":
            return LoaderPreferences()
        fields = [data.get(name, "") for name in ("game_root", "mods_folder", "executable")]
        enabled, order = data.get("enabled", []), data.get("order", [])
        if (any(not isinstance(value, str) or len(value) > 4096 for value in fields) or
                any(not isinstance(values, list) or any(not isinstance(item, str) for item in values)
                    for values in (enabled, order))):
            return LoaderPreferences()
        return LoaderPreferences(*fields, tuple(dict.fromkeys(enabled)), tuple(dict.fromkeys(order)))
    except (OSError, ValueError, TypeError, AttributeError):
        return LoaderPreferences()


def save_preferences(preferences: LoaderPreferences, path: Path | None = None) -> None:
    path = path or preference_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".mod-loader-", suffix=".json", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({"format": "edf2027-mod-loader-v1",
                       "game_root": preferences.game_root,
                       "mods_folder": preferences.mods_folder,
                       "executable": preferences.executable,
                       "enabled": list(preferences.enabled),
                       "order": list(preferences.order)}, stream, indent=2)
            stream.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
