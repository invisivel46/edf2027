"""Undo/redo snapshots for Map Lab placement and map-object edits."""

from __future__ import annotations

from copy import deepcopy


class LayoutHistory:
    def __init__(self) -> None:
        self._undo: list[dict] = []
        self._redo: list[dict] = []

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def record(self, before: dict, after: dict) -> None:
        if before != after:
            self._undo.append(deepcopy(before))
            self._redo.clear()

    def undo(self, current: dict) -> dict | None:
        if not self._undo:
            return None
        self._redo.append(deepcopy(current))
        return self._undo.pop()

    def redo(self, current: dict) -> dict | None:
        if not self._redo:
            return None
        self._undo.append(deepcopy(current))
        return self._redo.pop()
