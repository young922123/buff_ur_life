"""Turn the 情緒 page drawings into transparent PNGs in resources/mood/.

    python tools/prepare_mood_art.py <folder with the IMG_10xx.PNG drawings>

The drawings are on white. The jar is only an outline, so all of its white goes (you
see the marbles inside it); the marbles, the trash can and the paper balls keep their
own fills, and only the white around them (flood-filled from the edges) is removed.
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "buff_ur_life" / "resources" / "mood"

ART = {  # source file -> (output name, how to clear the white)
    "IMG_1048.PNG": ("jar.png", "all"),
    "IMG_1049.PNG": ("marble_1.png", "outside"),
    "IMG_1050.PNG": ("marble_2.png", "outside"),
    "IMG_1051.PNG": ("marble_3.png", "outside"),
    "IMG_1052.PNG": ("marble_4.png", "outside"),
    "IMG_1056.PNG": ("trashcan.png", "outside"),
    "IMG_1057.PNG": ("paper_1.png", "outside"),
    "IMG_1058.PNG": ("paper_2.png", "outside"),
}
WHITE = 235  # anything this light (in every channel) counts as the paper


def clear_all(img):
    """Every near-white pixel becomes transparent; light-grey edges fade out smoothly."""
    out = img.convert("RGBA")
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            r, g, b, a = px[x, y]
            light = min(r, g, b)
            if light >= WHITE:
                px[x, y] = (r, g, b, 0)
            elif light > 150:  # anti-aliased edge of a line
                px[x, y] = (r, g, b, round(255 * (WHITE - light) / (WHITE - 150)))
    return out


def clear_outside(img):
    """Only the white connected to the picture's border becomes transparent."""
    rgb = img.convert("RGB")
    marker = (255, 0, 255)
    w, h = rgb.size
    for x, y in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
                 (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]:
        if min(rgb.getpixel((x, y))) >= WHITE:
            ImageDraw.floodfill(rgb, (x, y), marker, thresh=40)
    out = img.convert("RGBA")
    src, dst = rgb.load(), out.load()
    for y in range(h):
        for x in range(w):
            if src[x, y] == marker:
                r, g, b, _ = dst[x, y]
                dst[x, y] = (r, g, b, 0)
    return out


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (out_name, mode) in ART.items():
        img = Image.open(folder / name)
        art = clear_all(img) if mode == "all" else clear_outside(img)
        art = art.crop(art.getchannel("A").getbbox())
        art.save(OUT / out_name)
        print(f"{name} -> mood/{out_name} {art.size}")


if __name__ == "__main__":
    main()
