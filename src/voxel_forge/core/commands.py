"""Validated commands. A batch succeeds completely or leaves its input unchanged."""

from __future__ import annotations

from typing import Annotated, Literal, cast

from pydantic import Field, TypeAdapter, model_validator

from voxel_forge.core.grid import (
    Attachment,
    Cell,
    Component,
    Coord,
    Material,
    Project,
    Schema,
    Vec3,
)
from voxel_forge.core.operations import Selection, select, validate_extent
from voxel_forge.core.transforms import map_point, resample, transform_orientation


class CreateComponent(Schema):
    op: Literal["create_component"]
    name: str
    pivot: Vec3 = (0, 0, 0)
    animated: bool = False


class DefineMaterial(Schema):
    op: Literal["define_material"]
    identifier: str
    material: Material


class DefinePalette(Schema):
    op: Literal["define_palette"]
    colors: list[str]


class Edit(Schema):
    op: Literal["add", "remove", "paint"]
    component: str
    selection: Selection
    palette: int | None = Field(default=None, ge=0)
    material: str | None = None
    overlap: Literal["merge", "error", "replace", "keep"] = Field(
        default="merge",
        description=(
            "merge preserves existing same-component cells and rejects "
            "other owners; keep preserves all owners; replace "
            "explicitly transfers occupied cells; error rejects any "
            "overlap"
        ),
    )
    clear_component: bool = False

    @model_validator(mode="after")
    def paint_has_property(self) -> Edit:
        if self.op == "paint" and self.palette is None and self.material is None:
            raise ValueError("paint requires a palette index, a material, or both")
        if self.clear_component and self.op != "add":
            raise ValueError("clear_component is only valid with add")
        return self


class Clear(Schema):
    op: Literal["clear"]
    component: str
    selection: Selection | None = None


class Transform(Schema):
    op: Literal["transform"]
    component: str
    mode: Literal["translate", "rotate", "mirror", "scale"]
    vector: Coord = (0, 0, 0)
    axis: Literal[0, 1, 2] = 2
    quarter_turns: int = 1
    factor: float = Field(default=1, gt=0)
    angle_degrees: float | None = None
    pivot: Coord = (0, 0, 0)
    duplicate_as: str | None = None
    overlap: Literal["error", "replace", "keep"] = "error"


class Boolean(Schema):
    op: Literal["boolean"]
    component: str
    other: str | None = None
    selection: Selection | None = None
    mode: Literal["union", "subtract", "intersect"]
    consume: bool = True

    @model_validator(mode="after")
    def one_source(self) -> Boolean:
        if (self.other is None) == (self.selection is None):
            raise ValueError("boolean needs exactly one other component or selection")
        return self


class Hollow(Schema):
    op: Literal["hollow"]
    component: str
    thickness: int = Field(default=1, ge=1)
    selection: Selection | None = None


class Replace(Schema):
    op: Literal["replace"]
    component: str
    palette_from: int | None = Field(default=None, ge=0)
    palette_to: int | None = Field(default=None, ge=0)
    material_from: str | None = None
    material_to: str | None = None


class Attach(Schema):
    op: Literal["attach"]
    name: str
    attachment: Attachment


Command = Annotated[
    CreateComponent
    | DefineMaterial
    | DefinePalette
    | Edit
    | Clear
    | Transform
    | Boolean
    | Hollow
    | Replace
    | Attach,
    Field(discriminator="op"),
]
command_adapter: TypeAdapter[list[Command]] = TypeAdapter(list[Command])


