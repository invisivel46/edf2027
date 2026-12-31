"""Rewrite BVM main code and relocate code and file references."""

from __future__ import annotations

from dataclasses import dataclass
import struct

from bvm import _OPCODES, _regions, functions, instructions, strings


BRANCHES = {"jmpf", "jmpt", "jmp", "call", "jmpne", "jmpe"}
WIDTHS = (0, 1, 2, 4)


@dataclass
class _Code:
    opcode: int
    mnemonic: str
    operand: bytes
    old_address: int | None
    target: int | None = None


def _parse_code(raw: bytes) -> list[_Code]:
    found = []
    at = 0
    while at < len(raw):
        opcode = raw[at]
        if opcode not in _OPCODES:
            raise ValueError(f"unknown inserted BVM opcode {opcode:#x} at {at:#x}")
        mnemonic, width = _OPCODES[opcode]
        if at + 1 + width > len(raw):
            raise ValueError("truncated inserted BVM instruction")
        found.append(_Code(opcode, mnemonic, raw[at + 1:at + 1 + width], None))
        at += 1 + width
    if not found:
        raise ValueError("inserted BVM code is empty")
    return found


def _positions(code: list[_Code]) -> list[int]:
    found = []
    position = 0
    for item in code:
        found.append(position)
        position += 1 + len(item.operand)
    return found


def _fits(delta: int, width: int) -> bool:
    return delta == 0 if width == 0 else -(1 << (width * 8 - 1)) <= delta < (1 << (width * 8 - 1))


def rewrite_code(data: bytes, insertions: dict[int, bytes] | None = None,
                 removals: set[int] | None = None) -> bytes:
    """Edit original decoded-file offsets, with branches entering inserted code.

    A branch operand is a signed little-endian displacement from its opcode.
    An existing branch/function aimed at an insertion point enters the new
    instructions. Inserted branch operands use the pre-relocation layout.
    Branch widths are promoted when displacement changes exceed their range.
    A referenced instruction can be removed only when insertion at that same
    offset replaces its entrypoint. This prevents dangling control flow.
    """
    insertions, removals = insertions or {}, removals or set()
    if not insertions and not removals:
        return data
    _, main, text = _regions(data)
    original = instructions(data)
    old_by_offset = {item.offset: item for item in original}
    if len(insertions) > 1000:
        raise ValueError("too many BVM insertion points")
    for offset, raw in insertions.items():
        if type(offset) is not int or offset not in old_by_offset:
            raise ValueError(f"BVM insertion offset {offset!r} is not a main instruction")
        if not isinstance(raw, bytes) or len(raw) > 65536:
            raise ValueError("BVM insertion needs up to 65536 bytecode bytes")
    if not isinstance(removals, set) or len(removals) > 10000 or any(
            type(offset) is not int or offset not in old_by_offset for offset in removals):
        raise ValueError("BVM removals must name main instruction offsets")
    if original[-1].offset in removals and original[-1].offset not in insertions:
        raise ValueError("last BVM instruction needs a replacement before removal")

    code: list[_Code] = []
    entry: dict[int, int] = {}
    for item in original:
        if item.offset in insertions:
            entry[item.address] = len(code)
            code.extend(_parse_code(insertions[item.offset]))
        elif item.offset not in removals:
            entry[item.address] = len(code)
        if item.offset not in removals:
            code.append(_Code(item.opcode, item.mnemonic, item.operand, item.address))
    if not code:
        raise ValueError("BVM main code cannot be empty")

    initial = _positions(code)
    initial_to_index = {address: index for index, address in enumerate(initial)}
    for index, item in enumerate(code):
        if item.mnemonic not in BRANCHES:
            continue
        delta = int.from_bytes(item.operand, "little", signed=True)
        if item.old_address is not None:
            item.target = entry.get(item.old_address + delta)
        else:
            item.target = initial_to_index.get(initial[index] + delta)
        if item.target is None:
            raise ValueError(f"BVM {item.mnemonic} at code address {initial[index]:#x} has no instruction target; insert a replacement before removing it")

    # Widen only. Each branch can grow at most three times; the layout stabilizes.
    for _ in range(len(code) * 3 + 1):
        positions = _positions(code)
        grown = False
        for index, item in enumerate(code):
            if item.target is None:
                continue
            delta = positions[item.target] - positions[index]
            width = len(item.operand)
            if _fits(delta, width):
                continue
            larger = next((size for size in WIDTHS if size > width and _fits(delta, size)), None)
            if larger is None:
                raise ValueError("BVM branch displacement exceeds 32 bits")
            item.operand = bytes(larger)
            grown = True
        if not grown:
            break
    else:
        raise ValueError("BVM branch relocation did not converge")

    positions = _positions(code)
    output = bytearray()
    for index, item in enumerate(code):
        if item.target is None:
            output.append(item.opcode)
            output.extend(item.operand)
        else:
            width = len(item.operand)
            opcode = (item.opcode & 0x3f) | {0: 0, 1: 0x40, 2: 0x80, 4: 0xc0}[width]
            delta = positions[item.target] - positions[index]
            output.append(opcode)
            output.extend(delta.to_bytes(width, "little", signed=True) if width else b"")

    shift = len(output) - (text - main)
    text_end, names_end, file_end = (struct.unpack_from(">I", data, offset)[0]
                                     for offset in (0x3c, 0x44, 0x4c))
    if not text < text_end <= names_end <= file_end == len(data):
        raise ValueError("unsupported BVM post-code layout")
    patched = bytearray(data[:main] + output + data[text:])
    for offset in (0x38, 0x3c, 0x44, 0x4c):
        struct.pack_into(">I", patched, offset, struct.unpack_from(">I", data, offset)[0] + shift)

    count, table = struct.unpack_from(">II", data, 0x20)
    if count > 10000 or table < 0x50 or table + count * 16 > main:
        raise ValueError("BVM function table bounds are invalid")
    for row in range(count):
        at = table + 16 * row
        address, name, region_end, unused = struct.unpack_from(">IIII", data, at)
        if address not in entry or not text <= name < text_end or region_end != text_end or unused:
            raise ValueError("unsupported BVM function entry layout or removed function entrypoint")
        struct.pack_into(">IIII", patched, at, positions[entry[address]],
                         name + shift, region_end + shift, 0)

    # Parse all sections again before a caller can write the result to disk.
    instructions(patched, "constructor")
    instructions(patched)
    functions(patched)
    strings(patched)
    return bytes(patched)


def insert_code(data: bytes, insertions: dict[int, bytes]) -> bytes:
    """Compatibility entrypoint for insertion-only callers."""
    return rewrite_code(data, insertions)
