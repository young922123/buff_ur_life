"""Cut the flying-milk GIF (送出熱牛奶 / 小卡片) into frames for the gift screens.

    python tools/extract_milk_fly.py milk_fly.gif [src/buff_ur_life/resources/gifts/milk_fly]

All frames are cropped with one box (the union of every frame's drawing), so the
bottle's own movement in the GIF (shrink, wings, rising) is kept. frames.json records,
as fractions of that box, where frame 0's bottle is (the app lines it up with the milk
picture the user just tapped) and where the last frame's drawing is (it keeps flying up
from there until it has left the screen).
"""

import json
import sys
from pathlib import Path

from PIL import Image, ImageSequence

ROOT = Path(__file__).resolve().parent.parent
SCALE = 0.5  # the GIF is drawn big (the bottle ~620 px tall); half is plenty


def main():
    gif = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "src/buff_ur_life/resources/gifts/milk_fly"
    source = Image.open(gif)
    frames = [f.convert("RGBA") for f in ImageSequence.Iterator(source)]
    durations = [f.info.get("duration", 60) for f in ImageSequence.Iterator(Image.open(gif))]
    boxes = [f.getchannel("A").getbbox() for f in frames]
    pad = 4
    union = [max(0, min(b[0] for b in boxes) - pad), max(0, min(b[1] for b in boxes) - pad),
             min(frames[0].width, max(b[2] for b in boxes) + pad),
             min(frames[0].height, max(b[3] for b in boxes) + pad)]
    w, h = union[2] - union[0], union[3] - union[1]
    size = (round(w * SCALE), round(h * SCALE))
    out.mkdir(parents=True, exist_ok=True)
    for i, frame in enumerate(frames):
        frame.crop(union).resize(size, Image.LANCZOS).save(out / f"{i}.png")

    def fraction(box):
        return [(box[0] - union[0]) / w, (box[1] - union[1]) / h,
                (box[2] - union[0]) / w, (box[3] - union[1]) / h]

    info = {
        "count": len(frames),
        "frame_time": round(sum(durations) / len(durations) / 1000, 3),
        # frame 0's bottle / the last frame's drawing inside the cropped frame:
        # (left, top, right, bottom), 0..1
        "bottle": fraction(boxes[0]),
        "last": fraction(boxes[-1]),
    }
    (out / "frames.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(f"wrote {len(frames)} frames to {out}: {info}")


if __name__ == "__main__":
    main()
