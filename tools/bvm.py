"""Inspect and patch same-length strings in EDF 2017 mission BVM files."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
from pathlib import Path
import struct

from sgsl import decode, encode_literals


@dataclass(frozen=True)
class BvmString:
    offset: int
    raw: bytes
    text: str


def strings(data: bytes) -> list[BvmString]:
    """Read the null-terminated CP932 string region of a decoded EDF3 BVM."""
    if len(data) < 0x50 or data[:4] != b" MVB":
        raise ValueError("unsupported EDF 2017 BVM header")
    start, end = struct.unpack_from(">I", data, 0x38)[0], struct.unpack_from(">I", data, 0x44)[0]
    if not 0x50 <= start < end <= len(data):
        raise ValueError("BVM string table bounds are invalid")
    found: list[BvmString] = []
    cursor = start
    while cursor < end:
        if data[cursor:end] == b"\xba" * (end - cursor):
            break
        finish = data.find(b"\0", cursor, end)
        if finish < 0:
            raise ValueError("BVM string table has an unterminated entry")
        raw = data[cursor:finish]
        if raw:
            found.append(BvmString(cursor, raw, raw.decode("cp932", errors="replace")))
        cursor = finish + 1
    if not found:
        raise ValueError("BVM string table is empty")
    return found


def replace_strings(data: bytes, replacements: dict[int, str]) -> bytes:
    """Only write bytes inside existing string slots; all pointers remain valid."""
    entries = {item.offset: item for item in strings(data)}
    patched = bytearray(data)
    for offset, text in replacements.items():
        if type(offset) is not int or offset not in entries:
            raise ValueError(f"BVM string offset {offset!r} does not exist")
        if not isinstance(text, str) or not text or "\0" in text:
            raise ValueError(f"BVM string at {offset:#x} needs nonempty text without NUL")
        raw = text.encode("cp932")
        entry = entries[offset]
        if len(raw) != len(entry.raw):
            raise ValueError(f"BVM string at {offset:#x} needs exactly {len(entry.raw)} encoded bytes")
        patched[offset:offset + len(raw)] = raw
    return bytes(patched)


def export_strings(source: Path, output: Path, replacements: dict[int, str],
                   expected_sha256: str | None = None) -> None:
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output:
        raise ValueError("cannot overwrite the original BVM")
    compressed = source.read_bytes()
    if expected_sha256 and hashlib.sha256(compressed).hexdigest() != expected_sha256:
        raise ValueError("the source BVM changed since it was opened")
    patched = replace_strings(decode(compressed), replacements)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".tmp" + output.suffix)
    try:
        temporary.write_bytes(encode_literals(patched))
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    for item in strings(decode(args.source.read_bytes())):
        print(f"{item.offset:08x}  {len(item.raw):4d}  {item.text}")


if __name__ == "__main__":
    main()
