"""Transactional JSON commands for low-poly hard-surface modeling."""

from __future__ import annotations

import copy
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter

from voxel_forge.core.grid import Schema
from voxel_forge.lowpoly.model import (
    HardSurfaceAttachment,
    HardSurfaceComponent,
    HardSurfaceMaterial,
    LowPolyProject,
    PrimitivePart,
    Vec3,
)


class CreateComponentCmd(Schema):
    op: Literal["create_component"]
    name: str = Field(min_length=1, max_length=64)
    pivot: Vec3 = (0.0, 0.0, 0.0)
    animated: bool = False


class DeleteComponentCmd(Schema):
    op: Literal["delete_component"]
    name: str


class SetPivotCmd(Schema):
    op: Literal["set_pivot"]
    component: str
    pivot: Vec3


class DefineMaterialCmd(Schema):
    op: Literal["define_material"]
    id: str = Field(min_length=1, max_length=64)
    material: HardSurfaceMaterial


class AddPartCmd(Schema):
    op: Literal["add_part"]
    component: str
    part: PrimitivePart
    replace_existing: bool = False
    mirror_x: bool = False


class UpdatePartCmd(Schema):
    op: Literal["update_part"]
    component: str
    part_id: str
    updates: dict[str, Any]


class DeletePartCmd(Schema):
    op: Literal["delete_part"]
    component: str
    part_id: str


class RepeatPartCmd(Schema):
    op: Literal["repeat_part"]
    component: str
    part_id: str
    count: int = Field(ge=2, le=32)
    offset: Vec3 = (0.0, 0.0, 0.0)
    rotate_step_deg: Vec3 = (0.0, 0.0, 0.0)
    id_prefix: str = Field(default="copy", min_length=1, max_length=48)


class AttachCmd(Schema):
    op: Literal["attach"]
    name: str = Field(min_length=1, max_length=64)
    attachment: HardSurfaceAttachment


LowPolyCommand = Annotated[
    CreateComponentCmd
    | DeleteComponentCmd
    | SetPivotCmd
    | DefineMaterialCmd
    | AddPartCmd
    | UpdatePartCmd
    | DeletePartCmd
    | RepeatPartCmd
    | AttachCmd,
    Field(discriminator="op"),
]

lowpoly_command_adapter: TypeAdapter[list[LowPolyCommand]] = TypeAdapter(list[LowPolyCommand])


def normalize_lowpoly_commands(value: object) -> object:
    """Coerce common LLM JSON container/alias quirks without inventing geometry."""
    if not isinstance(value, list):
        return value
    cleaned: list[Any] = []
    for item in value:
        if not isinstance(item, dict):
            cleaned.append(item)
            continue
        entry = dict(item)
        op = entry.get("op")
        if op == "add_part" and "part" not in entry and "kind" in entry:
            # Allow flat add_part payloads by grouping primitive fields under `part`.
            comp = entry.pop("component", "")
            replace = bool(entry.pop("replace_existing", False))
            mirror = bool(entry.pop("mirror_x", False))
            entry.pop("op", None)
            entry = {
                "op": "add_part",
                "component": comp,
                "replace_existing": replace,
                "mirror_x": mirror,
                "part": entry,
            }
        elif op == "define_material" and "material" not in entry and "color" in entry:
            mid = entry.pop("id", entry.get("name", "mat"))
            entry.pop("op", None)
            entry.setdefault("name", str(mid).replace("_", " ").title())
            entry = {"op": "define_material", "id": mid, "material": entry}
        cleaned.append(entry)
    return cleaned


def _mirror_part_x(part: PrimitivePart) -> PrimitivePart:
    data = part.model_dump(mode="python")
    data["id"] = f"{part.id}_mirrored_x"
    px, py, pz = data["position"]
    data["position"] = (-px, py, pz)
    rx, ry, rz = data["rotation_deg"]
    data["rotation_deg"] = (rx, -ry, -rz)
    if data.get("points"):
        data["points"] = [(-x, y) for x, y in reversed(data["points"])]
    if data.get("path"):
        data["path"] = [(-x, y, z) for x, y, z in data["path"]]
    return PrimitivePart.model_validate(data)


