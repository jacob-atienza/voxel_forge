"""Contact sheets for actual prompt-driven sessions and their export reimports."""

from comparison_sheets import out, root, sheet

views = ["front", "rear", "left", "right", "top", "three-quarter", "rear-quarter", "thumbnail"]
for name, label in [("autonomous-slime-reactor", "reactor"), ("autonomous-campus-tree", "tree")]:
    folder = root / "outputs" / name
    sheet(
        [(v, folder / "final" / (v + ".png")) for v in views],
        4,
        out / ("live-" + label + "-views.jpg"),
    )
    iterations = sorted(p for p in folder.glob("iteration-*") if p.is_dir())
    sheet(
        [
            (p.name + " " + v, p / (v + ".png"))
            for p in iterations
            for v in ("three-quarter", "rear-quarter")
        ],
        4,
        out / ("live-" + label + "-iterations.jpg"),
    )
    sheet(
        [("Saved geometry", folder / "final/three-quarter.png")]
        + [
            (fmt.upper() + " reimport", folder / "final" / ("roundtrip-" + fmt + ".png"))
            for fmt in ("fbx", "obj", "glb")
        ],
        4,
        out / ("live-" + label + "-roundtrips.jpg"),
    )
benchmark = root / "benchmarks/slime_reactor/previews/matched"
if benchmark.is_dir():
    sheet(
        [
            (label, p / (view + ".png"))
            for view in ("three-quarter", "front", "rear")
            for label, p in [
                ("Supplied FBX", benchmark),
                ("Prompt-generated", root / "outputs/autonomous-slime-reactor/final"),
            ]
        ],
        2,
        out / "live-reactor-benchmark.jpg",
        450,
    )
sheet(
    [
        (
            "Prompt-generated reactor",
            root / "outputs/autonomous-slime-reactor/final/three-quarter.png",
        ),
        ("Prompt-generated tree", root / "outputs/autonomous-campus-tree/final/three-quarter.png"),
    ],
    2,
    out / "live-overview.jpg",
    600,
)
