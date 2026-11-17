"""把設計稿 PDF 裡的原始圖片（含透明背景）全部匯出成 PNG。

    pip install pymupdf
    python tools/extract_assets.py 期末專案.pdf out/

會輸出 out/p<頁>_<編號>.png，以及 out/index.txt（每張圖在第幾頁、位置、大小），
再把要用的圖改名放進 src/buff_ur_life/resources/（檔名見 src/buff_ur_life/assets.py）。
"""

import sys
from pathlib import Path

import fitz  # PyMuPDF


def main(pdf, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf)
    seen = {}
    lines = []
    for page in doc:
        for info in page.get_images(full=True):
            xref, smask = info[0], info[1]
            rects = page.get_image_rects(xref)
            where = ", ".join(f"({r.x0:.0f},{r.y0:.0f})-({r.x1:.0f},{r.y1:.0f})" for r in rects)
            if xref in seen:
                lines.append(f"page {page.number + 1}: same as {seen[xref]} at {where}")
                continue
            pix = fitz.Pixmap(doc, xref)
            if smask:  # 透明遮罩 -> 合成成有 alpha 的 PNG
                pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
            if pix.n - pix.alpha >= 4:  # CMYK -> RGB
                pix = fitz.Pixmap(fitz.csRGB, pix)
            name = f"p{page.number + 1:02d}_{xref}.png"
            pix.save(out / name)
            seen[xref] = name
            lines.append(f"page {page.number + 1}: {name} {pix.width}x{pix.height} at {where}")
    (out / "index.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
