"""PDF 페이지 렌더링·그림 크롭 유틸 (크로스플랫폼).

macOS 전용 pdf_tools.js(PDFKit/osascript)를 pypdfium2 + Pillow로 대체.
사용법은 원본 JS와 동일:

  exam-pdf-tools render <pdfPath> <outDir> [width=1600] [height=2266]
  exam-pdf-tools crop <srcPng> <dstPng> <xFrac> <yFrac> <wFrac> <hFrac> [whiteRects...]

whiteRects: 크롭 결과 기준 좌상단 정규화 x y w h 를 4개씩 나열 (여러 개면 이어서).
  예: 0.0 0.0 0.22 0.11        (JSON '[[0.0,0.0,0.22,0.11]]' 형식도 허용)
"""
import re
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageDraw

from ._io import safe_stdio


def render(pdf_path, out_dir, width=1600, height=2266):
    """PDF 전 페이지를 (width x height) 박스에 맞춰 정방향 PNG로 렌더링. 페이지 수 반환."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        count = len(pdf)
        for i in range(count):
            page = pdf[i]
            w_pt, h_pt = page.get_size()
            scale = min(width / w_pt, height / h_pt)
            bitmap = page.render(scale=scale, rotation=0)
            img = bitmap.to_pil().convert("RGB")
            img.save(out / f"page_{i + 1}.png")
    finally:
        pdf.close()
    print(f"Rendered {count} pages to {out}")
    return count


def crop(src_png, dst_png, x_frac, y_frac, w_frac, h_frac, white_rects=None):
    """정규화 좌표로 크롭하고, white_rects 영역(크롭 결과 기준)을 흰색으로 지움."""
    img = Image.open(str(src_png)).convert("RGB")
    W, H = img.size
    x = round(W * x_frac)
    y = round(H * y_frac)
    cw = round(W * w_frac)
    ch = round(H * h_frac)
    out = img.crop((x, y, x + cw, y + ch))
    if white_rects:
        draw = ImageDraw.Draw(out)
        for rx_f, ry_f, rw_f, rh_f in white_rects:
            rx = round(cw * rx_f)
            ry = round(ch * ry_f)
            rw = round(cw * rw_f)
            rh = round(ch * rh_f)
            draw.rectangle([rx, ry, rx + rw - 1, ry + rh - 1], fill=(255, 255, 255))
    Path(dst_png).parent.mkdir(parents=True, exist_ok=True)
    out.save(str(dst_png))
    print(f"Cropped {dst_png} ({cw}x{ch})")
    return cw, ch


def parse_white_rects(args):
    """whiteRects 인자 파싱. 셸마다 따옴표·쉼표 처리가 달라 형식을 가리지 않는다.

    '[[0,0,0.2,0.1]]' (JSON) / 0,0,0.2,0.1 / 0 0 0.2 0.1 0.5 0.5 0.1 0.1 모두 허용.
    숫자가 4의 배수가 아니면 None.
    """
    nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", " ".join(args))]
    if len(nums) % 4:
        return None
    return [nums[i:i + 4] for i in range(0, len(nums), 4)]


def main(argv=None):
    safe_stdio()
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("Usage: exam-pdf-tools <render|crop> ...", file=sys.stderr)
        return 1
    cmd = argv[0]
    if cmd == "render":
        if len(argv) < 3:
            print("Usage: exam-pdf-tools render <pdfPath> <outDir> [width=1600] [height=2266]",
                  file=sys.stderr)
            return 1
        pdf_path, out_dir = argv[1], argv[2]
        w = int(argv[3]) if len(argv) > 3 else 1600
        h = int(argv[4]) if len(argv) > 4 else 2266
        render(pdf_path, out_dir, w, h)
    elif cmd == "crop":
        if len(argv) < 7:
            print("Usage: exam-pdf-tools crop <srcPng> <dstPng> <xFrac> <yFrac> <wFrac> <hFrac> [whiteRects...]",
                  file=sys.stderr)
            return 1
        src, dst = argv[1], argv[2]
        x, y, w, h = (float(v) for v in argv[3:7])
        rects = parse_white_rects(argv[7:])
        if rects is None:
            print("whiteRects: 숫자가 4개씩(x y w h) 이어야 합니다", file=sys.stderr)
            return 1
        crop(src, dst, x, y, w, h, rects)
    else:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
