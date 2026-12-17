"""Cut a pet's 被摸 (petted) GIF into frames for the home page.

    python tools/extract_petted.py petted.GIF [src/buff_ur_life/resources/pets/petted]

All frames are cropped with one box (the union of every frame's drawing, heart
included), so the pet stays put. frames.json records, as fractions of that box, where
frame 0's pet is: the app lines it up with the pet's normal picture on the home page.
"""

import json
import sys
from pathlib import Path

from PIL import Image, ImageSequence

ROOT = Path(__file__).resolve().parent.parent


def ink_box(frame):
    """Bounds of the drawing (anything not transparent and not near-white)."""
    rgba = frame.convert("RGBA")
    dark = rgba.convert("L").point(lambda v: 255 if v < 200 else 0)
    alpha = rgba.getchannel("A").point(lambda a: 255 if a > 40 else 0)
    from PIL import ImageChops
    return ImageChops.multiply(dark, alpha).getbbox() or (0, 0, *rgba.size)


def main():
    gif = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "src/buff_ur_life/resources/pets/petted"
    source = Image.open(gif)
    frames = [f.convert("RGBA") for f in ImageSequence.Iterator(source)]
    durations = [f.info.get("duration", 100) for f in ImageSequence.Iterator(Image.open(gif))]
    alpha_boxes = [f.getchannel("A").getbbox() for f in frames]
    union = [min(b[0] for b in alpha_boxes), min(b[1] for b in alpha_boxes),
             max(b[2] for b in alpha_boxes), max(b[3] for b in alpha_boxes)]
    pad = 4
    union = [max(0, union[0] - pad), max(0, union[1] - pad),
             min(frames[0].width, union[2] + pad), min(frames[0].height, union[3] + pad)]
    out.mkdir(parents=True, exist_ok=True)
    for i, frame in enumerate(frames):
        frame.crop(union).save(out / f"{i}.png")
    cat = ink_box(frames[0])
    w, h = union[2] - union[0], union[3] - union[1]
    info = {
        "count": len(frames),
        "frame_time": round(sum(durations) / len(durations) / 1000, 3),
        # frame 0's pet inside the cropped frame: (left, top, right, bottom), 0..1
        "pet": [(cat[0] - union[0]) / w, (cat[1] - union[1]) / h,
                (cat[2] - union[0]) / w, (cat[3] - union[1]) / h],
    }
    (out / "frames.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(f"wrote {len(frames)} frames to {out}: {info}")


if __name__ == "__main__":
    main()
