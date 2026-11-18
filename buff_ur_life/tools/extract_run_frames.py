"""把跑步的寵物 GIF 拆成一張張 PNG（resources/pets/run/），換頁時寵物會跑過畫面。

    pip install pillow
    python tools/extract_run_frames.py 跑步.gif

每一格都裁成同樣大小（所有格的聯集外框），所以播放時寵物不會抖動；
另外存一份左右翻轉的，往左換頁時用。
"""

import sys
from pathlib import Path

from PIL import Image, ImageOps

OUT = Path(__file__).resolve().parent.parent / "src" / "buff_ur_life" / "resources" / "pets" / "run"
HEIGHT = 160  # px; the strip draws it at ~56 px tall, extra for high-DPI screens


def frames(gif):
    im = Image.open(gif)
    out = []
    for i in range(im.n_frames):
        im.seek(i)
        out.append(im.convert("RGBA"))
    return out


def main(gif):
    imgs = frames(gif)
    boxes = [im.getbbox() for im in imgs]
    box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
           max(b[2] for b in boxes), max(b[3] for b in boxes))
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    for i, im in enumerate(imgs):
        im = im.crop(box)
        im = im.resize((round(im.width * HEIGHT / im.height), HEIGHT), Image.LANCZOS)
        im.save(OUT / f"right_{i}.png")
        ImageOps.mirror(im).save(OUT / f"left_{i}.png")
    print(f"{len(imgs)} frames -> {OUT}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
