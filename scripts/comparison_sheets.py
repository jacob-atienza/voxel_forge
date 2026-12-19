"""Label and arrange actual geometry renders without altering model appearance."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

root = Path(__file__).resolve().parents[1]
out = root / "outputs/comparisons"
out.mkdir(parents=True, exist_ok=True)
try:
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 22)
except OSError:
    font = ImageFont.load_default(size=22)


def sheet(items, columns, path, size=400):
    canvas = Image.new(
        "RGB", (columns * size, ((len(items) + columns - 1) // columns) * (size + 40)), "#F4F1E9"
    )
    draw = ImageDraw.Draw(canvas)
    for i, (label, path_) in enumerate(items):
        with Image.open(path_) as image:
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size, "#9BA0A2")
            image.paste(rgba, mask=rgba.getchannel("A"))
            image = image.resize((size, size), Image.Resampling.LANCZOS)
        x, y = (i % columns) * size, (i // columns) * (size + 40)
        canvas.paste(image, (x, y + 40))
        draw.text((x + 12, y + 8), label, fill="#233C36", font=font)
    canvas.save(path)


for name in ("slime-reactor", "campus-tree"):
    folder = root / "outputs" / name
    views = ["front", "rear", "left", "right", "top", "three-quarter", "rear-quarter", "thumbnail"]
    sheet([(v, folder / "final" / (v + ".png")) for v in views], 4, out / (name + "-views.jpg"))
    sheet(
        [
            (f"{iteration}: {view}", folder / iteration / (view + ".png"))
            for iteration in ("iteration-01", "iteration-02")
            for view in ("three-quarter", "rear-quarter")
        ],
        2,
        out / (name + "-iterations.jpg"),
    )
benchmark = root / "benchmarks/slime_reactor/previews/matched"
if benchmark.is_dir():
    sheet(
        [
            (label, p / (v + ".png"))
            for v in ("three-quarter", "front", "rear")
            for label, p in [
                ("Benchmark FBX", benchmark),
                ("Voxel Forge", root / "outputs/slime-reactor/final"),
            ]
        ],
        2,
        out / "reactor-benchmark-comparison.jpg",
        450,
    )
else:
    print("Matched benchmark renders absent; run scripts/matched_reference.py for comparison.")
