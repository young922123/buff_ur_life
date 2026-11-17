"""從設計稿 PDF 產生 App 用的圖片（src/buff_ur_life/resources/）。

    pip install pymupdf pillow numpy
    python tools/build_assets.py 期末專案.pdf

圖片都是設計稿裡的原圖：嵌入的 PNG 直接取出；設計稿裡是向量的
（語音輸入的麥克風、第 44 頁的白線貓）就把那一塊高解析度算繪出來，再去掉背景色。
"""

import sys
from collections import deque
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "src" / "buff_ur_life" / "resources"


def embedded(doc, page_no, rect_x0):
    """The embedded image on page `page_no` whose left edge is near x = rect_x0."""
    page = doc[page_no - 1]
    for info in page.get_images(full=True):
        xref, smask = info[0], info[1]
        for r in page.get_image_rects(xref):
            if abs(r.x0 - rect_x0) < 3:
                pix = pymupdf.Pixmap(doc, xref)
                if smask:
                    pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(doc, smask))
                mode = "RGBA" if pix.alpha else "RGB"
                return Image.frombytes(mode, (pix.width, pix.height), pix.samples).convert("RGBA")
    raise LookupError(f"no image at x={rect_x0} on page {page_no}")


def render(doc, page_no, clip, zoom=6):
    pix = doc[page_no - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom),
                                      clip=pymupdf.Rect(*clip), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def lines_on_background(img, ink=(255, 255, 255)):
    """Light line art on a flat colored background -> ink-colored lines with alpha.

    The background color is read from the top-left pixel.
    """
    a = np.asarray(img, dtype=float)
    bg = a[0, 0]
    ink = np.array(ink, float)
    t = ((a - bg) @ (ink - bg)) / ((ink - bg) @ (ink - bg))
    alpha = (np.clip(t, 0, 1) * 255).astype(np.uint8)
    out = np.zeros((*alpha.shape, 4), np.uint8)
    out[..., :3] = ink
    out[..., 3] = alpha
    return trim(Image.fromarray(out))


def largest_shape(img, bg, tolerance=28, grow=2):
    """Cut the biggest non-background shape out of a flat background (keeps its colors)."""
    a = np.asarray(img.convert("RGB"), dtype=int)
    fg = np.abs(a - np.array(bg)).sum(axis=2) > tolerance
    mask = fg.copy()
    for _ in range(grow):  # close tiny gaps so the shape is one piece
        mask[1:] |= mask[:-1]
        mask[:-1] |= mask[1:]
        mask[:, 1:] |= mask[:, :-1]
        mask[:, :-1] |= mask[:, 1:]
    keep = biggest_component(mask) & fg
    out = np.dstack([a.astype(np.uint8), (keep * 255).astype(np.uint8)])
    return trim(Image.fromarray(out, "RGBA"))


def largest_opaque_shape(img):
    """Keep only the biggest piece of a transparent image (drops bits of neighbours)."""
    a = np.array(img)
    solid = a[..., 3] > 20
    mask = solid.copy()
    for _ in range(3):
        mask[1:] |= mask[:-1]
        mask[:-1] |= mask[1:]
        mask[:, 1:] |= mask[:, :-1]
        mask[:, :-1] |= mask[:, 1:]
    a[..., 3] = np.where(biggest_component(mask), a[..., 3], 0)
    return trim(Image.fromarray(a, "RGBA"))


def biggest_component(mask):
    labels = np.zeros(mask.shape, int)
    best, best_size, n = 0, 0, 0
    h, w = mask.shape
    for y, x in zip(*np.nonzero(mask)):
        if labels[y, x]:
            continue
        n += 1
        labels[y, x] = n
        queue, size = deque([(y, x)]), 0
        while queue:
            cy, cx = queue.popleft()
            size += 1
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not labels[ny, nx]:
                    labels[ny, nx] = n
                    queue.append((ny, nx))
        if size > best_size:
            best, best_size = n, size
    return labels == best


def dark_on_white(img):
    """A dark icon on a white background -> same icon with a transparent background."""
    a = np.asarray(img.convert("RGB"), dtype=float)
    lum = a.mean(axis=2)
    ink = a[lum == lum.min()][0]
    alpha = np.clip((255 - lum) / max(255 - lum.min(), 1), 0, 1) * 255
    out = np.zeros((*lum.shape, 4), np.uint8)
    out[..., :3] = ink
    out[..., 3] = alpha.astype(np.uint8)
    return trim(Image.fromarray(out))


def trim(img, pad=4):
    box = img.split()[3].point(lambda v: 255 if v > 8 else 0).getbbox()
    img = img.crop(box)
    canvas = Image.new("RGBA", (img.width + pad * 2, img.height + pad * 2))
    canvas.paste(img, (pad, pad))
    return canvas


def main(pdf):
    doc = pymupdf.open(pdf)
    (OUT / "pets").mkdir(parents=True, exist_ok=True)
    (OUT / "icons").mkdir(parents=True, exist_ok=True)
    saved = {}

    def save(img, name):
        img.save(OUT / name)
        saved[name] = img.size

    # 底部導覽列的四個圖示（每一頁都一樣，取第 13 頁）
    for x0, name in ((118, "home"), (237, "schedule"), (485, "mood"), (605, "settings")):
        save(trim(embedded(doc, 13, x0)), f"icons/{name}.png")

    # 寵物插畫
    save(trim(embedded(doc, 13, 253)), "pets/tuxedo_sit.png")  # 坐著的賓士貓
    save(trim(embedded(doc, 1, 277)), "pets/gray_stretch.png")  # 往下伸懶腰的灰白貓
    save(trim(embedded(doc, 3, 197)), "pets/gray_lying.png")  # 翻肚子的灰白貓
    # 第 14 頁是一張有三隻貓的圖，右邊那隻伸懶腰的賓士貓（不含下面的「抖音」字）
    sheet = embedded(doc, 14, -2)
    stretch = sheet.crop((452, 404, 796, 1060))
    save(largest_opaque_shape(stretch), "pets/tuxedo_stretch.png")
    # 第 45 頁是整張手繪稿：把鸚鵡從底色上剪下來
    page45 = embedded(doc, 45, -13).crop((290, 110, 650, 610))
    save(largest_shape(page45, (237, 241, 242)), "pets/parrot.png")
    # 第 44 頁的白線貓（向量）：算繪後去掉深藍底色
    save(lines_on_background(render(doc, 44, (240, 170, 585, 430), zoom=4)),
         "pets/line_cat.png")

    # 語音輸入的麥克風（向量，白線在橘色圓上）
    save(lines_on_background(render(doc, 2, (380, 470, 432, 540), zoom=8)), "icons/mic.png")
    # 編輯鈕：第 18 頁那張圖的第一個（灰色）鉛筆
    edits = embedded(doc, 18, 644)
    save(dark_on_white(edits.crop((0, 0, edits.width // 4, edits.height))), "icons/edit.png")

    for name, size in saved.items():
        print(f"{name}: {size[0]}x{size[1]}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
