"""Persist descriptive design plans alongside the portable command histories."""

import json
from pathlib import Path

from voxel_forge.agent.planner import ModelingPlan
from voxel_forge.core.grid import atomic_json, load

root = Path(__file__).resolve().parents[1]
for name in ("slime-reactor", "campus-tree"):
    initial = load(root / "examples" / (name + ".initial.json"))
    final = load(root / "outputs" / name / "model.voxel.json")
    reactor = name == "slime-reactor"
    plan = {
        "name": name,
        "description": "Bubbling slime vat with offset control tower and serviceable casing."
        if reactor
        else "Campus tree with cubic interlocking foliage and intentional split branches.",
        "proportions": "Broad base, dominant left chamber, narrower right tower, connected pipe."
        if reactor
        else "Tall chunky trunk and a broad asymmetric canopy with a stepped crown.",
        "visible_surfaces": "Slime face, control screen/buttons, casing vents, lid bands."
        if reactor
        else "Layered green cubic leaf masses, exposed branching, roots and sparse grain marks.",
        "inferred_hidden_surfaces": "Back casing, service access, rear valve and pipe joints."
        if reactor
        else "Rear canopy lobes, continuing branches, rear bark accents and roots.",
        "symmetry": "Base framing symmetric; machinery intentionally asymmetric."
        if reactor
        else "Balanced overall, deliberately unequal leaf clusters and branching directions.",
        "hollow_and_transparent_regions": "Glass shell around opaque slime with space around it."
        if reactor
        else "No transparency; gaps under canopy expose branch structure.",
        "mechanical_details": [
            "Stepped collars",
            "Independent gauge needle",
            "Cooling ribs",
            "Rear service panel",
        ]
        if reactor
        else [],
        "decorative_details": ["Slime eyes/highlights/cheeks", "Bubbles", "Cream lid bridge"]
        if reactor
        else ["Coordinated green panels", "Descending leaf lobes", "Roots and grain accents"],
        "components": [
            {
                "name": c.name,
                "purpose": c.name,
                "bounds": b,
                "animated": c.animated,
                "attachment_notes": "See final manifest",
            }
            for c in final.components.values()
            if (b := final.summary(c.name)["components"][c.name]) is not None
        ],
        "spatial_constraints": [
            "All operations remain inside grid bounds.",
            "Unique cell ownership; explicit replacement at intentional joins.",
        ],
        "visual_objectives": [
            "Readable from front, back and side.",
            "Cohesive matte palette and clear silhouette at gameplay scale.",
            "Purposeful details instead of arbitrary primitive combinations.",
        ],
        "palette": initial.palette,
        "materials": {k: v.model_dump() for k, v in initial.materials.items()},
        "attachments": {k: v.model_dump() for k, v in final.attachments.items()},
        "initial_commands": json.loads((root / "examples" / (name + ".commands.json")).read_text()),
    }
    validated = ModelingPlan.model_validate(plan)
    atomic_json(root / "examples" / (name + ".plan.json"), validated.model_dump(mode="json"))
    atomic_json(root / "outputs" / name / "modeling-plan.json", validated.model_dump(mode="json"))
