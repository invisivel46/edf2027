"""Export same-layout DDS replacements into an EDF2017 map .xRes archive."""

from __future__ import annotations

import hashlib
from pathlib import Path

from dxm import dds_header, dxb_entries
from sgsl import decode, encode_literals


def texture_member(data: bytes, name: str) -> bytes:
    matches = [entry for entry in dxb_entries(data)
               if entry.kind.casefold() == "texture" and entry.name.casefold() == name.casefold()]
    if len(matches) != 1:
        raise ValueError(f"texture {name!r} is missing or ambiguous")
    entry = matches[0]
    return data[entry.offset:entry.offset + entry.size]


def replace_textures(data: bytes, replacements: dict[str, bytes]) -> bytes:
    """Patch DDS payloads in place so every DXB offset and member size stays valid."""
    entries = {entry.name.casefold(): entry for entry in dxb_entries(data)
               if entry.kind.casefold() == "texture"}
    if len(entries) != sum(entry.kind.casefold() == "texture" for entry in dxb_entries(data)):
        raise ValueError("duplicate texture names in DXB archive")
    patched = bytearray(data)
    seen = set()
    for name, replacement in replacements.items():
        key = name.casefold()
        if key in seen:
            raise ValueError(f"duplicate texture replacement: {name}")
        seen.add(key)
        entry = entries.get(key)
        if entry is None:
            raise ValueError(f"texture {name!r} is not in this archive")
        original = data[entry.offset:entry.offset + entry.size]
        if len(replacement) != entry.size or dds_header(replacement) != dds_header(original):
            raise ValueError(f"{entry.name}: DDS size or header differs from the original")
        patched[entry.offset:entry.offset + entry.size] = replacement
    return bytes(patched)


def export_texture_overrides(source: Path, output: Path, replacements: dict[str, Path],
                             expected_sha256: str | None = None) -> None:
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output:
        raise ValueError("cannot overwrite the original .xRes")
    compressed = source.read_bytes()
    if expected_sha256 and hashlib.sha256(compressed).hexdigest() != expected_sha256:
        raise ValueError("the source .xRes changed since this project was saved")
    assets = {name: Path(path).read_bytes() for name, path in replacements.items()}
    patched = replace_textures(decode(compressed), assets)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".tmp" + output.suffix)
    try:
        temporary.write_bytes(encode_literals(patched))
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def extract_texture(source: Path, name: str, output: Path) -> None:
    output = Path(output)
    if output.exists():
        raise ValueError("texture output already exists")
    member = texture_member(decode(Path(source).read_bytes()), name)
    dds_header(member)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(member)
