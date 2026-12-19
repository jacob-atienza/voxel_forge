"""Disk-backed transactions, undo, redo, and content-addressed snapshots."""

from __future__ import annotations

import json
import re
from pathlib import Path

from voxel_forge.core.commands import Command, apply
from voxel_forge.core.grid import Project, atomic_json, load, save


class Workspace:
    def __init__(self, path: Path):
        self.path = path
        self.store = path.parent / ("." + path.name + ".history")
        self.index = self.store / "index.json"

    def state(self) -> dict:
        if self.index.exists():
            state = json.loads(self.index.read_text(encoding="utf-8"))
            if pending := state.get("pending"):
                current = load(self.path).digest()
                if current == pending["before"]:
                    save(load(self.store / (pending["after"] + ".json")), self.path)
                elif current != pending["after"]:
                    raise ValueError("model diverged during an interrupted transaction")
                state.pop("pending")
                atomic_json(self.index, state)
            return state
        return {"undo": [], "redo": [], "snapshots": {}, "commands": []}

    def preserve(self, model: Project) -> str:
        digest = model.digest()
        path = self.store / (digest + ".json")
        if not path.exists():
            save(model, path)
        return digest

    def apply(self, commands: list[Command]) -> Project:
        state = self.state()
        before = load(self.path)
        after = apply(before, commands)
        state["undo"].append(self.preserve(before))
        state["redo"] = []
        state["commands"].append(
            {
                "before": before.digest(),
                "after": after.digest(),
                "commands": [c.model_dump(mode="json") for c in commands],
            }
        )
        self.preserve(after)
        self.commit(state, before, after)
        return after

    def commit(self, state: dict, before: Project, after: Project) -> None:
        self.preserve(after)
        state["pending"] = {"before": before.digest(), "after": after.digest()}
        atomic_json(self.index, state)
        save(after, self.path)
        state.pop("pending")
        atomic_json(self.index, state)

    def snapshot(self, name: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", name):
            raise ValueError("snapshot name must use letters, digits, dash, underscore")
        state = self.state()
        digest = self.preserve(load(self.path))
        state["snapshots"][name] = digest
        atomic_json(self.index, state)
        return digest

    def restore(self, name: str) -> Project:
        state = self.state()
        if name not in state["snapshots"]:
            raise ValueError(f"unknown snapshot {name}")
        state["undo"].append(self.preserve(load(self.path)))
        state["redo"] = []
        model = load(self.store / (state["snapshots"][name] + ".json"))
        self.commit(state, load(self.path), model)
        return model

    def travel(self, direction: str) -> Project:
        state = self.state()
        if direction not in ("undo", "redo") or not state[direction]:
            raise ValueError(f"nothing to {direction}")
        opposite = "redo" if direction == "undo" else "undo"
        state[opposite].append(self.preserve(load(self.path)))
        model = load(self.store / (state[direction].pop() + ".json"))
        self.commit(state, load(self.path), model)
        return model
