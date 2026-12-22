"""크롭한 삽화 PNG들을 1장의 컨택트 시트로 묶는 유틸 (크로스플랫폼).

  exam-contact-sheet <figsDir> <outPng> [cols=3]
"""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from ._io import safe_stdio

CELL_W = 460
CELL_H = 260
MARGIN = 18


def build(figs_dir, out_png, cols=3):
    """figsDir의 PNG들을 cols열 그리드로 배치해 outPng로 저장. (W, H, 파일명들) 반환.

    PNG 가 하나도 없으면 None.
    """
    names = sorted(p.name for p in Path(figs_dir).iterdir()
                   if p.suffix.lower() == ".png")
    if not names:
        return None
    cols = max(1, cols)
    rows = math.ceil(len(names) / cols)
    W, H = cols * CELL_W, rows * CELL_H

    canvas = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    for j, name in enumerate(names):
        c, r = j % cols, j // cols
        bx, by = c * CELL_W, r * CELL_H
        img = Image.open(Path(figs_dir) / name).convert("RGB")
        iw, ih = img.size
        scale = min((CELL_W - MARGIN) / iw, (CELL_H - MARGIN) / ih)
        dw, dh = round(iw * scale), round(ih * scale)
        dx = bx + (CELL_W - dw) // 2
        dy = by + (CELL_H - dh) // 2
        canvas.paste(img.resize((dw, dh), Image.LANCZOS), (dx, dy))
        draw.rectangle([dx, dy, dx + dw - 1, dy + dh - 1],
                       outline=(230, 26, 26), width=2)

    Path(out_png).parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(out_png))
    return W, H, names


def main(argv=None):
    safe_stdio()
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2:
        print("Usage: exam-contact-sheet <figsDir> <outPng> [cols=3]", file=sys.stderr)
        return 1
    cols = int(argv[2]) if len(argv) > 2 else 3
    built = build(argv[0], argv[1], cols)
    if built is None:
        print(f"No PNG files found in {argv[0]}", file=sys.stderr)
        return 1
    W, H, names = built
    print(f"Contact sheet saved: {argv[1]} ({W}x{H}, {len(names)} figures, "
          f"row-major: {', '.join(names)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
