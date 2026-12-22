"""exam-preprocess: 시험지 PDF OCR 전처리 (토큰 최적화의 1단계).

LLM이 페이지 이미지를 처음부터 읽는 대신, 로컬 OCR로 미리 뽑아둔
텍스트 초안 + 신뢰도 + 그림 후보 영역을 소비하게 하기 위한 CLI.

  exam-preprocess [pdf] [--out DIR] [--config config.yaml] [--limit N] [--force] [--json]

pdf 를 생략하면 config 의 exam.inbox 폴더(하위 폴더 포함)에 있는 미처리 PDF 를 전부 처리한다.

출력 (out/<pdf-stem>/):
  page_N.png   렌더링된 페이지
  page_N.json  {lines: [{text, box, conf}], low_conf: [...], figures: [...]}
  overview_N.png 그림 후보에 번호를 표시한 축소 이미지 (후보 검수용)
  summary.json 전체 요약 (confidence 통계, 그림 후보 수, 경과 시간)
  .preprocessed  전처리 완료 마커 (--force 로 무시)

변환 전체가 끝났다는 .done 은 여기서 만들지 않는다. docx 까지 만든 뒤 exam-report 가 만든다.

stdout은 --json 요약 전용, 진행 로그는 stderr.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from . import pdf_tools
from ._config import DEFAULTS, load_config  # noqa: F401  (preprocess.load_config 로도 쓰인다)
from ._image import imread_unicode, imwrite_unicode, make_engine, ocr_result_boxes
from ._io import emit_json, safe_stdio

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

    # 페이지를 세로로 가로지르는 구분선(단 구분선·좌우 테두리)은 끊긴 스캔에서도 잡히도록
    # 열 방향 투영으로 찾아 페이지 끝까지 벽으로 세운다. 그림 후보는 이 벽을 넘지 못한다.
    # 스캔이 조금만 기울어도 직선이 한 열에 모이지 않으므로 smear 폭만큼 번지게 한 뒤 센다
    # (실측: 구분선 0.83~0.88, 일반 본문 약 0.25).
    # 가로 방향은 양쪽 단의 본문 줄이 같은 높이에 놓여 오탐하므로 벽으로 쓰지 않는다.
    walls = np.zeros((h, w), np.uint8)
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
    if not imwrite_unicode(path, small):
        raise ValueError(f"cannot write overview: {path}")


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
    boxes = ocr_result_boxes(result)
    lines = [{"text": str(txt), "box": box, "conf": round(float(score), 4)}
             for box, txt, score in zip(boxes, result.txts, result.scores)] if boxes else []
    low_conf = [i for i, ln in enumerate(lines) if ln["conf"] < conf_threshold]
    figures = detect_figures(img, boxes, fig_min_area)
    return lines, low_conf, figures


PREPROCESSED = ".preprocessed"  # 전처리(렌더링+OCR)가 끝남
DONE = ".done"                  # 변환 전체(docx + 보고서)가 끝남. exam-report 가 만든다


def is_converted(out_dir):
    out_dir = Path(out_dir)
    return (out_dir / DONE).exists() and (out_dir / "report.json").exists()


def preprocess(pdf_path, cfg, limit=None, force=False):
    log = sys.stderr  # stdout 은 --json 요약 전용
    pdf_path = Path(pdf_path)
    out_dir = Path(cfg["out"]) / pdf_path.stem
    marker = out_dir / PREPROCESSED
    # 변환까지 끝난 폴더(.done)도 전처리는 끝난 것이다 (예전 버전은 전처리 마커로 .done 을 썼다)
    if (marker.exists() or (out_dir / DONE).exists()) and not force:
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        summary["skipped"] = True
        summary["converted"] = is_converted(out_dir)
        print(f"[skip] already preprocessed: {out_dir}"
              f"{' (converted)' if summary['converted'] else ''}", file=log)
        return summary

    t0 = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    n_pages = pdf_tools.render(pdf_path, out_dir, cfg["render_width"], cfg["render_height"])
    pages = [out_dir / f"page_{i}.png" for i in range(1, min(n_pages, limit or n_pages) + 1)]

    engine = make_engine(cfg["ocr_lang"])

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
        "lines": len(confs),
        "low_conf_lines": sum(p["low_conf"] for p in page_reports),
        "avg_conf": round(float(np.mean(confs)), 4) if confs else None,
        "min_conf": round(float(np.min(confs)), 4) if confs else None,
        "figures": sum(p["figures"] for p in page_reports),
        "conf_threshold": cfg["conf_threshold"],
        "models": cfg["models"],
        "elapsed_s": round(time.time() - t0, 1),
        "pages": page_reports,
        "skipped": False,
        "converted": False,
    }
    (out_dir / DONE).unlink(missing_ok=True)  # 다시 전처리했으면 이전 변환 결과는 더 이상 유효하지 않다
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    if not limit:
        marker.touch()
    print(f"[done] pages={len(pages)} lines={summary['lines']} low_conf={summary['low_conf_lines']} "
          f"figures={summary['figures']} elapsed={summary['elapsed_s']}s", file=log)
    return summary


def main(argv=None):
    safe_stdio()
    p = argparse.ArgumentParser(prog="exam-preprocess", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pdf", nargs="?", help="시험지 PDF 경로 (생략하면 config exam.inbox 의 미처리 PDF 전부)")
    p.add_argument("-c", "--config", default="config.yaml")
    p.add_argument("--out", help="결과 폴더 (기본: config exam.out)")
    p.add_argument("--limit", type=int, help="앞 N페이지만 처리 (테스트용, 완료 마커 미생성)")
    p.add_argument("--force", action="store_true", help="완료 마커를 무시하고 다시 전처리")
    p.add_argument("--json", action="store_true", help="요약 JSON만 stdout으로 출력")
    a = p.parse_args(argv)

    cfg = load_config(a.config)
    if a.out:
        cfg["out"] = a.out
    if a.pdf is None:
        return _run_inbox(cfg, a)
    if not Path(a.pdf).is_file():
        emit_json({"error": "pdf not found", "path": a.pdf}, file=sys.stderr)
        return 1
    summary = preprocess(a.pdf, cfg, limit=a.limit, force=a.force)
    if a.json:
        emit_json(summary)
    return 0


def _find_pdfs(inbox, cfg):
    """inbox 아래(하위 폴더 포함)의 PDF. 결과 폴더와 점(.)으로 시작하는 폴더는 건너뛴다."""
    skip = {Path(cfg[k]).resolve() for k in ("out", "docx_out") if cfg.get(k)}
    found = []
    for f in inbox.rglob("*"):
        if f.suffix.lower() != ".pdf" or not f.is_file():
            continue
        rel = f.relative_to(inbox)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if any(s == f.resolve() or s in f.resolve().parents for s in skip):
            continue
        found.append(f)
    return sorted(found)


def _run_inbox(cfg, a):
    """inbox 폴더(하위 폴더 포함)의 PDF 를 경로순으로 전부 전처리한다. 이미 한 것은 건너뛴다."""
    inbox = Path(cfg["inbox"])
    if not inbox.is_dir():
        emit_json({"error": "inbox dir not found", "path": str(inbox)}, file=sys.stderr)
        return 1
    pdfs = _find_pdfs(inbox, cfg)
    if not pdfs:
        print(f"[inbox] PDF 없음: {inbox.resolve()}", file=sys.stderr)
    # 하위 폴더 구조를 결과 폴더에 그대로 옮긴다 (1211/A.pdf -> <out>/1211/A). 폴더만 다르고
    # 이름이 같은 PDF 가 서로 덮어쓰지 않게 하기 위함.
    results = [preprocess(f, dict(cfg, out=str(Path(cfg["out"]) / f.parent.relative_to(inbox))),
                          limit=a.limit, force=a.force) for f in pdfs]
    if a.json:
        emit_json({
            "inbox": str(inbox),
            "total": len(results),
            "processed": sum(1 for r in results if not r["skipped"]),
            "skipped": sum(1 for r in results if r["skipped"]),
            "converted": sum(1 for r in results if r["converted"]),  # docx 까지 끝난 수
            "pdfs": results,
        })
    return 0


if __name__ == "__main__":
    sys.exit(main())