def apply_lowpoly(project: LowPolyProject, commands: list[LowPolyCommand]) -> LowPolyProject:
    """Apply commands transactionally on a copy; either all succeed or nothing changes."""
    working = copy.deepcopy(project)
    for cmd in commands:
        if isinstance(cmd, CreateComponentCmd):
            if cmd.name in working.components:
                raise ValueError(f"component already exists: {cmd.name}")
            working.components[cmd.name] = HardSurfaceComponent(
                name=cmd.name, pivot=cmd.pivot, animated=cmd.animated
            )
        elif isinstance(cmd, DeleteComponentCmd):
            if cmd.name not in working.components:
                raise ValueError(f"unknown component: {cmd.name}")
            del working.components[cmd.name]
            working.attachments = {
                k: v for k, v in working.attachments.items() if v.component != cmd.name
            }
        elif isinstance(cmd, SetPivotCmd):
            if cmd.component not in working.components:
                raise ValueError(f"unknown component: {cmd.component}")
            working.components[cmd.component].pivot = cmd.pivot
        elif isinstance(cmd, DefineMaterialCmd):
            working.materials[cmd.id] = cmd.material
            if cmd.material.color not in working.palette:
                working.palette.append(cmd.material.color)
        elif isinstance(cmd, AddPartCmd):
            if cmd.component not in working.components:
                raise ValueError(f"unknown component: {cmd.component}")
            if cmd.part.material not in working.materials:
                raise ValueError(f"unknown material: {cmd.part.material}")
            comp = working.components[cmd.component]
            to_add = [cmd.part]
            if cmd.mirror_x and (
                abs(cmd.part.position[0]) > 1e-4
                or any(abs(p[0]) > 1e-4 for p in cmd.part.points)
                or any(abs(p[0]) > 1e-4 for p in cmd.part.path)
            ):
                to_add.append(_mirror_part_x(cmd.part))
            for item in to_add:
                existing_idx = next((i for i, p in enumerate(comp.parts) if p.id == item.id), None)
                if existing_idx is not None:
                    if not cmd.replace_existing:
                        raise ValueError(
                            f"part id '{item.id}' already exists in component '{cmd.component}'"
                        )
                    comp.parts[existing_idx] = item
                else:
                    comp.parts.append(item)
        elif isinstance(cmd, UpdatePartCmd):
            if cmd.component not in working.components:
                raise ValueError(f"unknown component: {cmd.component}")
            comp = working.components[cmd.component]
            idx = next((i for i, p in enumerate(comp.parts) if p.id == cmd.part_id), None)
            if idx is None:
                raise ValueError(f"unknown part '{cmd.part_id}' in component '{cmd.component}'")
            updated_data = comp.parts[idx].model_dump(mode="python")
            updated_data.update(cmd.updates)
            updated_data["id"] = cmd.part_id
            updated_part = PrimitivePart.model_validate(updated_data)
            if updated_part.material not in working.materials:
                raise ValueError(f"unknown material: {updated_part.material}")
            comp.parts[idx] = updated_part
        elif isinstance(cmd, DeletePartCmd):
            if cmd.component not in working.components:
                raise ValueError(f"unknown component: {cmd.component}")
            comp = working.components[cmd.component]
            before_len = len(comp.parts)
            comp.parts = [p for p in comp.parts if p.id != cmd.part_id]
            if len(comp.parts) == before_len:
                raise ValueError(f"unknown part '{cmd.part_id}' in component '{cmd.component}'")
        elif isinstance(cmd, RepeatPartCmd):
            if cmd.component not in working.components:
                raise ValueError(f"unknown component: {cmd.component}")
            comp = working.components[cmd.component]
            src = next((p for p in comp.parts if p.id == cmd.part_id), None)
            if src is None:
                raise ValueError(f"unknown part '{cmd.part_id}' in component '{cmd.component}'")
            ox, oy, oz = cmd.offset
            rx, ry, rz = cmd.rotate_step_deg
            existing_ids = {p.id for p in comp.parts}
            for step in range(1, cmd.count):
                data = src.model_dump(mode="python")
                new_id = f"{cmd.id_prefix}_{step}"
                if new_id in existing_ids:
                    raise ValueError(f"repeated part id already exists: {new_id}")
                existing_ids.add(new_id)
                data["id"] = new_id
                px, py, pz = data["position"]
                data["position"] = (px + ox * step, py + oy * step, pz + oz * step)
                arx, ary, arz = data["rotation_deg"]
                data["rotation_deg"] = (arx + rx * step, ary + ry * step, arz + rz * step)
                comp.parts.append(PrimitivePart.model_validate(data))
        elif isinstance(cmd, AttachCmd):
            if cmd.attachment.component not in working.components:
                raise ValueError(f"unknown component: {cmd.attachment.component}")
            working.attachments[cmd.name] = cmd.attachment

    return LowPolyProject.model_validate(working.model_dump(mode="python"))


def filter_existing_creates(
    project: LowPolyProject, commands: list[LowPolyCommand]
) -> list[LowPolyCommand]:
    """Drop redundant create_component commands for components that already exist."""
    seen = set(project.components)
    out: list[LowPolyCommand] = []
    for cmd in commands:
        if isinstance(cmd, CreateComponentCmd):
            if cmd.name in seen:
                continue
            seen.add(cmd.name)
        out.append(cmd)
    return out
