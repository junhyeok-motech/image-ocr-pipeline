"""scan-clean: 스캔 시험지에서 필기 제거.

파이프라인 (최소 구성):
  1. OCR로 인쇄 글자 박스 추출 → 보호 영역
  2. 보호 영역 밖의 어두운 픽셀 = 필기 → 마스크
  3. 마스크 영역을 원안(blank) 픽셀 또는 흰색으로 채움

설정은 config.yaml, CLI 인자가 있으면 그게 우선.
처리 완료한 파일은 <scans>/<name>.done 마커를 남기고 다음 실행 때 건너뜀.
"""
import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import yaml

from exam_docx._io import emit_json, read_text_any, safe_stdio

from . import __version__

EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}

DEFAULTS = {
    "scans": "scans",       # 스캔 들어오는 폴더
    "out": "cleaned",       # 결과 폴더
    "blank": None,          # 원안 이미지 (없으면 흰색 채움)
    "concurrency": 2,       # 동시 처리 수
    "dark": 160,            # 어두운 픽셀 임계값
    "pad": 2,               # 보호 박스 여유 px
    "force": False,         # .done 무시하고 전부 재처리
}

_engine = None
_blank = None


def _imread(path):
    """한글 등 비ASCII 경로에서도 동작하는 imread (Windows cv2.imread 한계 우회)"""
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _imwrite(path, img):
    ok, buf = cv2.imencode(Path(path).suffix, img)
    if not ok:
        return False
    buf.tofile(str(path))
    return True


def _init(blank_path):
    """워커 프로세스마다 OCR 엔진·원안 1회 로드"""
    global _engine, _blank
    safe_stdio()  # 워커는 별도 프로세스라 다시 적용해야 로그 인코딩이 섞이지 않음
    from rapidocr import RapidOCR
    _engine = RapidOCR()
    _blank = _imread(blank_path) if blank_path else None


def ocr_boxes(img):
    result = _engine(img)
    boxes = []
    if result is not None and result.boxes is not None:
        for pts in result.boxes:
            pts = np.array(pts, dtype=np.int32)
            x1, y1 = pts.min(axis=0)
            x2, y2 = pts.max(axis=0)
            boxes.append((int(x1), int(y1), int(x2), int(y2)))
    return boxes


def clean_one(img, dark_thr, pad):
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    protect = np.zeros((h, w), np.uint8)
    boxes = ocr_boxes(img)
    for x1, y1, x2, y2 in boxes:
        cv2.rectangle(protect, (x1 - pad, y1 - pad), (x2 + pad, y2 + pad), 255, -1)

    dark = (gray < dark_thr).astype(np.uint8) * 255
    ink = cv2.bitwise_and(dark, cv2.bitwise_not(protect))
    ink = cv2.dilate(ink, np.ones((3, 3), np.uint8), iterations=1)

    out = img.copy()
    blank = _blank
    if blank is not None:
        if blank.shape[:2] != (h, w):
            blank = cv2.resize(blank, (w, h), interpolation=cv2.INTER_AREA)
        out[ink > 0] = blank[ink > 0]
    else:
        out[ink > 0] = 255

    removed_pct = float(ink.sum() / 255) / (h * w) * 100
    return out, {"boxes": len(boxes), "ink_removed_pct": round(removed_pct, 2)}


def _work(args):
    """워커: (src, dst, dark, pad) → 결과 dict. 성공 시 .done 마커 생성"""
    src, dst, dark, pad = args
    try:
        img = _imread(src)
        if img is None:
            raise ValueError("cannot read")
        out, stats = clean_one(img, dark, pad)
        if not _imwrite(dst, out):
            raise ValueError("cannot write")
        src.with_suffix(src.suffix + ".done").touch()
        return {"in": src.name, "out": dst.name, **stats}
    except Exception as e:
        return {"in": src.name, "error": str(e)}


def load_config(path):
    cfg = dict(DEFAULTS)
    p = Path(path)
    if p.exists():
        cfg.update(yaml.safe_load(read_text_any(p)) or {})
    return cfg


def main(argv=None):
    safe_stdio()
    p = argparse.ArgumentParser(prog="scan-clean", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-c", "--config", default="config.yaml", help="설정 파일 (기본 config.yaml)")
    p.add_argument("--scans", help="스캔 폴더")
    p.add_argument("--out", help="출력 폴더")
    p.add_argument("--blank", help="원안 이미지")
    p.add_argument("--concurrency", type=int)
    p.add_argument("--dark", type=int)
    p.add_argument("--pad", type=int)
    p.add_argument("--force", action="store_true", help=".done 무시하고 전부 재처리")
    p.add_argument("--json", action="store_true", help="요약 JSON만 stdout으로 출력")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)

    cfg = load_config(a.config)
    for k in ("scans", "out", "blank", "concurrency", "dark", "pad"):
        v = getattr(a, k)
        if v is not None:
            cfg[k] = v
    if a.force:
        cfg["force"] = True

    src_dir = Path(cfg["scans"])
    out_dir = Path(cfg["out"])
    if not src_dir.is_dir():
        print(json.dumps({"error": "scans dir not found", "path": str(src_dir)}, ensure_ascii=True), file=sys.stderr)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)

    all_files = sorted(f for f in src_dir.iterdir() if f.suffix.lower() in EXTS)
    todo = [f for f in all_files
            if cfg["force"] or not f.with_suffix(f.suffix + ".done").exists()]
    skipped = len(all_files) - len(todo)

    report = {"total": len(all_files), "todo": len(todo), "processed": 0, "failed": 0,
              "skipped": skipped, "elapsed_s": 0, "out": str(out_dir), "files": []}
    log = sys.stderr  # 진행 로그는 stderr, stdout은 --json 요약 전용
    print(f"[start] total={len(all_files)} todo={len(todo)} skipped={skipped} "
          f"concurrency={cfg['concurrency']}", file=log)

    t0 = time.time()
    if todo:
        n = len(todo)
        jobs = [(f, out_dir / (f.stem + ".png"), cfg["dark"], cfg["pad"]) for f in todo]
        with ProcessPoolExecutor(max_workers=max(1, int(cfg["concurrency"])),
                                 initializer=_init, initargs=(cfg["blank"],)) as ex:
            for i, r in enumerate(ex.map(_work, jobs), 1):
                report["files"].append(r)
                elapsed = time.time() - t0
                eta = elapsed / i * (n - i)
                if "error" in r:
                    report["failed"] += 1
                    status = f"FAIL {r['error']}"
                else:
                    report["processed"] += 1
                    status = f"ok boxes={r['boxes']} ink={r['ink_removed_pct']}%"
                print(f"[{i}/{n}] {r['in']} {status}  elapsed={elapsed:.0f}s eta={eta:.0f}s",
                      file=log, flush=True)

    report["elapsed_s"] = round(time.time() - t0, 1)
    print(f"[done] processed={report['processed']} failed={report['failed']} "
          f"skipped={skipped} elapsed={report['elapsed_s']}s", file=log)
    if a.json:
        emit_json(report)
    return 0 if report["failed"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
