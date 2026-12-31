"""Find a retail mission's map from the mission's own BVM string table."""

from __future__ import annotations

from pathlib import Path
import re

from bvm import strings
from sgsl import decode


MISSION_ID = re.compile(r"M(?!000)[0-9]{3}\Z")
MAP_NAME = re.compile(r"Map([0-9]{2})\Z", re.IGNORECASE)


def mission_map(game_root: Path, mission: str) -> Path:
    if not MISSION_ID.fullmatch(mission):
        raise ValueError("mission must be a retail M### folder")
    source = game_root / "Mission" / mission / "Mission.bvm"
    found = {f"Map{match.group(1)}" for entry in strings(decode(source.read_bytes()))
             if (match := MAP_NAME.fullmatch(entry.text))}
    if len(found) != 1:
        raise ValueError(f"{mission} names {len(found)} map assets; choose an .xMap manually")
    name = found.pop()
    path = game_root / name / f"{name}.xMap"
    if not path.is_file():
        raise FileNotFoundError(f"{mission} names {name}, but {path} is missing")
    return path
