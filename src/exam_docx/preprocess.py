"""exam-preprocess: 시험지 PDF OCR 전처리 (토큰 최적화의 1단계).

LLM이 페이지 이미지를 처음부터 읽는 대신, 로컬 OCR로 미리 뽑아둔
텍스트 초안 + 신뢰도 + 그림 후보 영역을 소비하게 하기 위한 CLI.

  exam-preprocess [pdf] [--out DIR] [--config config.yaml] [--limit N] [--force] [--json]

pdf 를 생략하면 config 의 exam.inbox 폴더에 있는 미처리 PDF 를 전부 처리한다.

출력 (out/<pdf-stem>/):
  page_N.png   렌더링된 페이지
  page_N.json  {lines: [{text, box, conf}], low_conf: [...], figures: [...]}
  overview_N.png 그림 후보에 번호를 표시한 축소 이미지 (후보 검수용)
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
from ._io import emit_json, read_text_any, safe_stdio

DEFAULTS = {
    "inbox": ".",             # 파일을 지정하지 않았을 때 PDF 를 찾는 폴더
    "out": "exam_out",        # 전처리 결과 폴더
    "docx_out": "output",     # 최종 .docx 폴더
    "render_width": 1600,
    "render_height": 2266,
    "conf_threshold": 0.85,   # 이 미만이면 저신뢰(확대 검증 대상)로 플래그
    "fig_min_area": 0.005,    # 페이지 면적 대비 그림 후보 최소 비율
    "ocr_lang": "korean",     # OCR 인식 언어 (korean/ch/en/japan ...)
    "answer_conf_threshold": 0.8,  # 정답 신뢰도. 미만이면 사람 확인 필요로 표시
    "models": {               # Antigravity 서브에이전트 모델 등급 (inherit/flash/pro)
        "vision": "flash",    # 이미지 판독·검수 (exam-vision)
        "answer": "pro",      # 정답·해설 작성·검증 (exam-answer)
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
        raw = yaml.safe_load(read_text_any(p)) or {}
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

    # 페이지 테두리·단 구분선·<보기> 박스 같은 긴 직선은 모든 것을 한 덩어리로 묶으므로
    # 먼저 제거한다. 스캔 기울기를 견디도록 직선 수직 방향으로 살짝 부풀린 뒤 검출.
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, int(w * 0.30)), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, int(h * 0.20))))
    hor = cv2.morphologyEx(cv2.dilate(content, np.ones((5, 1), np.uint8)), cv2.MORPH_OPEN, hk)
    ver = cv2.morphologyEx(cv2.dilate(content, np.ones((1, 5), np.uint8)), cv2.MORPH_OPEN, vk)
    long_lines = cv2.dilate(cv2.bitwise_or(hor, ver), np.ones((9, 9), np.uint8))

    # 페이지 전체를 가로지르는 구분선(단 구분선·외곽 테두리)은 끊긴 스캔에서도 잡히도록
    # 투영으로 찾아 페이지 끝까지 벽으로 세운다. 그림 후보는 이 벽을 넘지 못한다.
    walls = np.zeros((h, w), np.uint8)
    # 스캔이 조금만 기울어도 직선이 한 열/행에 모이지 않으므로 smear 폭만큼 번지게 한 뒤 센다
    # (실측: 구분선 0.83~0.88, 일반 본문 약 0.25).
    # 세로선만 벽으로 쓴다: 가로 방향은 양쪽 단의 본문 줄이 같은 높이에 놓여 오탐한다.
    smear = max(9, int(w * 0.016))
    col_ink = (cv2.dilate(content, np.ones((1, smear), np.uint8)) > 0).sum(axis=0)
    band = smear // 2 + 2
    for x in np.where(col_ink > h * 0.6)[0]:
        walls[:, max(0, x - band):x + band + 1] = 255

    text_mask = np.zeros((h, w), np.uint8)
    for x1, y1, x2, y2 in text_boxes:
        cv2.rectangle(text_mask, (max(0, x1 - 6), max(0, y1 - 6)),
                      (min(w, x2 + 6), min(h, y2 + 6)), 255, -1)
    mask = cv2.bitwise_or(cv2.bitwise_or(long_lines, walls), text_mask)
    nontext = cv2.bitwise_and(content, cv2.bitwise_not(mask))
    nontext = cv2.morphologyEx(nontext, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))  # 잡티 제거
    k = max(15, int(w * 0.02))
    nontext = cv2.morphologyEx(nontext, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    nontext[walls > 0] = 0  # 닫힘 연산이 벽을 넘어 이어붙인 부분을 다시 끊는다

    contours, _ = cv2.findContours(nontext, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rects = []
    for c in contours:
        x, y, cw, ch = cv2.boundingRect(c)
        frac = (cw * ch) / (w * h)
        # 너무 작은 것(필기 낙서·채점 표시)과 페이지 대부분을 덮는 것은 그림이 아님
        if frac < min_area_frac or frac > 0.5 or cw < w * 0.06 or ch < h * 0.035:
            continue
        # 글자가 대부분인 영역(필기가 덮인 <보기> 박스·지문)은 그림이 아님
        if text_mask[y:y + ch, x:x + cw].mean() / 255 > 0.3:
            continue
        rects.append([x, y, x + cw, y + ch])
    rects = _merge_overlapping(rects)

    pad = int(w * 0.008)
    figs = []
    for x1, y1, x2, y2 in rects:
        x1, y1 = max(0, x1 - pad), max(0, y1 - pad)
        x2, y2 = min(w, x2 + pad), min(h, y2 + pad)
        figs.append([round(x1 / w, 4), round(y1 / h, 4),
                     round((x2 - x1) / w, 4), round((y2 - y1) / h, 4)])
    figs.sort(key=lambda r: (r[0] + r[2] / 2 > 0.5, r[1]))  # 읽는 순서: 왼쪽 단 위→아래, 오른쪽 단
    return figs


def write_overview(img, figures, path, width=800):
    """그림 후보를 번호 붙은 빨간 상자로 표시한 축소 개요 이미지를 저장한다.

    후보는 조각나거나(긴 선으로 이어진 그림) 필기를 잘못 잡을 수 있으므로, vision 모델이
    원본 대신 이 작은 이미지 1장만 보고 후보를 확정·병합·추가하게 하기 위한 것.
    """
    h, w = img.shape[:2]
    canvas = img.copy()
    for i, (x, y, fw, fh) in enumerate(figures, 1):
        p1 = (int(x * w), int(y * h))
        p2 = (int((x + fw) * w), int((y + fh) * h))
        cv2.rectangle(canvas, p1, p2, (0, 0, 255), max(3, w // 320))
        cv2.putText(canvas, str(i), (p1[0] + 8, p1[1] + int(w * 0.032)),
                    cv2.FONT_HERSHEY_SIMPLEX, w / 900, (0, 0, 255), max(3, w // 320))
    small = cv2.resize(canvas, (width, round(width * h / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", small)
    if ok:
        buf.tofile(str(path))


def _merge_overlapping(rects):
    """겹치는 사각형(x1,y1,x2,y2)을 하나로 합친다."""
    rects = [list(r) for r in rects]
    merged = True
    while merged:
        merged = False
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                a, b = rects[i], rects[j]
                if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                    rects[i] = [min(a[0], b[0]), min(a[1], b[1]),
                                max(a[2], b[2]), max(a[3], b[3])]
                    del rects[j]
                    merged = True
                    break
            if merged:
                break
    return rects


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
        overview = out_dir / f"overview_{i}.png"
        write_overview(img, figures, overview)
        page_json = {
            "page": i,
            "image": png.name,
            "overview": overview.name,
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
    p.add_argument("pdf", nargs="?", help="시험지 PDF 경로 (생략하면 config exam.inbox 의 미처리 PDF 전부)")
    p.add_argument("-c", "--config", default="config.yaml")
    p.add_argument("--out", help="결과 폴더 (기본: config exam.out)")
    p.add_argument("--limit", type=int, help="앞 N페이지만 처리 (테스트용, .done 미생성)")
    p.add_argument("--force", action="store_true", help=".done 무시하고 재처리")
    p.add_argument("--json", action="store_true", help="요약 JSON만 stdout으로 출력")
    a = p.parse_args(argv)

    cfg = load_config(a.config)
    if a.out:
        cfg["out"] = a.out
    if a.pdf is None:
        return _run_inbox(cfg, a)
    if not Path(a.pdf).is_file():
        print(json.dumps({"error": "pdf not found", "path": a.pdf}, ensure_ascii=True), file=sys.stderr)
        return 1
    summary = preprocess(a.pdf, cfg, limit=a.limit, force=a.force)
    if a.json:
        emit_json(summary)
    return 0


def _run_inbox(cfg, a):
    """inbox 폴더의 PDF 를 이름순으로 전부 처리한다. 끝난 것은 .done 으로 건너뛴다."""
    inbox = Path(cfg["inbox"])
    if not inbox.is_dir():
        print(json.dumps({"error": "inbox dir not found", "path": str(inbox)}, ensure_ascii=True),
              file=sys.stderr)
        return 1
    pdfs = sorted(f for f in inbox.iterdir() if f.is_file() and f.suffix.lower() == ".pdf")
    if not pdfs:
        print(f"[inbox] PDF 없음: {inbox.resolve()}", file=sys.stderr)
    results = [preprocess(f, cfg, limit=a.limit, force=a.force) for f in pdfs]
    if a.json:
        emit_json({
            "inbox": str(inbox),
            "total": len(results),
            "processed": sum(1 for r in results if not r["skipped"]),
            "skipped": sum(1 for r in results if r["skipped"]),
            "pdfs": results,
        })
    return 0


if __name__ == "__main__":
    sys.exit(main())
