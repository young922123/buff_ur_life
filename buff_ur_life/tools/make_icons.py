"""Build every app icon Briefcase needs from the loading-screen artwork.

    python tools/make_icons.py [src/buff_ur_life/resources/Loading畫面.PNG]

Follows https://tutorial.beeware.org/tutorial/topics/custom-icons/ :
writes icons/buff_ur_life*.png / .ico / .icns (pyproject: icon = "icons/buff_ur_life").
Big icons show the cat + "Buff ur Life"; small ones (< 96 px) only the cat,
because the lettering would be unreadable.
"""

import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
NAME = "buff_ur_life"
OUT = ROOT / "icons"
RUNTIME = ROOT / "src" / NAME / "resources"  # window / taskbar icon in `briefcase dev`
BG = (255, 255, 255, 255)
SMALL = 96  # below this size: cat only


def ink_box(img, threshold=200):
    """Bounding box of the dark (drawn) pixels."""
    gray = img.convert("L").point(lambda v: 255 if v < threshold else 0)
    return gray.getbbox()


def split_cat(img, box):
    """Cut the logo into (cat, logo) by finding the empty rows between cat and text."""
    gray = img.convert("L").crop(box).point(lambda v: 255 if v < 200 else 0)
    w, h = gray.size
    rows = [gray.crop((0, y, w, y + 1)).getbbox() is not None for y in range(h)]
    # the longest blank run in the lower half separates the whiskers from the lettering
    best, start = (0, h), None
    for y in range(h // 3, h):
        if not rows[y] and start is None:
            start = y
        elif rows[y] and start is not None:
            if y - start > best[1] - best[0] or best == (0, h):
                best = (start, y)
            start = None
    cut = box[1] + best[0]
    cat = img.crop((box[0], box[1], box[2], cut))
    cat = cat.crop(ink_box(cat))
    return cat, img.crop(box)


def to_alpha(art):
    """Black-on-white artwork -> black with transparency (for adaptive icons)."""
    lum = art.convert("L")
    alpha = ImageChops.invert(lum)
    out = Image.new("RGBA", art.size, (0, 0, 0, 0))
    out.putalpha(alpha)
    return out


def place(art, size, fill, background=BG, transparent=False):
    """`art` scaled to `fill` of a size x size square, centred."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0) if transparent else background)
    scale = fill * size / max(art.size)
    w, h = max(1, round(art.width * scale)), max(1, round(art.height * scale))
    piece = art.resize((w, h), Image.LANCZOS)
    if transparent:
        piece = to_alpha(piece)
        canvas.alpha_composite(piece, ((size - w) // 2, (size - h) // 2))
    else:
        canvas.paste(piece.convert("RGBA"), ((size - w) // 2, (size - h) // 2))
    return canvas


def round_mask(img):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, img.width - 1, img.height - 1), fill=255)
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else RUNTIME / "Loading畫面.PNG"
    img = Image.open(src).convert("RGB")
    cat, logo = split_cat(img, ink_box(img))
    OUT.mkdir(exist_ok=True)

    def square(size, fill=0.84):
        return place(cat if size < SMALL else logo, size, fill)

    def save(img, suffix):
        img.save(OUT / f"{NAME}{suffix}.png")

    for size in (16, 32, 64, 128, 256, 512):  # Linux (+ general)
        save(square(size), f"-{size}")
    for size in (20, 29, 40, 58, 60, 76, 80, 87, 120, 152, 167, 180, 640, 1024, 1280, 1920):
        save(square(size).convert("RGB"), f"-{size}")  # iOS: no transparency allowed
    for size in (48, 72, 96, 144, 192):  # Android launcher
        save(square(size), f"-square-{size}")
        save(round_mask(square(size, 0.70)), f"-round-{size}")
    for size in (320, 480, 640, 960, 1280):  # Android splash screen
        save(square(size, 0.60), f"-square-{size}")
    for size in (108, 162, 216, 324, 432):  # Android adaptive foreground (safe zone ~61%)
        save(place(logo, size, 0.56, transparent=True), f"-adaptive-{size}")

    base = square(1024)
    base.save(OUT / f"{NAME}.png")
    ico_sizes = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256)]
    big = square(256)
    frames = [square(w) for w, _ in ico_sizes[:-1]]  # small sizes: the cat-only art
    big.save(OUT / f"{NAME}.ico", sizes=ico_sizes, append_images=frames)
    base.save(OUT / f"{NAME}.icns")

    # runtime icon for the window / taskbar when run with `briefcase dev`
    big.save(RUNTIME / f"{NAME}.ico", sizes=ico_sizes, append_images=frames)
    square(256).save(RUNTIME / f"{NAME}.png")
    print(f"wrote icons to {OUT}")


if __name__ == "__main__":
    main()
