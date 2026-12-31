"""Load EDF2027 mod packs from a mods folder."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from game_launch import launch_game
from mod_manager import combine_scripts, discover_mods, resolve_selected_mods, stage_mods


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="List installed mod packs")
    listing.add_argument("mods_folder", type=Path)
    for command in ("stage", "launch"):
        item = sub.add_parser(command, help=f"{command} selected mod packs")
        if command == "launch":
            item.add_argument("executable", type=Path)
        item.add_argument("game_root", type=Path)
        item.add_argument("mods_folder", type=Path)
        item.add_argument("output", type=Path)
        item.add_argument("mod_ids", nargs="+", help="Enabled mods, in preferred load order")
    args = parser.parse_args(argv)
    try:
        installed = discover_mods(args.mods_folder)
        if args.command == "list":
            for mod in installed:
                dependencies = ", ".join(mod.requires) if mod.requires else "none"
                print(f"{mod.id} {mod.version} | {mod.name} | requires: {dependencies}")
            return 0
        if args.command == "launch" and not args.executable.is_file():
            raise ValueError("EDF2027 executable does not exist")
        mods = resolve_selected_mods(installed, args.mod_ids)
        startup = combine_scripts(mods, "startup")
        mission = combine_scripts(mods, "mission")
        original, overrides, conflicts = stage_mods(args.game_root, mods, args.output)
        print(f"Staged {original} original files and {overrides} overrides in {args.output}")
        for conflict in conflicts:
            print(f"override conflict (later mod wins): {conflict}")
        if args.command == "launch":
            paths = {"game_data_root": args.output}
            for name, script in (("startup", startup), ("mission", mission)):
                if script:
                    path = args.output.with_name(args.output.name + f".{name}.cfg")
                    path.write_text(script, encoding="utf-8")
                    flag = "edf_exec" if name == "startup" else "edf_exec_mission"
                    paths[flag] = path
            launch_game(args.executable, paths)
            print("Launched EDF2027 with mods: " + ", ".join(mod.id for mod in mods))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"mods: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
