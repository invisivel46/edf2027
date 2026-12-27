"""Build a playable Map01 city remix and wave script from an extracted EDF map.

Run: python tools/make_city_demo.py <Map01.xMap> <new-output-folder>
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from map_mod import build_project_mod, validate_project
from xmap import read, instances


def create_project(source: Path) -> dict:
    if source.parent.name.casefold() != "map01" or source.name.casefold() != "map01.xmap":
        raise ValueError("the city demo needs Map01/Map01.xMap")
    data, _ = read(source)
    objects = instances(data)
    if len(objects) < 4:
        raise ValueError("Map01 has too few objects for this demo")
    # A small street-corner remix uses only tested transform fields. The map
    # keeps all original objects, models, collision data and indices intact.
    offsets = ((25, 0), (-20, 12), (15, 20), (-12, -18))
    moves = {}
    for obj, (dx, dz) in zip(objects[:4], offsets):
        moves[str(obj.index)] = [obj.x + dx, obj.y, obj.z + dz,
                                  obj.rx, obj.ry, obj.rz]
    project = {
        "format": "edf2027-map-v1",
        "name": "City Ambush",
        "mission": "M202",
        "spawns": [
            {"type": "ant", "count": 8, "x": 340, "y": 0, "z": -150, "delay": 3},
            {"type": "ant", "count": 8, "x": 320, "y": 0, "z": -80, "delay": 10},
            {"type": "spider", "count": 4, "x": 380, "y": 0, "z": -220, "delay": 18},
            {"type": "ufo", "count": 2, "x": 280, "y": 70, "z": -150, "delay": 30},
        ],
        "script": ("// Allied reinforcements arrive after the invader waves.\n"
                   "place tank 456 0 -124 90\n"
                   "place soldier 460 0 -124 90\n"
                   "mark city-ambush-waves-complete\n"),
        "map_asset": "Map01/Map01.xMap",
        "map_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "map_source_path": str(source.resolve()),
        "map_changes": moves,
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
