"""Inspect and edit EDF 2017 mission BVM strings and bytecode."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re
import struct

from sgsl import decode, encode_literals


@dataclass(frozen=True)
class BvmString:
    offset: int
    raw: bytes
    text: str


@dataclass(frozen=True)
class BvmInstruction:
    offset: int  # decoded file offset of the opcode
    section: str
    address: int  # offset relative to this section's first instruction
    opcode: int
    mnemonic: str
    operand: bytes


@dataclass(frozen=True)
class BvmFunction:
    name: str
    address: int  # main-code relative address


_SIMPLE = {
    0x01: ("cvtstore", 1), 0x02: ("pop", 0), 0x03: ("pushtop", 0),
    0x04: ("add", 1), 0x05: ("sub", 1), 0x06: ("mult", 1),
    0x07: ("div", 1), 0x08: ("mod", 1), 0x09: ("neg", 1),
    0x0A: ("inc", 1), 0x0B: ("dec", 1),
    0x0C: ("sar", 0), 0x0D: ("sll", 0), 0x0E: ("and", 0),
    0x0F: ("or", 0), 0x10: ("xor", 0), 0x11: ("not", 0),
    0x12: ("ftoi", 0), 0x13: ("itof", 0),
    0x1D: ("testnand", 1), 0x1E: ("testor", 1), 0x1F: ("testz", 1),
    0x20: ("testg", 1), 0x21: ("testge", 1), 0x22: ("teste", 1),
    0x23: ("testne", 1), 0x24: ("testle", 1), 0x25: ("testl", 1),
    0x2A: ("ret", 0), 0x30: ("exit", 0),
    0x31: ("printnum", 1), 0x32: ("printstr", 0), 0x33: ("push_one", 0),
    0x36: ("store", 0),
}
_SIZED = {
    0x14: "loadabs", 0x15: "push", 0x16: "storeabs",
    0x17: "loadrel", 0x18: "pushrel", 0x19: "storerel",
    0x1A: "pushstr", 0x1B: "addrel", 0x1C: "subrel",
    0x26: "jmpf", 0x27: "jmpt", 0x28: "jmp", 0x29: "call",
    0x2B: "cuscall", 0x2C: "cuscall0", 0x2D: "cuscall1",
    0x2E: "cuscall2", 0x2F: "cuscall3",
    0x34: "jmpne", 0x35: "jmpe",
}
_OPCODES = dict(_SIMPLE)
for _base, _name in _SIZED.items():
    for _prefix, _size in ((0x00, 0), (0x40, 1), (0x80, 2), (0xC0, 4)):
        _OPCODES[_base | _prefix] = (_name, _size)


def assemble_code(script: str) -> bytes:
    """Assemble BVM mnemonics, local labels, hex operands and typed push values.

    Hex remains the default operand syntax. A push operand ending in `i` is a
    signed decimal integer; one with a decimal point ending in `f` is Float32. Branches may
    target `@label` within this insertion block.
    """
    simple = {name: (opcode, width) for opcode, (name, width) in _SIMPLE.items()}
    sized = {name: opcode for opcode, name in _SIZED.items()}
    branches = {"jmpf", "jmpt", "jmp", "call", "jmpne", "jmpe"}
    lines: list[tuple[int, bytes, str | None]] = []
    labels: dict[str, int] = {}
    uncommented = "\n".join(line.split("//", 1)[0] for line in script.splitlines())
    for line in uncommented.replace(";", "\n").splitlines():
        line = line.strip()
        while match := re.match(r"^([A-Za-z_][A-Za-z_0-9]*):\s*", line):
            label = match.group(1).lower()
            if label in labels:
                raise ValueError(f"duplicate BVM label {label}")
            labels[label] = len(lines)
            line = line[match.end():]
        if not line:
            continue
        parts = line.split(None, 1)
        name, raw = parts[0].lower(), (parts[1] if len(parts) > 1 else "").strip()
        target = None
        if raw.startswith("@"):
            if name not in branches or not re.fullmatch(r"@[A-Za-z_][A-Za-z_0-9]*", raw):
                raise ValueError(f"{name} cannot use label operand {raw}")
            target = raw[1:].lower()
            operand = b"\0"  # promote the relative branch if one byte is too short
        elif name == "push" and re.fullmatch(r"[+-]?[0-9]+i", raw):
            value = int(raw[:-1])
            width = next((size for size in (1, 2, 4)
                          if -(1 << (size * 8 - 1)) <= value < (1 << (size * 8 - 1))), None)
            if width is None:
                raise ValueError("push decimal value exceeds 32 bits")
            operand = value.to_bytes(width, "little", signed=True)
        elif name == "push" and re.fullmatch(r"[+-]?(?:[0-9]+\.[0-9]*|\.[0-9]+)f", raw):
            value = float(raw[:-1])
            if not math.isfinite(value):
                raise ValueError("push float must be finite")
            try:
                operand = struct.pack("<f", value)
            except OverflowError as error:
                raise ValueError("push float exceeds Float32 range") from error
        else:
            try:
                operand = bytes.fromhex(raw.removeprefix("0x"))
            except ValueError as error:
                raise ValueError(f"{name} needs a hex operand") from error
        if name in simple:
            opcode, width = simple[name]
            if len(operand) != width:
                raise ValueError(f"{name} needs {width} operand bytes")
        elif name in sized:
            width = len(operand)
            if width not in (0, 1, 2, 4):
                raise ValueError(f"{name} needs 0, 1, 2 or 4 operand bytes")
            opcode = sized[name] | {0: 0, 1: 0x40, 2: 0x80, 4: 0xc0}[width]
        else:
            raise ValueError(f"unknown BVM mnemonic {name}")
        lines.append((opcode, operand, target))
    if not lines:
        raise ValueError("BVM assembly is empty")
    for target in (target for _, _, target in lines if target is not None):
        if target not in labels or labels[target] >= len(lines):
            raise ValueError(f"BVM label @{target} has no instruction")

    widths = [len(operand) for _, operand, _ in lines]
    for _ in range(len(lines) * 2 + 1):
        positions = []
        cursor = 0
        for width in widths:
            positions.append(cursor)
            cursor += 1 + width
        grown = False
        for index, (_, _, target) in enumerate(lines):
            if target is None:
                continue
            delta = positions[labels[target]] - positions[index]
            width = widths[index]
            if -(1 << (width * 8 - 1)) <= delta < (1 << (width * 8 - 1)):
                continue
            larger = next((size for size in (2, 4) if size > width and
                           -(1 << (size * 8 - 1)) <= delta < (1 << (size * 8 - 1))), None)
            if larger is None:
                raise ValueError("BVM label displacement exceeds 32 bits")
            widths[index] = larger
            grown = True
        if not grown:
            break
    else:
        raise ValueError("BVM label relocation did not converge")

    output = bytearray()
    for index, (opcode, operand, target) in enumerate(lines):
        if target is not None:
            width = widths[index]
            delta = positions[labels[target]] - positions[index]
            opcode = (opcode & 0x3f) | {1: 0x40, 2: 0x80, 4: 0xc0}[width]
            operand = delta.to_bytes(width, "little", signed=True)
        output.append(opcode)
        output.extend(operand)
    return bytes(output)


def code_text(raw: bytes) -> str:
    """Show an inserted bytecode block in the editable mnemonic format."""
    lines = []
    at = 0
    while at < len(raw):
        opcode = raw[at]
        if opcode not in _OPCODES:
            raise ValueError(f"unknown BVM opcode {opcode:#x}")
        name, width = _OPCODES[opcode]
        if at + 1 + width > len(raw):
            raise ValueError("truncated BVM code")
        operand = raw[at + 1:at + 1 + width]
        lines.append(name + (" " + operand.hex() if operand else ""))
        at += 1 + width
    return "; ".join(lines)


def _regions(data: bytes) -> tuple[int, int, int]:
    if len(data) < 0x50 or data[:4] != b" MVB":
        raise ValueError("unsupported EDF 2017 BVM header")
    constructor, main, text = struct.unpack_from(">III", data, 0x30)
    if not 0x50 <= constructor <= main < text <= len(data):
        raise ValueError("BVM code region bounds are invalid")
    return constructor, main, text


def instructions(data: bytes, section: str = "main") -> list[BvmInstruction]:
    constructor, main, text = _regions(data)
    if section == "main":
        start, end = main, text
    elif section == "constructor":
        start, end = constructor, main
    else:
        raise ValueError("BVM section must be main or constructor")
    found = []
    cursor = start
    while cursor < end:
        opcode = data[cursor]
        if opcode not in _OPCODES:
            raise ValueError(f"unknown BVM opcode {opcode:#x} at {cursor:#x}")
        mnemonic, size = _OPCODES[opcode]
        if cursor + 1 + size > end:
            raise ValueError(f"truncated BVM operand at {cursor:#x}")
        found.append(BvmInstruction(cursor, section, cursor - start, opcode, mnemonic,
                                    data[cursor + 1:cursor + 1 + size]))
        cursor += 1 + size
    return found


def functions(data: bytes) -> list[BvmFunction]:
    _, main, _ = _regions(data)
    count, table = struct.unpack_from(">II", data, 0x20)
    if count > 10000 or table < 0x50 or table + count * 16 > main:
        raise ValueError("BVM function table bounds are invalid")
    code_addresses = {item.address for item in instructions(data)}
    found = []
    for index in range(count):
        address, name_offset = struct.unpack_from(">II", data, table + index * 16)
        if address not in code_addresses:
            raise ValueError(f"BVM function {index} does not start at an instruction")
        if not 0 <= name_offset < len(data):
            raise ValueError(f"BVM function {index} name is out of range")
        end = data.find(b"\0", name_offset)
        if end < 0:
            raise ValueError(f"BVM function {index} name is unterminated")
        found.append(BvmFunction(data[name_offset:end].decode("cp932", errors="replace"), address))
    return found


def replace_operands(data: bytes, replacements: dict[int, bytes]) -> bytes:
    available = {item.offset: item for section in ("constructor", "main")
                 for item in instructions(data, section)}
    patched = bytearray(data)
    for offset, operand in replacements.items():
        item = available.get(offset) if type(offset) is int else None
        if item is None:
            raise ValueError(f"BVM instruction offset {offset!r} does not exist")
        if not isinstance(operand, bytes) or len(operand) != len(item.operand) or not operand:
            raise ValueError(f"BVM instruction at {offset:#x} needs {len(item.operand)} operand bytes")
        patched[offset + 1:offset + 1 + len(operand)] = operand
    return bytes(patched)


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
                   expected_sha256: str | None = None,
                   operand_replacements: dict[int, bytes] | None = None,
                   insertions: dict[int, bytes] | None = None,
                   removals: set[int] | None = None) -> None:
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output:
        raise ValueError("cannot overwrite the original BVM")
    compressed = source.read_bytes()
    if expected_sha256 and hashlib.sha256(compressed).hexdigest() != expected_sha256:
        raise ValueError("the source BVM changed since it was opened")
    patched = replace_strings(decode(compressed), replacements)
    if operand_replacements:
        patched = replace_operands(patched, operand_replacements)
    if insertions or removals:
        from bvm_reflow import rewrite_code
        patched = rewrite_code(patched, insertions, removals)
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
    parser.add_argument("--code", choices=("main", "constructor", "all"),
                        help="list decoded instructions instead of strings")
    args = parser.parse_args()
    data = decode(args.source.read_bytes())
    if args.code:
        labels = {item.address: item.name for item in functions(data)}
        sections = ("constructor", "main") if args.code == "all" else (args.code,)
        for section in sections:
            for item in instructions(data, section):
                label = labels.get(item.address, "") if section == "main" else ""
                print(f"{item.offset:08x}  {section[:1]}:{item.address:05x}  "
                      f"{item.mnemonic:11} {item.operand.hex():8}  {label}")
    else:
        for item in strings(data):
            print(f"{item.offset:08x}  {len(item.raw):4d}  {item.text}")


if __name__ == "__main__":
    main()
