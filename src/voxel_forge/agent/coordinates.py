"""One deterministic frame conversion for complete initial modeling plans."""

from __future__ import annotations

from itertools import product
from math import ceil, floor, lcm
from typing import Any, cast

from voxel_forge.agent.planner import ModelingPlan
from voxel_forge.core.commands import command_adapter
from voxel_forge.core.operations import selection_adapter, selection_bounds, validate_extent


def translate_point(point: list | tuple, delta: tuple[int, int, int]) -> list:
    return [point[i] + delta[i] for i in range(3)]


def translate_selection(selection: dict, delta: tuple[int, int, int]) -> dict:
    value = dict(selection)
    kind = value["kind"]
    if kind in ("box", "panel"):
        for key in ("minimum", "maximum"):
            value[key] = translate_point(value[key], delta)
    elif kind == "ellipsoid":
        value["center"] = translate_point(value["center"], delta)
    elif kind == "cylinder":
        axis = value.get("axis", 2)
        axes = [i for i in range(3) if i != axis]
        value["center"] = [value["center"][j] + delta[i] for j, i in enumerate(axes)]
        value["start"] += delta[axis]
        value["end"] += delta[axis]
    elif kind == "mask":
        value["origin"] = translate_point(value["origin"], delta)
    elif kind == "voxels":
        value["positions"] = [translate_point(p, delta) for p in value["positions"]]
    elif kind in ("pipe", "sweep"):
        value["points"] = [translate_point(p, delta) for p in value["points"]]
    elif kind == "combine":
        value["selections"] = [translate_selection(s, delta) for s in value["selections"]]
    elif kind == "repeat":
        value["selection"] = translate_selection(value["selection"], delta)
        # Repeat step is a displacement, never a position.
    else:
        raise ValueError(f"unsupported selection frame conversion: {kind}")
    return value


def normalize_plan(plan: ModelingPlan, shape: tuple[int, int, int]) -> tuple[ModelingPlan, dict]:
    raw = plan.model_dump(mode="json")
    frame = plan.coordinate_frame
    extents = []
    components: dict[str, tuple[list, list]] = {}
    lattice = 1

    def alignment(item: Any) -> int:
        if isinstance(item, dict):
            own = item.get("step", 1)
            own = own if isinstance(own, int) else 1
            return lcm(own, *(alignment(v) for v in item.values()))
        if isinstance(item, list):
            return lcm(1, *(alignment(v) for v in item))
        return 1

    for command in raw["initial_commands"]:
        name = command.get("component")
        if command.get("selection") is not None:
            bounds = selection_bounds(selection_adapter.validate_python(command["selection"]))
            extents.append(bounds)
            lattice = lcm(lattice, alignment(command["selection"]))
            if command["op"] == "add":
                if name not in components or command.get("clear_component"):
                    components[name] = bounds
                else:
                    previous = components[name]
                    components[name] = (
                        [min(previous[0][i], bounds[0][i]) for i in range(3)],
                        [max(previous[1][i], bounds[1][i]) for i in range(3)],
                    )
        if command["op"] == "clear" and command.get("selection") is None:
            components.pop(name, None)
        if command["op"] == "transform" and name in components:
            from voxel_forge.core.transforms import map_point

            lo, hi = components[name]
            corners = [
                map_point(
                    tuple(point),
                    tuple(command["pivot"]),
                    command["mode"],
                    command["axis"],
                    command.get("angle_degrees")
                    if command.get("angle_degrees") is not None
                    else command["quarter_turns"] * 90,
                    command["factor"],
                    tuple(command["vector"]),
                )
                for point in product(*[(lo[i], hi[i]) for i in range(3)])
            ]
            bounds = (
                [floor(min(p[i] for p in corners) + 1e-8) for i in range(3)],
                [ceil(max(p[i] for p in corners) - 1e-8) for i in range(3)],
            )
            extents.append(bounds)
            components[command.get("duplicate_as") or name] = bounds
        if command["op"] == "boolean" and name in components and command["mode"] == "union":
            other = components.get(command.get("other"))
            if other:
                previous = components[name]
                components[name] = (
                    [min(previous[0][i], other[0][i]) for i in range(3)],
                    [max(previous[1][i], other[1][i]) for i in range(3)],
                )
    if not extents:
        raise ValueError("initial plan has no bounded geometry to compile")
    low = [min(pair[0][i] for pair in extents) for i in range(3)]
    high = [max(pair[1][i] for pair in extents) for i in range(3)]
    offsets = []
    for axis in range(3):
        first = ceil(-low[axis] / lattice) * lattice
        last = floor((shape[axis] - high[axis]) / lattice) * lattice
        if first > last:
            raise ValueError(
                f"design does not fit axis {axis}: source [{low[axis]}, {high[axis]}), "
                f"grid size {shape[axis]}, lattice {lattice}; "
                "reduce design dimensions or increase grid; no clipping or scaling applied"
            )
        preferred = (
            ((shape[axis] - (high[axis] - low[axis])) / 2 - low[axis]) if axis < 2 else -low[axis]
        )
        if frame == "grid" and all(low[i] >= 0 and high[i] <= shape[i] for i in range(3)):
            preferred = 0
        offsets.append(max(first, min(last, floor(preferred / lattice) * lattice)))
    delta = cast(tuple[int, int, int], tuple(offsets))

    def selection(value: dict) -> dict:
        converted = translate_selection(value, delta)

        step = alignment(value)
        if any(d % step for d in delta):
            raise ValueError(
                "coordinate frame translation is not aligned to selection step; "
                "use grid coordinates or compatible grid dimensions"
            )
        validate_extent(selection_adapter.validate_python(converted), shape)
        return converted

    for index, command in enumerate(raw["initial_commands"]):
        try:
            if command.get("selection") is not None:
                command["selection"] = selection(command["selection"])
            if command["op"] in ("create_component", "transform"):
                command["pivot"] = translate_point(command.get("pivot", [0, 0, 0]), delta)
            if command["op"] == "attach":
                command["attachment"]["position"] = translate_point(
                    command["attachment"]["position"], delta
                )
        except ValueError as error:
            raise ValueError(
                f"coordinate preflight command {index}: {error}; "
                f"source frame={frame}, offset={delta}; "
                "asset must fit the grid without clamping or scaling"
            ) from error
    for component in raw["components"]:
        component["bounds"] = [translate_point(p, delta) for p in component["bounds"]]
    for attachment in raw["attachments"].values():
        attachment["position"] = translate_point(attachment["position"], delta)
    raw["coordinate_frame"] = "grid"
    # Final schema validation includes every transformed command and attachment.
    command_adapter.validate_python(raw["initial_commands"])
    return ModelingPlan.model_validate(raw), {
        "source_frame": frame,
        "requested_frame": plan.coordinate_frame,
        "target_frame": "grid",
        "offset": list(delta),
        "version": 2,
        "source_bounds": [low, high],
        "lattice": lattice,
        "placement_basis": "whole-command-extents",
    }


def compilation_diagnostic(error: Exception) -> dict:
    import re

    text = str(error)
    command = re.search(r"command (\d+)", text)
    rule = (
        "ownership-conflict"
        if "overlap" in text
        else "bounds"
        if any(word in text for word in ("bounds", "does not fit", "grid"))
        else "material"
        if "material" in text or "palette" in text
        else "invalid-command"
    )
    return {
        "version": 2,
        "status": "rejected",
        "rule": rule,
        "command_index": int(command.group(1)) if command else None,
        "detail": text,
        "source_preserved": True,
    }
