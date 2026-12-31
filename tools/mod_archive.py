"""Install a validated EDF2027 mod ZIP into a mods folder."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
import zipfile

from mod_manager import MOD_ID, Mod, read_mod


MAX_FILES = 10000
MAX_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024
INVALID_WINDOWS_CHARS = '<>:"\\|?*'


def _entry_parts(info: zipfile.ZipInfo) -> tuple[str, ...]:
    name = info.filename[:-1] if info.is_dir() else info.filename
    parts = tuple(name.split("/"))
    if not parts or any(not part or part in (".", "..") or
                        any(char in INVALID_WINDOWS_CHARS or ord(char) < 32 for char in part) or
                        part.endswith((".", " ")) for part in parts):
        raise ValueError(f"unsafe ZIP path: {info.filename}")
    for part in parts:
        if part.split(".")[0].casefold() in ("con", "prn", "aux", "nul", *
                                            (f"com{i}" for i in range(1, 10)),
                                            *(f"lpt{i}" for i in range(1, 10))):
            raise ValueError(f"Windows reserved ZIP path: {info.filename}")
    mode = info.external_attr >> 16
    if stat.S_IFMT(mode) == stat.S_IFLNK:
        raise ValueError(f"symlink in mod ZIP: {info.filename}")
    return parts


def install_mod_archive(archive: Path, mods_folder: Path) -> Mod:
    """Accept a root or single-wrapper mod ZIP and publish it by manifest ID."""
    archive, mods_folder = Path(archive), Path(mods_folder)
    try:
        with zipfile.ZipFile(archive) as bundle:
            infos = bundle.infolist()
            if not infos or len(infos) > MAX_FILES:
                raise ValueError("mod ZIP is empty or has too many entries")
            mapped = [(info, _entry_parts(info)) for info in infos]
            manifests = [(info, parts) for info, parts in mapped if not info.is_dir() and
                         parts[-1] == "mod.json" and len(parts) <= 2]
            if len(manifests) != 1:
                raise ValueError("mod ZIP needs exactly one root or single-folder mod.json")
            manifest, manifest_parts = manifests[0]
            if manifest.file_size > 1024 * 1024:
                raise ValueError("mod.json in ZIP is too large")
            prefix = manifest_parts[:-1]
            relative_entries = []
            seen = set()
            total = 0
            for info, parts in mapped:
                if info.is_dir() and parts == prefix:
                    continue
                if parts[:len(prefix)] != prefix or len(parts) <= len(prefix):
                    raise ValueError("mod ZIP has files outside its mod folder")
                relative = parts[len(prefix):]
                key = "/".join(relative).casefold()
                if key in seen:
                    raise ValueError(f"duplicate ZIP path ignoring case: {info.filename}")
                seen.add(key)
                if info.file_size < 0:
                    raise ValueError("mod ZIP has an invalid entry size")
                total += info.file_size
                if total > MAX_UNPACKED_BYTES:
                    raise ValueError("mod ZIP exceeds the 2 GiB unpacked size limit")
                relative_entries.append((info, relative))
            manifest_data = json.loads(bundle.read(manifest).decode("utf-8"))
            if not isinstance(manifest_data, dict):
                raise ValueError("mod ZIP manifest must be an object")
            mod_id = manifest_data.get("id")
            if not isinstance(mod_id, str) or not MOD_ID.fullmatch(mod_id):
                raise ValueError("mod ZIP has an invalid manifest ID")
            destination = mods_folder / mod_id
            if destination.exists():
                raise ValueError(f"mod {mod_id} is already installed")
            mods_folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".edf2027-import-", dir=mods_folder) as temporary:
                root = Path(temporary)
                copied = 0
                for info, relative in relative_entries:
                    target = root.joinpath(*relative)
                    if info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(info) as source, target.open("wb") as output:
                        while chunk := source.read(1024 * 1024):
                            copied += len(chunk)
                            if copied > MAX_UNPACKED_BYTES:
                                raise ValueError("mod ZIP exceeds the 2 GiB unpacked size limit")
                            output.write(chunk)
                mod = read_mod(root)
                if mod.id != mod_id:
                    raise ValueError("mod manifest changed during extraction")
                if destination.exists():
                    raise ValueError(f"mod {mod_id} is already installed")
                os.rename(root, destination)
            return read_mod(destination)
    except (zipfile.BadZipFile, UnicodeError, RuntimeError) as error:
        raise ValueError(f"invalid mod ZIP: {error}") from error


def export_mod_archive(mod: Mod, archive: Path) -> Path:
    """Write an importable wrapped mod ZIP, publishing it only after completion."""
    source = read_mod(mod.root)
    if source.id != mod.id:
        raise ValueError("mod ID changed since the loader scanned it")
    archive = Path(archive)
    root = source.root
    if archive.resolve().is_relative_to(root):
        raise ValueError("save the ZIP outside the mod's own folder")
    files = []
    seen = set()
    total = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlink in mod pack: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        _entry_parts(zipfile.ZipInfo(f"{source.id}/{relative}"))
        key = relative.casefold()
        if key in seen:
            raise ValueError(f"duplicate mod path ignoring case: {relative}")
        seen.add(key)
        total += path.stat().st_size
        if len(seen) > MAX_FILES or total > MAX_UNPACKED_BYTES:
            raise ValueError("mod exceeds the ZIP entry or 2 GiB unpacked size limit")
        files.append((path, f"{source.id}/{relative}"))
    if not files or "mod.json" not in seen:
        raise ValueError("mod pack has no mod.json")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".edf2027-export-", dir=archive.parent) as temporary:
        pending = Path(temporary) / "pack.zip"
        with zipfile.ZipFile(pending, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as bundle:
            for path, name in files:
                bundle.write(path, name)
        os.replace(pending, archive)
    return archive
