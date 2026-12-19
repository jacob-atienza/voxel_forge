"""Compact reusable Python interface for agents; no paid calls."""

from pathlib import Path

from voxel_forge.core.commands import command_adapter
from voxel_forge.core.grid import Coord, Project, load, save
from voxel_forge.core.snapshots import Workspace
from voxel_forge.mesh.mesher import mesh_project, metrics


def create_model(path: Path, name: str, shape: tuple[int, int, int] = (64, 64, 64)) -> dict:
    if path.exists():
        raise ValueError(f"model exists: {path}")
    model = Project(name=name, shape=shape)
    save(model, path)
    return model.summary()


def execute(path: Path, commands: object) -> dict:
    validated = command_adapter.validate_python(commands)
    model = Workspace(path).apply(validated)
    return model.summary()


def inspect_model(path: Path, component: str | None = None) -> dict:
    model = load(path)
    summary = model.summary(component)
    if component is None:
        summary["metrics"] = metrics(model, mesh_project(model))
    return summary


def inspect_slice(
    path: Path,
    axis: int,
    index: int,
    component: str | None = None,
    limit: int = 512,
    offset: int = 0,
) -> dict:
    model = load(path)
    if axis not in (0, 1, 2) or not 0 <= index < model.shape[axis]:
        raise ValueError("slice outside grid")
    if limit < 1 or offset < 0:
        raise ValueError("slice limit must be positive and offset nonnegative")
    axes = [i for i in range(3) if i != axis]
    cells = []
    for comp in model.components.values():
        if component and component != comp.name:
            continue
        for cell in comp.cells:
            if cell.position[axis] == index:
                cells.append(
                    [
                        cell.position[axes[0]],
                        cell.position[axes[1]],
                        cell.palette,
                        cell.material,
                        comp.name,
                    ]
                )
    return {
        "axis": axis,
        "index": index,
        "cells": cells[offset : offset + limit],
        "total": len(cells),
        "next_offset": offset + limit if offset + limit < len(cells) else None,
    }


def inspect_region(
    path: Path,
    minimum: Coord,
    maximum: Coord,
    *,
    limit: int = 512,
    offset: int = 0,
    component: str | None = None,
) -> dict:
    model = load(path)
    if (
        limit < 1
        or offset < 0
        or any(
            a < 0 or a >= b or b > n for a, b, n in zip(minimum, maximum, model.shape, strict=True)
        )
    ):
        raise ValueError(
            "query requires valid half-open bounds, positive limit and nonnegative offset"
        )
    if component and component not in model.components:
        raise ValueError(f"unknown component: {component}")
    values = []
    for name, comp in model.components.items():
        if component and name != component:
            continue
        for cell in comp.cells:
            if all(minimum[i] <= cell.position[i] < maximum[i] for i in range(3)):
                values.append([*cell.position, cell.palette, cell.material, name])
    return {
        "minimum": minimum,
        "maximum": maximum,
        "state_hash": model.digest(),
        "total": len(values),
        "cells": values[offset : offset + limit],
        "next_offset": offset + limit if offset + limit < len(values) else None,
    }
