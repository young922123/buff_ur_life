"""把寵物動畫的 GIF 拆成 PNG，給 App 的小貓用。

    pip install pillow
    python tools/extract_transform_frames.py 變身.gif 跑跑.gif [資料夾 主頁圖]

變身.gif（例：IMG_8150）→ resources/pets/roll/：離開主頁時，主頁的大貓翻滾著變成
    左下角的小貓；回主頁時倒著播。
跑跑.gif（例：IMG_8147）→ resources/pets/hop/：在其他頁之間換頁時，左下角的小貓跑一段；
    另外存一份左右翻轉的（left_*.png），往左（上一頁）換頁時用。第一格是平常坐著的樣子。

不加後兩個參數就是賓士貓（resources/pets/roll/、hop/，主頁圖 阿奇/阿奇_正常狀態.PNG）。
其他寵物給 resources/pets/ 底下的資料夾和主頁圖，例如小狗：
    python tools/extract_transform_frames.py 小狗滾.gif 小狗跑.gif dog dog/static.png
→ resources/pets/dog/roll/、resources/pets/dog/hop/（assets.PETS 裡的 "roll" / "hop"）。

每一組都裁成同樣大小（所有格的聯集外框）。roll/frames.json 記下每一格裡貓實際
佔的範圍（0–1 的比例），App 用它把第一格對齊主頁的貓、最後一格對齊左下角坐著的貓。
"""

import json
import sys
from pathlib import Path

from PIL import Image, ImageOps

PETS = Path(__file__).resolve().parent.parent / "src" / "buff_ur_life" / "resources" / "pets"
CAT_HOME = "阿奇/阿奇_正常狀態.PNG"
HEIGHT = 320  # px; drawn at up to ~200 px tall on the home page, extra for high-DPI


def frames(gif):
    im = Image.open(gif)
    out = []
    for i in range(im.n_frames):
        im.seek(i)
        out.append(im.convert("RGBA"))
    return out


def solid_bbox(im):
    """Bounding box of the clearly visible pixels (ignores faint haze / soft shadows)."""
    return im.getchannel("A").point(lambda v: 255 if v > 128 else 0).getbbox()


def fraction(box, size):
    w, h = size
    return [box[0] / w, box[1] / h, box[2] / w, box[3] / h]


def cropped(gif):
    """All frames cut to the same box (the union of every frame) and scaled to HEIGHT."""
    imgs = frames(gif)
    boxes = [im.getbbox() for im in imgs]
    union = (min(b[0] for b in boxes), min(b[1] for b in boxes),
             max(b[2] for b in boxes), max(b[3] for b in boxes))
    out = []
    for im in imgs:
        im = im.crop(union)
        out.append(im.resize((round(im.width * HEIGHT / im.height), HEIGHT), Image.LANCZOS))
    return out


def clean(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.png"):
        old.unlink()


def main(transform_gif, hop_gif, folder="", home=CAT_HOME):
    TRANSFORM, HOP = PETS / folder / "roll", PETS / folder / "hop"
    clean(HOP)
    hop = cropped(hop_gif)
    for i, im in enumerate(hop):
        im.save(HOP / f"right_{i}.png")
        ImageOps.mirror(im).save(HOP / f"left_{i}.png")

    clean(TRANSFORM)
    info = {"frames": []}
    for i, im in enumerate(cropped(transform_gif)):
        im.save(TRANSFORM / f"{i}.png")
        info["frames"].append(fraction(solid_bbox(im), im.size))
    info["rest"] = fraction(solid_bbox(hop[0]), hop[0].size)  # the sitting corner cat
    home = PETS / home
    if home.exists():  # the big cat on the home page, where the transform starts / ends
        with Image.open(home) as im:
            info["home"] = fraction(solid_bbox(im.convert("RGBA")), im.size)
    (TRANSFORM / "frames.json").write_text(json.dumps(info, indent=1), encoding="utf8")
    print(f"{len(info['frames'])} transform frames -> {TRANSFORM}")
    print(f"{len(hop)} hop frames (+ mirrored) -> {HOP}")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 5):
        sys.exit(__doc__)
    main(*sys.argv[1:])
