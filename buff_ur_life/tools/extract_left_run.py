"""Make a pet's run-left frames (hop/left_*.png) from a GIF drawn running left.

    python tools/extract_left_run.py IMG_8255.gif [src/buff_ur_life/resources/pets/hop]

The GIF's first frame is the pet sitting, the same pose as hop/right_0.png; every GIF
frame is scaled and moved the way that makes its sitting pose land exactly on
right_0's, and drawn on a canvas the size of the right frames. So the pet keeps its
size and spot when it runs left, and sits down where it started.
"""

import sys
from pathlib import Path

from PIL import Image, ImageSequence

ROOT = Path(__file__).resolve().parent.parent


def main():
    gif = Path(sys.argv[1])
    folder = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "src/buff_ur_life/resources/pets/hop"
    frames = [f.convert("RGBA") for f in ImageSequence.Iterator(Image.open(gif))]
    reference = Image.open(folder / "right_0.png").convert("RGBA")
    gb = frames[0].getchannel("A").getbbox()  # the sitting pet in the GIF
    rb = reference.getchannel("A").getbbox()  # ...and in right_0
    scale = (rb[3] - rb[1]) / (gb[3] - gb[1])
    for i, frame in enumerate(frames):
        size = (round(frame.width * scale), round(frame.height * scale))
        scaled = frame.resize(size, Image.LANCZOS)
        canvas = Image.new("RGBA", reference.size, (0, 0, 0, 0))
        canvas.alpha_composite(scaled, (round(rb[0] - gb[0] * scale), round(rb[1] - gb[1] * scale)))
        canvas.save(folder / f"left_{i}.png")
    print(f"wrote {len(frames)} frames to {folder} (scale {scale:.3f})")


if __name__ == "__main__":
    main()
