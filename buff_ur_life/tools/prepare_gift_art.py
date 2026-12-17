"""The 送牛奶 / 小卡片 pictures -> resources/gifts/ (transparent, cropped).

    python tools/prepare_gift_art.py [folder with the design files]

milk.png and the three *_card.PNG are used as they are (cropped); the cat holding milk
and flowers and the milk-with-flowers icon are cut out of the design page choose.png.
Only the background around each drawing becomes transparent; their insides stay white.
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "buff_ur_life" / "resources" / "gifts"


def cut_out(img, pad=6):
    """Flood the background from the edges to transparent; crop to what is left."""
    rgb = Image.new("RGB", img.size, (255, 255, 255))
    rgb.paste(img.convert("RGBA"), mask=img.convert("RGBA").getchannel("A"))
    marker = (255, 0, 255)
    w, h = rgb.size
    for x, y in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
        if rgb.getpixel((x, y)) != marker:
            ImageDraw.floodfill(rgb, (x, y), marker, thresh=40)
    out = rgb.convert("RGBA")
    src, dst = rgb.load(), out.load()
    for y in range(h):
        for x in range(w):
            if src[x, y] == marker:
                dst[x, y] = (255, 255, 255, 0)
    box = out.getchannel("A").getbbox()
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(w, box[2] + pad), min(h, box[3] + pad))
    return out.crop(box)


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent
    OUT.mkdir(parents=True, exist_ok=True)
    cut_out(Image.open(src / "milk.png")).save(OUT / "milk.png")
    for color in ("blue", "green", "purple"):
        card = Image.open(src / f"{color}_card.PNG").convert("RGBA")
        card.crop(card.getchannel("A").getbbox()).save(OUT / f"card_{color}.png")
    page = Image.open(src / "choose.png").convert("RGB")
    cut_out(page.crop((350, 345, 775, 800))).save(OUT / "cat_with_milk.png")
    cut_out(page.crop((650, 1005, 900, 1260))).save(OUT / "milk_flowers.png")
    for p in sorted(OUT.glob("*.png")):
        print(p.name, Image.open(p).size)


if __name__ == "__main__":
    main()
