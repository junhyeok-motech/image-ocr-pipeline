"""exam-preprocess: 시험지 PDF OCR 전처리 (토큰 최적화의 1단계).

LLM이 페이지 이미지를 처음부터 읽는 대신, 로컬 OCR로 미리 뽑아둔
텍스트 초안 + 신뢰도 + 그림 후보 영역을 소비하게 하기 위한 CLI.

  exam-preprocess <pdf> [--out DIR] [--config config.yaml] [--limit N] [--force] [--json]

출력 (out/<pdf-stem>/):
  page_N.png   렌더링된 페이지
  page_N.json  {lines: [{text, box, conf}], low_conf: [...], figures: [...]}
  summary.json 전체 요약 (confidence 통계, 그림 후보 수, 경과 시간)
  .done        완료 마커 (--force 로 무시)

stdout은 --json 요약 전용, 진행 로그는 stderr.
"""
import argparse
import contextlib
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import yaml

from . import pdf_tools
from ._io import emit_json, safe_stdio

DEFAULTS = {
    "out": "exam_out",        # 전처리 결과 폴더
    "render_width": 1600,
    "render_height": 2266,
    "conf_threshold": 0.85,   # 이 미만이면 저신뢰(확대 검증 대상)로 플래그
    "fig_min_area": 0.005,    # 페이지 면적 대비 그림 후보 최소 비율
    "ocr_lang": "korean",     # OCR 인식 언어 (korean/ch/en/japan ...)
    "models": {
        "vision": "Gemini Hydrogen",     # 이미지 판독·검수용 하위 모델
        "answer": "Gemini Neon (High)",  # 정답·해설 작성·검증용 상위 모델
    },
}


def make_engine(lang="korean"):
    """언어별 RapidOCR 엔진 생성. 한국어 등 비중국어 모델은 첫 실행 시 1회 다운로드."""
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
    if lang in (None, "", "ch", "default"):
        return RapidOCR()
    return RapidOCR(params={
        "Rec.lang_type": getattr(LangRec, lang.upper()),
        "Rec.ocr_version": OCRVersion.PPOCRV4,
        "Rec.model_type": ModelType.MOBILE,
    })


def load_config(path="config.yaml"):
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    p = Path(path)
    if p.exists():
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        exam = raw.get("exam") or {}
        for k, v in exam.items():
            if k == "models" and isinstance(v, dict):
                cfg["models"].update(v)
            else:
                cfg[k] = v
    return cfg


