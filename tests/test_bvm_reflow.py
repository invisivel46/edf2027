import hashlib
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from bvm import assemble_code, code_text, functions, instructions, strings
from bvm_reflow import insert_code, rewrite_code
from map_mod import build_project_mod, validate_project
from sgsl import decode, encode_literals


def code_bvm(code: bytes) -> bytes:
    main = 0x60
    text = main + len(code)
    names = b"Map01\0main\0"
    data = bytearray(main) + code + names + b"\xba\xba"
    data[:4] = b" MVB"
    struct.pack_into(">II", data, 0x20, 1, 0x50)
    struct.pack_into(">III", data, 0x30, main, main, text)
    struct.pack_into(">I", data, 0x3c, text + len(names))
    struct.pack_into(">I", data, 0x44, len(data))
    struct.pack_into(">I", data, 0x4c, len(data))
    struct.pack_into(">IIII", data, 0x50, 0, text + 6, text + len(names), 0)
    return bytes(data)


def test_assembler_roundtrip_and_invalid_operand():
    raw = assemble_code("push 0000803f; push_one; pop; ret")
    assert code_text(raw) == "push 0000803f; push_one; pop; ret"
    with pytest.raises(ValueError, match="needs 1 operand bytes"):
        assemble_code("cvtstore")
    with pytest.raises(ValueError, match="unknown BVM mnemonic"):
        assemble_code("no_such_instruction")


def test_assembler_local_labels_and_typed_constants():
    raw = assemble_code("start: push 42i; push -2i; push 3.5f; jmp @start")
    code = instructions(code_bvm(raw))
    assert [item.mnemonic for item in code] == ["push", "push", "push", "jmp"]
    assert [item.operand for item in code[:3]] == [b"\x2a", b"\xfe", struct.pack("<f", 3.5)]
    assert code[-1].address + int.from_bytes(code[-1].operand, "little", signed=True) == 0
    assert assemble_code("push 3f") == b"\x55\x3f"  # legacy hex stays hex
    assert assemble_code("push_one // explanation; ignored\npop") == b"\x33\x02"
    with pytest.raises(ValueError, match="duplicate BVM label"):
        assemble_code("loop: pop; loop: ret")
    with pytest.raises(ValueError, match="has no instruction"):
        assemble_code("jmp @missing; ret")
    with pytest.raises(ValueError, match="cannot use label"):
        assemble_code("push @start; start: ret")


def test_assembler_widens_long_label_branch_and_rewriter_keeps_local_target():
    source = "jmp @end; " + "push_one; " * 130 + "end: ret"
    raw = assemble_code(source)
    code = instructions(code_bvm(raw))
    assert code[0].opcode == 0xa8
    assert code[0].address + int.from_bytes(code[0].operand, "little", signed=True) == code[-1].address
    inserted = rewrite_code(code_bvm(b"\x33\x2a"), {0x60: raw})
    updated = instructions(inserted)
    assert updated[0].address + int.from_bytes(updated[0].operand, "little", signed=True) == updated[131].address
    assert updated[131].mnemonic == "ret"


def test_insertion_promotes_branch_and_moves_table_pointers():
    original = code_bvm(bytes((0x68, 122)) + b"\x33" * 120 + b"\x2a")
    before = instructions(original)
    at = before[61].offset
    patched = insert_code(original, {at: b"\x33" * 20})
    after = instructions(patched)
    assert len(after) == len(before) + 20
    assert after[0].opcode == 0xa8  # 1-byte jmp promoted to 2-byte jmp
    assert after[0].address + int.from_bytes(after[0].operand, "little", signed=True) == after[-1].address
    assert after[-1].mnemonic == "ret"
    assert len(patched) == len(original) + 21
    assert functions(patched)[0].address == 0
    assert strings(patched)[0].text == "Map01"
    for field in (0x38, 0x3c, 0x44, 0x4c):
        assert struct.unpack_from(">I", patched, field)[0] == struct.unpack_from(">I", original, field)[0] + 21
    assert struct.unpack_from(">I", patched, 0x54)[0] == struct.unpack_from(">I", original, 0x54)[0] + 21