def apply(project: Project, commands: list[Command]) -> Project:
    model = project.model_copy(deep=True)
    layers = model.layers()
    for number, command in enumerate(commands):
        try:
            if isinstance(command, CreateComponent):
                if command.name in model.components:
                    raise ValueError(f"component already exists: {command.name}")
                model.components[command.name] = Component(
                    name=command.name, pivot=command.pivot, animated=command.animated
                )
                layers[command.name] = {}
            elif isinstance(command, DefineMaterial):
                model.materials[command.identifier] = command.material
            elif isinstance(command, DefinePalette):
                colors = Project(name="palette-validation", palette=command.colors).palette
                model = model.model_copy(update={"palette": colors})
            elif isinstance(command, Attach):
                model.attachments[command.name] = command.attachment
            else:
                target = layers[command.component]
                if isinstance(command, Clear):
                    if command.selection is None:
                        target.clear()
                    else:
                        validate_extent(command.selection, model.shape)
                        for p in select(command.selection):
                            target.pop(p, None)
                elif isinstance(command, Edit):
                    validate_extent(command.selection, model.shape)
                    positions = select(command.selection)
                    if any(
                        any(v < 0 or v >= n for v, n in zip(p, model.shape, strict=True))
                        for p in positions
                    ):
                        raise ValueError("selection contains out-of-bounds coordinates")
                    if command.op != "remove" and (
                        (command.palette is not None and command.palette >= len(model.palette))
                        or (
                            command.material is not None and command.material not in model.materials
                        )
                    ):
                        raise ValueError("unknown palette index or material")
                    if command.op == "add":
                        material = command.material
                        if material is None:
                            existing_materials = {cell.material for cell in target.values()}
                            if len(existing_materials) == 1:
                                material = next(iter(existing_materials))
                            elif "matte" in model.materials:
                                material = "matte"
                            elif len(model.materials) == 1:
                                material = next(iter(model.materials))
                            else:
                                raise ValueError(
                                    f"component {command.component!r} has no unambiguous default "
                                    "material; specify material explicitly"
                                )
                        palette = command.palette
                        if palette is None:
                            existing_colors = {cell.palette for cell in target.values()}
                            palette = (
                                next(iter(existing_colors)) if len(existing_colors) == 1 else 0
                            )
                        if command.clear_component:
                            target.clear()
                        for p in sorted(positions):
                            owners = sorted(n for n, cells in layers.items() if p in cells)
                            foreign = [owner for owner in owners if owner != command.component]
                            if owners and (
                                command.overlap == "error"
                                or (command.overlap == "merge" and foreign)
                            ):
                                raise ValueError(
                                    f"overlap at {p}: target={command.component!r}, "
                                    f"owners={owners},"
                                    f"policy={command.overlap!r}; use merge for same-component "
                                    f"union,"
                                    "keep to preserve occupied cells, or replace only for "
                                    "intentional"
                                    "ownership/material replacement; subtract or reshape the "
                                    "selection"
                                    "to preserve separate animation components"
                                )
                            if owners and command.overlap == "merge":
                                continue
                            if owners and command.overlap == "keep":
                                continue
                            for owner in owners:
                                del layers[owner][p]
                            target[p] = Cell(
                                position=p,
                                palette=palette,
                                material=material,
                            )
                    elif command.op == "remove":
                        for p in positions:
                            target.pop(p, None)
                    else:
                        for p in positions & target.keys():
                            target[p] = Cell(
                                position=p,
                                palette=command.palette
                                if command.palette is not None
                                else target[p].palette,
                                material=command.material or target[p].material,
                            )
                elif isinstance(command, Transform):
                    angle = (
                        command.angle_degrees
                        if command.angle_degrees is not None
                        else command.quarter_turns * 90
                    )
                    transformed = resample(
                        target,
                        command.pivot,
                        command.mode,
                        command.axis,
                        angle,
                        command.factor,
                        command.vector,
                        model.shape,
                    )
                    name = command.duplicate_as or command.component
                    for owner, owner_cells in layers.items():
                        if owner == name:
                            continue
                        collisions = transformed.keys() & owner_cells.keys()
                        if collisions and command.overlap == "error":
                            raise ValueError(
                                f"transform of {name} overlaps {owner} at "
                                f"{min(collisions)}; choose an explicit overlap policy"
                            )
                        for position in collisions:
                            if command.overlap == "replace":
                                del owner_cells[position]
                            elif command.overlap == "keep":
                                del transformed[position]
                    if command.duplicate_as:
                        if name in layers:
                            raise ValueError(f"component exists: {name}")
                        model.components[name] = Component(
                            name=name,
                            pivot=model.components[command.component].pivot,
                            animated=model.components[command.component].animated,
                        )
                    layers[name] = transformed
                    comp = model.components[name]
                    comp.pivot = map_point(
                        comp.pivot,
                        command.pivot,
                        command.mode,
                        command.axis,
                        angle,
                        command.factor,
                        command.vector,
                    )
                    if not command.duplicate_as:
                        for attachment in model.attachments.values():
                            if attachment.component == name:
                                attachment.position = map_point(
                                    attachment.position,
                                    command.pivot,
                                    command.mode,
                                    command.axis,
                                    angle,
                                    command.factor,
                                    command.vector,
                                )
                                attachment.rotation = transform_orientation(
                                    attachment.rotation, command.mode, command.axis, angle
                                )
                elif isinstance(command, Boolean):
                    if command.selection is not None:
                        validate_extent(command.selection, model.shape)
                    if command.other == command.component:
                        raise ValueError("boolean source and target must differ")
                    other = (
                        layers[command.other]
                        if command.other
                        else {
                            p: Cell(position=p) for p in select(cast(Selection, command.selection))
                        }
                    )
                    if command.mode == "union":
                        if not command.other:
                            raise ValueError(
                                "selection union uses add; choose palette and material explicitly"
                            )
                        target.update(other)
                        if not command.consume:
                            raise ValueError("union requires consume to retain unique ownership")
                    elif command.mode == "subtract":
                        for p in target.keys() & other.keys():
                            del target[p]
                    else:
                        for p in target.keys() - other.keys():
                            del target[p]
                    if command.consume and command.other:
                        layers[command.other] = {}
                elif isinstance(command, Hollow):
                    interior = set(target)
                    if command.selection is not None:
                        validate_extent(command.selection, model.shape)
                        interior &= select(command.selection)
                    for _ in range(command.thickness):
                        interior = {
                            p
                            for p in interior
                            if all(
                                tuple(p[i] + (d if i == axis else 0) for i in range(3)) in interior
                                for axis in range(3)
                                for d in (-1, 1)
                            )
                        }
                    for p in interior:
                        del target[p]
                else:
                    for p, cell in list(target.items()):
                        data = cell.model_dump()
                        if command.palette_to is not None and (
                            command.palette_from is None or cell.palette == command.palette_from
                        ):
                            data["palette"] = command.palette_to
                        if command.material_to is not None and (
                            command.material_from is None or cell.material == command.material_from
                        ):
                            data["material"] = command.material_to
                        target[p] = Cell.model_validate(data)
        except (ValueError, KeyError) as error:
            raise ValueError(f"command {number} ({command.op}): {error}") from error
    for name, cells in layers.items():
        model.components[name].cells = [cells[p] for p in sorted(cells)]
    return Project.model_validate(model.model_dump())


def sanitize_commands_for_apply(
    model: Project,
    commands: list[Command],
    *,
    allowed_replace_components: set[str] | None = None,
) -> tuple[list[Command], int]:
    """Compatibility entry point: explicit policies are never silently rewritten.

    Target-component lists do not authorize stealing voxel ownership. Actual batch
    preflight uses the full executor, including transforms and booleans.
    """
    return list(commands), 0


def preflight(project: Project, commands: list[Command]) -> Project:
    """Execute on a deep copy; return validated candidate without changing source.

    Commit this candidate instead of executing twice. The first conflict includes
    its zero-based command index, stable coordinate, owners and suggested policies.
    """
    return apply(project, commands)