def imread_unicode(path):
    """한글 등 비ASCII 경로에서도 동작하는 imread (Windows cv2.imread 한계 우회)."""
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def detect_figures(img, text_boxes, min_area_frac):
    """텍스트 박스를 제외한 영역에서 그림(삽화·그래프·표) 후보 사각형을 찾는다.

    반환: 정규화 [x, y, w, h] 리스트 (exam-pdf-tools crop 인자로 바로 사용 가능)
    """
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    content = (gray < 200).astype(np.uint8) * 255

    mask = np.zeros((h, w), np.uint8)
    for x1, y1, x2, y2 in text_boxes:
        cv2.rectangle(mask, (max(0, x1 - 4), max(0, y1 - 4)),
                      (min(w, x2 + 4), min(h, y2 + 4)), 255, -1)
    nontext = cv2.bitwise_and(content, cv2.bitwise_not(mask))
    nontext = cv2.morphologyEx(nontext, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))

    contours, _ = cv2.findContours(nontext, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    figs = []
    for c in contours:
        x, y, cw, ch = cv2.boundingRect(c)
        if (cw * ch) / (w * h) >= min_area_frac:
            figs.append([round(x / w, 4), round(y / h, 4),
                         round(cw / w, 4), round(ch / h, 4)])
    figs.sort(key=lambda r: (r[1], r[0]))
    return figs


def ocr_page(engine, img, conf_threshold, fig_min_area):
    result = engine(img)
    lines = []
    boxes = []
    if result is not None and result.boxes is not None:
        for pts, txt, score in zip(result.boxes, result.txts, result.scores):
            pts = np.array(pts, dtype=np.int32)
            x1, y1 = pts.min(axis=0)
            x2, y2 = pts.max(axis=0)
            box = [int(x1), int(y1), int(x2), int(y2)]
            boxes.append(box)
            lines.append({"text": str(txt), "box": box, "conf": round(float(score), 4)})
    low_conf = [i for i, ln in enumerate(lines) if ln["conf"] < conf_threshold]
    figures = detect_figures(img, boxes, fig_min_area)
    return lines, low_conf, figures


def preprocess(pdf_path, cfg, limit=None, force=False, log=sys.stderr):
    pdf_path = Path(pdf_path)
    out_dir = Path(cfg["out"]) / pdf_path.stem
    done_marker = out_dir / ".done"
    if done_marker.exists() and not force:
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        summary["skipped"] = True
        print(f"[skip] already done: {out_dir}", file=log)
        return summary

    t0 = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    with contextlib.redirect_stdout(log):  # stdout은 --json 요약 전용
        n_pages = pdf_tools.render(pdf_path, out_dir, cfg["render_width"], cfg["render_height"])
    pages = sorted(out_dir.glob("page_*.png"),
                   key=lambda p: int(p.stem.split("_")[1]))
    if limit:
        pages = pages[:limit]

    engine = make_engine(cfg["ocr_lang"])

    total_lines = 0
    total_low = 0
    total_figs = 0
    confs = []
    page_reports = []
    for i, png in enumerate(pages, 1):
        img = imread_unicode(png)
        if img is None:
            raise ValueError(f"cannot read rendered page: {png}")
        lines, low_conf, figures = ocr_page(engine, img, cfg["conf_threshold"],
                                            cfg["fig_min_area"])
        page_json = {
            "page": i,
            "image": png.name,
            "size": [img.shape[1], img.shape[0]],
            "lines": lines,
            "low_conf": low_conf,
            "figures": figures,
        }
        png.with_suffix(".json").write_text(
            json.dumps(page_json, ensure_ascii=False, indent=1), encoding="utf-8")
        total_lines += len(lines)
        total_low += len(low_conf)
        total_figs += len(figures)
        confs.extend(ln["conf"] for ln in lines)
        page_reports.append({"page": i, "lines": len(lines),
                             "low_conf": len(low_conf), "figures": len(figures)})
        print(f"[{i}/{len(pages)}] {png.name} lines={len(lines)} "
              f"low_conf={len(low_conf)} figures={len(figures)}", file=log, flush=True)

    summary = {
        "pdf": pdf_path.name,
        "out": str(out_dir),
        "pages_rendered": n_pages,
        "pages_ocr": len(pages),
        "lines": total_lines,
        "low_conf_lines": total_low,
        "avg_conf": round(float(np.mean(confs)), 4) if confs else None,
        "min_conf": round(float(np.min(confs)), 4) if confs else None,
        "figures": total_figs,
        "conf_threshold": cfg["conf_threshold"],
        "models": cfg["models"],
        "elapsed_s": round(time.time() - t0, 1),
        "pages": page_reports,
        "skipped": False,
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    if not limit:
        done_marker.touch()
    print(f"[done] pages={len(pages)} lines={total_lines} low_conf={total_low} "
          f"figures={total_figs} elapsed={summary['elapsed_s']}s", file=log)
    return summary


def main(argv=None):
    safe_stdio()
    p = argparse.ArgumentParser(prog="exam-preprocess", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pdf", help="시험지 PDF 경로")
    p.add_argument("-c", "--config", default="config.yaml")
    p.add_argument("--out", help="결과 폴더 (기본: config exam.out)")
    p.add_argument("--limit", type=int, help="앞 N페이지만 처리 (테스트용, .done 미생성)")
    p.add_argument("--force", action="store_true", help=".done 무시하고 재처리")
    p.add_argument("--json", action="store_true", help="요약 JSON만 stdout으로 출력")
    a = p.parse_args(argv)

    cfg = load_config(a.config)
    if a.out:
        cfg["out"] = a.out
    if not Path(a.pdf).is_file():
        print(json.dumps({"error": "pdf not found", "path": a.pdf}, ensure_ascii=True), file=sys.stderr)
        return 1
    summary = preprocess(a.pdf, cfg, limit=a.limit, force=a.force)
    if a.json:
        emit_json(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
