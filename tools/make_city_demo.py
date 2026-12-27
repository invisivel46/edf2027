"""Build a playable Map01 city remix and wave script from an extracted EDF map.

Run: python tools/make_city_demo.py <Map01.xMap> <new-output-folder>
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from map_mod import build_project_mod, validate_project
from xmap import read, instances, instance_models


STREET_PROPS = (
    ("tree5.dxm", 341, -151),
    ("gaito.dxm", 331, -150),
    ("roadsign02.dxm", 343, -141),
    ("tyari_03.dxm", 354, -141),
)

ROADBLOCK_CARS = (
    ("kuruma_01.dxm", 355, 0.1, -150, 0),
    ("kuruma_02.dxm", 365, 0.1, -150, 12),
    ("kuruma_03.dxm", 375, 0.1, -150, -12),
)


def street_prop_indices(objects, models: list[str]) -> list[int]:
    """Locate the clearable corner near the first wave without relying on record order."""
    selected = []
    for name, x, z in STREET_PROPS:
        matches = sorted(((obj.x - x) ** 2 + (obj.z - z) ** 2, obj.index)
                         for obj in objects if models[obj.index].casefold() == name and
                         obj.extra == 0xFFFFFFFF)
        if not matches or matches[0][0] > 4 or matches[0][1] in selected:
            raise ValueError(f"Map01 lacks the expected clearable {name} near {x}, {z}")
        selected.append(matches[0][1])
    return selected


def safe_model_index(objects, models: list[str], name: str, x: float, z: float) -> int:
    """Find an unlinked source instance of a Map01 model for a new placement."""
    matches = sorted(((obj.x - x) ** 2 + (obj.z - z) ** 2, obj.index)
                     for obj in objects if models[obj.index].casefold() == name and
                     obj.extra == 0xFFFFFFFF)
    if not matches or matches[0][0] > 120 ** 2:
        raise ValueError(f"Map01 lacks a safe {name} template near {x}, {z}")
    return matches[0][1]


def create_project(source: Path) -> dict:
    if source.parent.name.casefold() != "map01" or source.name.casefold() != "map01.xmap":
        raise ValueError("the city demo needs Map01/Map01.xMap")
    data, _ = read(source)
    objects = instances(data)
    models = instance_models(data)
    # Clear a handful of unlinked street props from the first wave's corner.
    # The surrounding buildings, road geometry, and unrelated props remain.
    cleared = street_prop_indices(objects, models)
    cars = [{"source_index": safe_model_index(objects, models, name, x, z),
             "transform": [x, y, z, 0, yaw, 0]}
            for name, x, y, z, yaw in ROADBLOCK_CARS]
    project = {
        "format": "edf2027-map-v1",
        "name": "City Ambush",
        "mission": "M202",
        "spawns": [
            {"type": "ant", "count": 8, "x": 340, "y": 0, "z": -150, "delay": 3, "spacing": 10},
            {"type": "ant", "count": 8, "x": 320, "y": 0, "z": -80, "delay": 10, "spacing": 12},
            {"type": "spider", "count": 4, "x": 380, "y": 0, "z": -220, "delay": 18, "spacing": 15},
            {"type": "ufo", "count": 2, "x": 280, "y": 70, "z": -150, "delay": 30, "spacing": 25},
            {"type": "redant", "count": 3, "x": 340, "y": 0, "z": -150,
             "delay": 0, "trigger_radius": 35, "spacing": 10},
        ],
        "script": ("// Allied reinforcements arrive after the invader waves.\n"
                   "place tank 456 0 -124 90\n"
                   "place soldier 460 0 -124 90\n"
                   "mark city-ambush-waves-complete\n"),
        "menu_actions": [
            {"label": "Extra ant wave",
             "script": "spawn ant 6 340 0 -150\nmark city-ambush-menu-ants\n"},
            {"label": "Call allied backup",
             "script": ("place tank 456 0 -124 90\n"
                        "place soldier 460 0 -124 90\n"
                        "mark city-ambush-menu-backup\n")},
        ],
        "map_asset": "Map01/Map01.xMap",
        "map_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "map_source_path": str(source.resolve()),
        "map_removed": cleared,
        "map_clones": cars,
    }
    return validate_project(project)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map_source", type=Path)
    parser.add_argument("output", type=Path, help="new folder for project JSON and mod pack")
    args = parser.parse_args()
    source = args.map_source.resolve()
    output = args.output.resolve()
    if output.exists():
        parser.error("output folder already exists; choose a new path")
    try:
        project = create_project(source)
        output.mkdir(parents=True)
        project_path = output / "city-ambush.json"
        project_path.write_text(json.dumps(project, indent=2) + "\n", encoding="utf-8")
        mod = build_project_mod(project, output / "city-ambush", "city-ambush", source)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Project: {project_path}")
    print(f"Mod: {mod}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