def test_insertion_at_function_entry_retargets_entry_and_branch():
    original = code_bvm(bytes((0x68, 2, 0x2a)))
    main = 0x60
    patched = insert_code(original, {main: assemble_code("push_one; pop")})
    code = instructions(patched)
    assert [x.mnemonic for x in code] == ["push_one", "pop", "jmp", "ret"]
    assert functions(patched)[0].address == 0
    assert code[2].address + int.from_bytes(code[2].operand, "little", signed=True) == code[3].address


def test_project_packages_insertion_without_touching_source(tmp_path):
    source = tmp_path / "game/Mission/M202/Mission.bvm"
    source.parent.mkdir(parents=True)
    compressed = encode_literals(code_bvm(b"\x33\x2a"))
    source.write_bytes(compressed)
    project = {"format": "edf2027-map-v1", "name": "Script insertion", "mission": "M202",
               "spawns": [], "script": "",
               "bvm_edits": {"Mission.bvm": {"source_path": str(source),
                                               "source_sha256": hashlib.sha256(compressed).hexdigest(),
                                               "insertions": {"96": assemble_code("push_one; pop").hex()},
                                               "insertion_source": {"96": "entry: push_one; pop"}}}}
    output = build_project_mod(project, tmp_path / "mod", "script-insertion")
    staged = decode((output / "assets/Mission/M202/Mission.bvm").read_bytes())
    assert [x.mnemonic for x in instructions(staged)] == ["push_one", "pop", "push_one", "ret"]
    assert source.read_bytes() == compressed
    project["bvm_edits"]["Mission.bvm"]["insertion_source"]["96"] = "push_one; ret"
    with pytest.raises(ValueError, match="does not match its bytecode"):
        validate_project(project)


def test_rejects_non_instruction_insertion_and_invalid_branch():
    original = code_bvm(b"\x33\x2a")
    with pytest.raises(ValueError, match="not a main instruction"):
        insert_code(original, {0x61 + 1: b"\x33"})
    with pytest.raises(ValueError, match="no instruction target"):
        insert_code(original, {0x60: bytes((0x68, 0x7f))})


def test_removal_relocates_branch_and_text_without_dangling_target():
    original = code_bvm(bytes((0x68, 3, 0x33, 0x2a)))
    patched = rewrite_code(original, removals={0x62})
    code = instructions(patched)
    assert [item.mnemonic for item in code] == ["jmp", "ret"]
    assert code[0].address + int.from_bytes(code[0].operand, "little", signed=True) == code[1].address
    assert len(patched) == len(original) - 1
    assert struct.unpack_from(">I", patched, 0x54)[0] == struct.unpack_from(">I", original, 0x54)[0] - 1
    assert functions(patched)[0].address == 0


def test_referenced_instruction_needs_replacement_before_removal():
    original = code_bvm(bytes((0x68, 3, 0x33, 0x2a, 0x30)))
    with pytest.raises(ValueError, match="no instruction target"):
        rewrite_code(original, removals={0x63})
    with pytest.raises(ValueError, match="removed function entrypoint"):
        rewrite_code(original, removals={0x60})
    patched = rewrite_code(original, insertions={0x63: assemble_code("push_one; pop")},
                           removals={0x63})
    code = instructions(patched)
    assert [item.mnemonic for item in code] == ["jmp", "push_one", "push_one", "pop", "exit"]
    assert code[0].address + int.from_bytes(code[0].operand, "little", signed=True) == code[2].address


def test_project_packages_removal_without_touching_source(tmp_path):
    source = tmp_path / "game/Mission/M202/Mission.bvm"
    source.parent.mkdir(parents=True)
    compressed = encode_literals(code_bvm(b"\x33\x33\x2a"))
    source.write_bytes(compressed)
    project = {"format": "edf2027-map-v1", "name": "Script removal", "mission": "M202",
               "spawns": [], "script": "",
               "bvm_edits": {"Mission.bvm": {"source_path": str(source),
                                               "source_sha256": hashlib.sha256(compressed).hexdigest(),
                                               "removals": ["97"]}}}
    output = build_project_mod(project, tmp_path / "mod", "script-removal")
    staged = decode((output / "assets/Mission/M202/Mission.bvm").read_bytes())
    assert [x.mnemonic for x in instructions(staged)] == ["push_one", "ret"]
    assert source.read_bytes() == compressed
    project["bvm_edits"]["Mission.bvm"]["removals"] = ["97", "097"]
    with pytest.raises(ValueError, match="list of original instruction offsets"):
        validate_project(project)
