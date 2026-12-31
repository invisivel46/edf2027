"""EDF2027 map project compiler and non-destructive asset overlay launcher."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile

from game_launch import launch_game
from bvm import assemble_code, export_strings
from xmap import export_patch
from xres import export_resource_overrides
from xpath import move_points

SPAWN_TYPES = (
    "ant", "ant015", "redant", "queen", "spider", "spiderlord",
    "ufo", "ufo2", "ufo3", "carrier", "hector", "hectorkk", "hectormc",
    "hectormm", "hectormo", "hectoroc", "hectoroo", "hectorrr",
    "bighector", "bighectormm", "bighectorrr", "anthill", "monster",
    "mech", "walker", "civilian", "civilianf",
)
MAX_COORD = 100000
MISSION_ID = re.compile(r"M(?!000)[0-9]{3}\Z")


def validate_project(data: dict) -> dict:
    if data.get("format") != "edf2027-map-v1":
        raise ValueError("Unsupported project format")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        raise ValueError("Project needs a name")
    if not isinstance(data.get("mission"), str) or not MISSION_ID.fullmatch(data["mission"]):
        raise ValueError("Project needs a retail mission id such as M202")
    if not isinstance(data.get("spawns"), list):
        raise ValueError("Project needs a spawns list")
    for i, item in enumerate(data["spawns"], 1):
        if not isinstance(item, dict) or item.get("type") not in SPAWN_TYPES:
            raise ValueError(f"Spawn {i}: unsupported type")
        if type(item.get("count")) is not int or not 1 <= item["count"] <= 2000:
            raise ValueError(f"Spawn {i}: count must be 1..2000")
        for axis in ("x", "y", "z"):
            value = item.get(axis)
            if type(value) not in (int, float) or not -MAX_COORD <= value <= MAX_COORD:
                raise ValueError(f"Spawn {i}: {axis} must be a finite number within +/-{MAX_COORD}")
        delay = item.get("delay", 0)
        if type(delay) not in (int, float) or not 0 <= delay <= 3600:
            raise ValueError(f"Spawn {i}: delay must be 0..3600 seconds")
        if "spacing" in item:
            spacing = item["spacing"]
            if type(spacing) not in (int, float) or not 0.5 <= spacing <= 100:
                raise ValueError(f"Spawn {i}: spacing must be 0.5..100")
        if "trigger_radius" in item:
            radius = item["trigger_radius"]
            if type(radius) not in (int, float) or not 0.1 <= radius <= 100000:
                raise ValueError(f"Spawn {i}: trigger radius must be 0.1..100000")
            if delay != 0 or item.get("wait_clear", False):
                raise ValueError(f"Spawn {i}: area waves cannot also use a delay or wait_clear")
        if "wait_clear" in item and type(item["wait_clear"]) is not bool:
            raise ValueError(f"Spawn {i}: wait_clear must be true or false")
        if item.get("wait_clear", False):
            remaining = item.get("clear_max_remaining", 0)
            timeout = item.get("clear_timeout", 0)
            if type(remaining) is not int or not 0 <= remaining <= 100000:
                raise ValueError(f"Spawn {i}: clear_max_remaining must be 0..100000")
            if type(timeout) not in (int, float) or not 0 <= timeout <= 3600:
                raise ValueError(f"Spawn {i}: clear_timeout must be 0..3600 seconds")
    script = data.get("script", "")
    if not isinstance(script, str):
        raise ValueError("Script must be text")
    actions = data.get("menu_actions", [])
    if not isinstance(actions, list) or len(actions) > 8:
        raise ValueError("Menu actions must be a list of at most 8 buttons")
    for index, action in enumerate(actions, 1):
        if not isinstance(action, dict):
            raise ValueError(f"Menu action {index} must be an object")
        label, action_script = action.get("label"), action.get("script")
        if not isinstance(label, str) or not 1 <= len(label.encode("utf-8")) <= 64 or not label.strip() or \
                any(ord(char) < 32 for char in label):
            raise ValueError(f"Menu action {index} needs a printable label of 1..64 characters")
        if not isinstance(action_script, str) or not action_script.strip() or len(action_script) > 16384:
            raise ValueError(f"Menu action {index} needs 1..16384 characters of script")
    changes = data.get("map_changes", {})
    if not isinstance(changes, dict):
        raise ValueError("Map changes must be an object")
    for key, position in changes.items():
        if not isinstance(key, str) or not key.isdigit():
            raise ValueError("Map object indices must be nonnegative integers")
        if not isinstance(position, list) or len(position) not in (3, 6) or any(
            type(value) not in (int, float) or not -MAX_COORD <= value <= MAX_COORD
            for value in position
        ):
            raise ValueError(f"Map object {key} needs finite X/Y/Z coordinates and optional X/Y/Z angles")
    clones = data.get("map_clones", [])
    if not isinstance(clones, list):
        raise ValueError("Map clones must be a list")
    for index, clone in enumerate(clones):
        if not isinstance(clone, dict) or type(clone.get("source_index")) is not int or clone["source_index"] < 0:
            raise ValueError(f"Map clone {index} needs a source object index")
        transform = clone.get("transform")
        if not isinstance(transform, list) or len(transform) != 6 or any(
            type(value) not in (int, float) or not -MAX_COORD <= value <= MAX_COORD
            for value in transform
        ):
            raise ValueError(f"Map clone {index} needs six finite transform values")
    removed = data.get("map_removed", [])
    if not isinstance(removed, list) or any(type(index) is not int or index < 0 for index in removed):
        raise ValueError("Map removals must be nonnegative object indices")
    if len(set(removed)) != len(removed):
        raise ValueError("Map removal indices must be unique")
    textures = data.get("texture_overrides", {})
    if not isinstance(textures, dict) or len(textures) > 500:
        raise ValueError("Texture overrides must be a name-to-file object with at most 500 entries")
    texture_names = set()
    for name, path in textures.items():
        if not isinstance(name, str) or not name.lower().endswith(".dds") or \
                any(char in name for char in "/\\:\0") or name in (".", "..") or len(name) > 255:
            raise ValueError("Texture names must be single .dds filenames")
        if name.casefold() in texture_names:
            raise ValueError("Duplicate texture name ignoring case")
        texture_names.add(name.casefold())
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"Texture {name} needs a replacement DDS file path")
    scales = data.get("model_scales", {})
    if not isinstance(scales, dict) or len(scales) > 100:
        raise ValueError("Model scales must be a name-to-factor object with at most 100 entries")
    scale_names = set()
    for name, factor in scales.items():
        if not isinstance(name, str) or not name.lower().endswith(".dxm") or \
                any(char in name for char in "/\\:\0") or name in (".", "..") or len(name) > 255:
            raise ValueError("Model scale names must be single .Dxm filenames")
        if name.casefold() in scale_names:
            raise ValueError("Duplicate model scale name ignoring case")
        scale_names.add(name.casefold())
        from xmap_collision import scale_axes
        try:
            scale_axes(factor)
        except ValueError as error:
            raise ValueError(f"Model {name}: {error}") from error
    if changes or clones or removed or textures or scales:
        digest = data.get("map_sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest
        ):
            raise ValueError("Map edits need the source map SHA-256")
    if textures or scales:
        digest = data.get("res_sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest
        ):
            raise ValueError("Texture edits need the source .xRes SHA-256")
    bvm_edits = data.get("bvm_edits", {})
    if not isinstance(bvm_edits, dict) or len(bvm_edits) > 2:
        raise ValueError("BVM edits must contain at most Mission.bvm and Before.bvm")
    for filename, edit in bvm_edits.items():
        if filename not in ("Mission.bvm", "Before.bvm") or not isinstance(edit, dict):
            raise ValueError("BVM edits must name Mission.bvm or Before.bvm")
        source = edit.get("source_path")
        digest = edit.get("source_sha256")
        replacements = edit.get("strings", {})
        operands = edit.get("operands", {})
        insertions = edit.get("insertions", {})
        insertion_source = edit.get("insertion_source", {})
        removals = edit.get("removals", [])
        if not isinstance(source, str) or not source.strip() or Path(source).name != filename or \
                Path(source).parent.name != data["mission"]:
            raise ValueError(f"{filename} needs a source inside {data['mission']}")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"{filename} needs its source SHA-256")
        if not isinstance(replacements, dict) or len(replacements) > 1000 or any(
            not isinstance(offset, str) or not offset.isdigit() or
            not isinstance(value, str) or not value or "\0" in value
            for offset, value in replacements.items()
        ):
            raise ValueError(f"{filename} needs offset-to-string replacements")
        if not isinstance(operands, dict) or len(operands) > 10000 or any(
            not isinstance(offset, str) or not offset.isdigit() or
            not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-f]{2})+", value)
            for offset, value in operands.items()
        ):
            raise ValueError(f"{filename} needs offset-to-hex operand replacements")
        if not isinstance(insertions, dict) or len(insertions) > 1000 or any(
            not isinstance(offset, str) or not offset.isdigit() or
            not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-f]{2}){1,65536}", value)
            for offset, value in insertions.items()
        ):
            raise ValueError(f"{filename} needs offset-to-hex code insertions")
        if not isinstance(insertion_source, dict) or len(insertion_source) > len(insertions) or any(
            offset not in insertions or not isinstance(text, str) or len(text) > 65536
            for offset, text in insertion_source.items()
        ):
            raise ValueError(f"{filename} has invalid insertion source text")
        for offset, text in insertion_source.items():
            try:
                if assemble_code(text) != bytes.fromhex(insertions[offset]):
                    raise ValueError("source and bytecode differ")
            except ValueError as error:
                raise ValueError(f"{filename} insertion source at {offset} does not match its bytecode") from error
        if not isinstance(removals, list) or len(removals) > 10000 or any(
            not isinstance(offset, str) or not re.fullmatch(r"[0-9]+", offset) for offset in removals
        ) or len(removals) != len({int(offset) for offset in removals}):
            raise ValueError(f"{filename} needs a list of original instruction offsets to remove")
        if not replacements and not operands and not insertions and not removals:
            raise ValueError(f"{filename} has no BVM edits")
    xpath_edits = data.get("xpath_edits", {})
    if not isinstance(xpath_edits, dict) or len(xpath_edits) > 2:
        raise ValueError("XPTH edits must contain at most Mission.xPath and Before.xPath")
    for filename, edit in xpath_edits.items():
        if filename not in ("Mission.xPath", "Before.xPath") or not isinstance(edit, dict):
            raise ValueError("XPTH edits must name Mission.xPath or Before.xPath")
        source, digest = edit.get("source_path"), edit.get("source_sha256")
        moves, links = edit.get("points", {}), edit.get("links", {})
        if not isinstance(source, str) or not source.strip() or Path(source).name.casefold() != filename.casefold() or \
                Path(source).parent.name != data["mission"]:
            raise ValueError(f"{filename} needs a source inside {data['mission']}")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"{filename} needs its source SHA-256")
        if not isinstance(moves, dict) or not isinstance(links, dict) or \
                not 1 <= len(moves) + len(links) <= 10000:
            raise ValueError(f"{filename} needs 1..10000 point or link edits")
        for index, position in moves.items():
            if not isinstance(index, str) or not index.isdigit() or not isinstance(position, list) or \
                    len(position) != 3 or any(type(value) not in (int, float) or
                                              not math.isfinite(value) or abs(value) > MAX_COORD
                                              for value in position):
                raise ValueError(f"{filename} point moves need numeric indices and finite X/Y/Z")
        for key, target in links.items():
            if not isinstance(key, str) or not re.fullmatch(r"[0-9]+:[0-9]+", key) or \
                    type(target) is not int or target < 0:
                raise ValueError(f"{filename} links need source:slot keys and target point indices")
    source_path = data.get("map_source_path")
    if source_path is not None and (not isinstance(source_path, str) or not source_path.strip()):
        raise ValueError("Map source path must be text")
    return data


def load_project(path: Path) -> dict:
    return validate_project(json.loads(path.read_text(encoding="utf-8")))


def formation_offsets(count: int, spacing: float = 5) -> list[tuple[float, float]]:
    """Preview the native fixed-position spawn rings with a zero heading."""
    if count < 1 or not 0.5 <= spacing <= 100:
        raise ValueError("formation needs a positive count and spacing of 0.5..100")
    result = [(0.0, 0.0)]
    radius = float(spacing)
    while len(result) < count:
        capacity = max(6, int(2 * math.pi * radius / spacing))
        here = min(capacity, count - len(result))
        for index in range(here):
            angle = 2 * math.pi * index / here
            result.append((math.sin(angle) * radius, math.cos(angle) * radius))
        radius += spacing * 1.2
    return result[:count]


def compile_script(project: dict) -> str:
    lines = [
        "// EDF2027 map project: " + project["name"].replace("\n", " "),
        "// Intended mission: " + project["mission"].replace("\n", " "),
        "waitmission 0 2s",
        "requiremission " + project["mission"],
    ]
    for item in project["spawns"]:
        if "trigger_radius" in item:
            lines.append(f"whennear {item['x']:g} {item['z']:g} {item['trigger_radius']:g} "
                         f"spawn {item['type']} {item['count']} "
                         f"{item['x']:g} {item['y']:g} {item['z']:g}"
                         + (f" {item['spacing']:g}" if 'spacing' in item else ""))
    elapsed = 0.0
    for item in sorted((wave for wave in project["spawns"] if "trigger_radius" not in wave),
                       key=lambda entry: entry.get("delay", 0)):
        delay = float(item.get("delay", 0))
        if delay > elapsed:
            lines.append(f"wait {delay - elapsed:g}s")
            elapsed = delay
        if item.get("wait_clear", False):
            remaining = item.get("clear_max_remaining", 0)
            timeout = item.get("clear_timeout", 0)
            lines.append(f"waitclear {remaining}" + (f" {timeout:g}s" if timeout else ""))
        lines.append(
            f"spawn {item['type']} {item['count']} "
            f"{item['x']:g} {item['y']:g} {item['z']:g}"
            + (f" {item['spacing']:g}" if 'spacing' in item else "")
        )
    if project.get("script", "").strip():
        lines.extend(["// Additional console commands", project["script"].rstrip()])
    return "\n".join(lines) + "\n"


def export_script(project_path: Path, output: Path) -> None:
    project = load_project(project_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(compile_script(project), encoding="utf-8")


def build_project_mod(project: dict, output: Path, mod_id: str,
                      map_source: Path | None = None) -> Path:
    """Package a saved scenario and optional map moves as an EDF2027 mod pack."""
    from mod_manager import MOD_ID
    validate_project(project)
    if not MOD_ID.fullmatch(mod_id):
        raise ValueError("mod id must use lowercase letters, numbers, dots, dashes or underscores")
    output = output.resolve()
    if output.exists():
        raise ValueError("mod output folder already exists")
    changes = project.get("map_changes", {})
    clones = project.get("map_clones", [])
    removed = set(project.get("map_removed", []))
    textures = project.get("texture_overrides", {})
    scales = project.get("model_scales", {})
    if changes or clones or removed or textures or scales:
        if map_source is None or not map_source.is_file():
            raise ValueError("open the original .xMap before building this mod")
        digest = hashlib.sha256(map_source.read_bytes()).hexdigest()
        if digest != project["map_sha256"]:
            raise ValueError("the selected .xMap does not match this project")
        asset = PurePosixPath(project.get("map_asset", ""))
        if len(asset.parts) != 2 or any(part in ("", ".", "..") for part in asset.parts) or \
                not asset.parts[0].lower().startswith("map") or asset.suffix.lower() != ".xmap":
            raise ValueError("map_asset must be MapXX/MapXX.xMap")
        if map_source.parent.name.casefold() != asset.parts[0].casefold() or \
                map_source.name.casefold() != asset.parts[1].casefold():
            raise ValueError("selected .xMap does not match project map_asset")
    output.parent.mkdir(parents=True, exist_ok=True)
    working = Path(tempfile.mkdtemp(prefix=f".{output.name}.building-", dir=output.parent))
    try:
        if working.resolve().parent != output.parent:
            raise RuntimeError("temporary mod folder escaped the output parent")
        if changes or clones or removed or scales:
            destination = working / "assets" / Path(*asset.parts)
            export_patch(map_source, destination,
                         {int(key): tuple(value) for key, value in changes.items()},
                         [(clone["source_index"], tuple(clone["transform"])) for clone in clones],
                          removed, scales)
        if textures or scales:
            source_res = map_source.with_suffix(".xRes")
            if not source_res.is_file():
                raise ValueError("the companion .xRes is needed for texture and model edits")
            destination = working / "assets" / Path(*asset.parts).with_suffix(".xRes")
            export_resource_overrides(source_res, destination,
                                      {name: Path(path) for name, path in textures.items()},
                                      scales, project["res_sha256"])
        for filename, edit in project.get("bvm_edits", {}).items():
            source_bvm = Path(edit["source_path"])
            destination = working / "assets" / "Mission" / project["mission"] / filename
            export_strings(source_bvm, destination,
                           {int(offset): value for offset, value in edit.get("strings", {}).items()},
                           edit["source_sha256"],
                           {int(offset): bytes.fromhex(value) for offset, value in
                            edit.get("operands", {}).items()},
                           {int(offset): bytes.fromhex(value) for offset, value in
                            edit.get("insertions", {}).items()},
                           {int(offset) for offset in edit.get("removals", [])})
        for filename, edit in project.get("xpath_edits", {}).items():
            destination = working / "assets" / "Mission" / project["mission"] / filename
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(move_points(
                Path(edit["source_path"]),
                {int(index): tuple(position) for index, position in edit.get("points", {}).items()},
                edit["source_sha256"],
                {tuple(map(int, key.split(":"))): target for key, target in
                 edit.get("links", {}).items()}))
        if project["spawns"] or project.get("script", "").strip():
            script = working / "scripts" / "mission.cfg"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(compile_script(project), encoding="utf-8")
        for index, action in enumerate(project.get("menu_actions", [])):
            script = working / "scripts" / "menu" / f"action{index}.cfg"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(f"requiremission {project['mission']}\n" +
                              action["script"].rstrip() + "\n", encoding="utf-8")
        manifest = {"format": "edf2027-mod-v1", "id": mod_id,
                    "name": project["name"], "version": "1.0", "requires": [],
                    "target_mission": project["mission"]}
        if project.get("menu_actions"):
            manifest["menu_actions"] = [
                {"label": action["label"], "script": f"action{index}.cfg"}
                for index, action in enumerate(project["menu_actions"])]
        (working / "mod.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        if output.exists():
            raise ValueError("mod output folder already exists")
        working.rename(output)
    except BaseException:
        if working.exists():
            if working.resolve().parent != output.parent:
                raise RuntimeError("temporary mod folder escaped the output parent")
            shutil.rmtree(working)
        raise
    return output


def _relative_asset(path: Path, root: Path) -> Path:
    relative = path.relative_to(root)
    parts = PurePosixPath(relative.as_posix()).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Unsafe asset path: {path}")
    if relative.name.lower() == "default.xex":
        raise ValueError("Mods cannot replace default.xex")
    return relative


def stage_assets(game_root: Path, mod_root: Path, output: Path) -> tuple[int, int]:
    """Stage a mod pack, or a legacy asset-only folder, into a new game tree."""
    game_root, mod_root, output = (p.resolve() for p in (game_root, mod_root, output))
    if (mod_root / "mod.json").is_file():
        from mod_manager import read_mod, stage_mods
        originals, overrides, _ = stage_mods(game_root, [read_mod(mod_root)], output)
        return originals, overrides
    if not (game_root / "default.xex").is_file():
        raise ValueError("Game root must contain default.xex")
    if output.exists():
        raise ValueError("Output already exists; choose a fresh folder")
    if output == game_root or game_root in output.parents or output in game_root.parents:
        raise ValueError("Output must be outside the original game folder")
    if output == mod_root or mod_root in output.parents or output in mod_root.parents:
        raise ValueError("Output must be outside the mod folder")
    assets = mod_root / "assets"
    overrides: dict[str, Path] = {}
    if assets.exists():
        for source in assets.rglob("*"):
            if source.is_symlink():
                raise ValueError(f"Symlink in assets: {source}")
            if source.is_file():
                relative = _relative_asset(source, assets)
                key = relative.as_posix().casefold()
                if key in overrides:
                    raise ValueError(f"Duplicate asset path ignoring case: {relative}")
                overrides[key] = source
    output.mkdir(parents=True)
    original_files = copied = 0
    try:
        for source in game_root.rglob("*"):
            if source.is_symlink():
                raise ValueError(f"Symlink in game folder: {source}")
            if not source.is_file():
                continue
            relative = source.relative_to(game_root)
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            override = overrides.pop(relative.as_posix().casefold(), None)
            if override:
                shutil.copy2(override, target)
                copied += 1
            else:
                shutil.copy2(source, target)
                original_files += 1
        for key, source in overrides.items():
            relative = _relative_asset(source, assets)
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied += 1
    except Exception:
        # Preserve the partial folder for inspection; never touch the original tree.
        raise
    return original_files, copied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("export", help="Compile a project JSON to a console .cfg")
    export.add_argument("project", type=Path)
    export.add_argument("output", type=Path)
    build = sub.add_parser("build", help="Compile a project JSON into a new mod pack")
    build.add_argument("project", type=Path)
    build.add_argument("output", type=Path)
    build.add_argument("mod_id")
    build.add_argument("--map-source", type=Path,
                       help="original .xMap file; defaults to map_source_path in the project")
    stage = sub.add_parser("stage", help="Make a fresh game folder with mod asset overrides")
    stage.add_argument("game_root", type=Path)
    stage.add_argument("mod_root", type=Path)
    stage.add_argument("output", type=Path)
    launch = sub.add_parser("launch", help="Run EDF2027 with a staged folder and project script")
    launch.add_argument("executable", type=Path)
    launch.add_argument("game_root", type=Path)
    launch.add_argument("mod_root", type=Path)
    launch.add_argument("output", type=Path)
    launch.add_argument("project", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            export_script(args.project, args.output)
            print(args.output)
        elif args.command == "build":
            project = load_project(args.project)
            source = args.map_source
            if source is None and project.get("map_source_path"):
                source = Path(project["map_source_path"])
                if not source.is_absolute():
                    source = args.project.parent / source
            print(build_project_mod(project, args.output, args.mod_id, source))
        elif args.command == "stage":
            original_files, copied = stage_assets(args.game_root, args.mod_root, args.output)
            print(f"Staged {original_files} original files and {copied} overrides in {args.output}")
        else:
            if not args.executable.is_file():
                raise ValueError("EDF2027 executable does not exist")
            script = args.output.parent / (args.output.name + ".cfg")
            export_script(args.project, script)
            stage_assets(args.game_root, args.mod_root, args.output)
            launch_game(args.executable, {"game_data_root": args.output, "edf_exec_mission": script})
            print(f"Launched with {args.output}")
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"map_mod: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
