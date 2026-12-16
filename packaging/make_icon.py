"""Draw HXIHelper's icon (a gold crystal on a navy tile) as PNG and ICO."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "hxihelper" / "web" / "static"


def draw(size: int) -> Image.Image:
    s = size * 4  # draw large, scale down for smooth edges
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s // 5, fill=(36, 58, 102, 255))
    cx, top, bot, w = s / 2, s * 0.14, s * 0.86, s * 0.27
    mid = s * 0.42
    crystal = [(cx, top), (cx + w, mid), (cx, bot), (cx - w, mid)]
    d.polygon(crystal, fill=(216, 173, 85, 255))
    d.polygon([(cx, top), (cx + w, mid), (cx, mid + s * 0.05)], fill=(240, 205, 120, 255))
    d.polygon([(cx, top), (cx - w, mid), (cx, mid + s * 0.05)], fill=(196, 150, 60, 255))
    d.line([(cx - w, mid), (cx, mid + s * 0.05), (cx + w, mid)], fill=(120, 86, 25, 255), width=max(1, s // 64))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    draw(64).save(OUT / "icon.png")
    big = draw(256)
    big.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT / "icon.png", OUT / "icon.ico")
