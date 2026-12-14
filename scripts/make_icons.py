"""Render Closer's app icons: a warm off-white tile, an ink 'line' with an orange
dot where it closes. Same Braun palette as Home Budget."""
from pathlib import Path
from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "web" / "icons"
BG, INK, SIGNAL = (237, 235, 230), (28, 27, 25), (232, 89, 12)


def icon(size: int, maskable: bool = False) -> Image.Image:
    s = size * 4  # supersample
    im = Image.new("RGB", (s, s), BG)
    d = ImageDraw.Draw(im)
    pad = s * (0.22 if maskable else 0.16)
    w = s * 0.075
    # A rising price line that levels off: the closing line.
    pts = [(pad, s * 0.66), (s * 0.40, s * 0.66), (s * 0.58, s * 0.40), (s - pad - s * 0.06, s * 0.40)]
    d.line(pts, fill=INK, width=int(w), joint="curve")
    for x, y in pts[:1]:
        d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=INK)
    r = s * 0.085
    cx, cy = pts[-1]
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=SIGNAL)
    return im.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    icon(180).save(OUT / "apple-touch-icon-180.png")
    icon(192).save(OUT / "icon-192.png")
    icon(512).save(OUT / "icon-512.png")
    icon(512, maskable=True).save(OUT / "icon-maskable-512.png")
    print("icons written to", OUT)
