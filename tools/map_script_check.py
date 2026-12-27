"""Preflight the map commands used in Map Lab's freeform console script."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re

from map_mod import SPAWN_TYPES


@dataclass(frozen=True)
class ScriptIssue:
    line: int
    message: str


def _commands(line: str) -> list[str]:
    """Split semicolons and comments as the game's console does."""
    commands = []
    current = []
    quoted = False
    word_start = True
    index = 0
    while index < len(line):
        char = line[index]
        if quoted:
            current.append(char)
            if char == "\\" and index + 1 < len(line):
                index += 1
                current.append(line[index])
            elif char == '"':
                quoted = False
        elif word_start and (char == "#" or line.startswith("//", index)):
            break
        elif char == '"':
            quoted = True
            word_start = False
            current.append(char)
        elif char == ";":
            if "".join(current).strip():
                commands.append("".join(current).strip())
            current = []
            word_start = True
        else:
            word_start = char.isspace()
            current.append(char)
        index += 1
    if "".join(current).strip():
        commands.append("".join(current).strip())
    return commands


def _number(value: str, minimum: float, maximum: float) -> bool:
    try:
        number = float(value[:-1] if value.endswith(("f", "F")) else value)
    except ValueError:
        return False
    return math.isfinite(number) and minimum <= number <= maximum


def _tokens(command: str) -> list[str]:
    words = []
    index = 0
    while index < len(command):
        while index < len(command) and command[index].isspace():
            index += 1
        if index == len(command):
            break
        word = []
        if command[index] == '"':
            index += 1
            while index < len(command) and command[index] != '"':
                if command[index] == "\\" and index + 1 < len(command):
                    index += 1
                word.append(command[index])
                index += 1
            if index < len(command):
                index += 1
        else:
            while index < len(command) and not command[index].isspace():
                word.append(command[index])
                index += 1
        words.append("".join(word))
    return words


def _duration(value: str) -> bool:
    match = re.fullmatch(r"(.+?)(ms|s|t)?", value.casefold())
    if not match:
        return False
    raw, unit = match.groups()
    scale = 0.06 if unit == "ms" else 60 if unit == "s" else 1
    return _number(raw, 0, 1e12 / scale) and float(raw[:-1] if raw.endswith("f") else raw) * scale <= 216000


def _check(words: list[str]) -> str | None:
    name = words[0].casefold()
    args = words[1:]
    if name == "spawn":
        if args and args[0].casefold() == "list":
            return None if len(args) == 1 else "spawn list takes no arguments"
        if len(args) not in (1, 2, 3, 5):
            return "spawn needs a type, optional count, and either distance or x y z"
        if args[0].casefold() not in SPAWN_TYPES:
            return f"unknown spawn type: {args[0]}"
        if len(args) >= 2 and (not re.fullmatch(r"\+?[0-9]+", args[1]) or
                               not 1 <= int(args[1]) <= 2000):
            return "spawn count must be an integer from 1 to 2000"
        if len(args) == 3 and not _number(args[2], 0, 100000):
            return "spawn distance must be 0..100000"
        if len(args) == 5 and not all(_number(value, -100000, 100000) for value in args[2:]):
            return "spawn x y z must each be within +/-100000"
    elif name == "place":
        if len(args) not in (4, 5) or args[0].casefold() not in ("rock", "tank", "soldier", "helicopter", "bike"):
            return "place needs rock/tank/soldier/helicopter/bike and x y z [yaw]"
        if not all(_number(value, -100000, 100000) for value in args[1:4]):
            return "place x y z must each be within +/-100000"
        if len(args) == 5 and not _number(args[4], -3600, 3600):
            return "place yaw must be within +/-3600 degrees"
    elif name == "waitnear":
        if len(args) not in (3, 4):
            return "waitnear needs x z radius [timeout]"
        if not all(_number(value, -100000, 100000) for value in args[:2]):
            return "waitnear x z must each be within +/-100000"
        if not _number(args[2], 0.1, 100000):
            return "waitnear radius must be 0.1..100000"
        if len(args) == 4 and not _duration(args[3]):
            return "waitnear timeout must be a duration of at most 3600 seconds"
    elif name == "wait":
        if len(args) != 1 or not _duration(args[0]):
            return "wait needs one duration of at most 3600 seconds"
    return None


def check_script(script: str) -> list[ScriptIssue]:
    issues = []
    for line_number, line in enumerate(script.splitlines(), 1):
        for command in _commands(line):
            words = _tokens(command)
            if words:
                error = _check(words)
                if error:
                    issues.append(ScriptIssue(line_number, error))
    return issues
