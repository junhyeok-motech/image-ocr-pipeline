"""exam-report: 최종 보고서 생성 (파싱 신뢰도와 정답 검증 신뢰도를 분리).

  exam-report <전처리폴더> [--config config.yaml] [--json]

<전처리폴더>(exam_out/<시험지명>)의 summary.json(전처리가 기록)과
report_input.json(에이전트가 작성)을 합쳐 고정 형식의 보고서를 만든다.
같은 폴더에 report.md / report.json 을 남기고, stdout 으로 Markdown(또는 --json)을 출력한다.
report_input.json 의 docx 파일이 실제로 있으면 변환 완료 마커 .done 을 만든다 (없으면 지운다).

report_input.json 형식 (모든 키 선택, 없는 항목은 '미보고'로 표시):
{
  "docx": "output/시험지.docx",
  "parsing": {"verified_lines": 128, "corrected_lines": 31, "unreadable": 0,
              "questions": 24, "figures_inserted": 12},
  "answers": [{"q": "1", "answer": "③", "confidence": 0.95, "note": ""}],
  "usage": [{"role": "vision", "model": "exam-vision (flash)", "calls": 7, "tokens": null},
            {"role": "answer", "model": "exam-answer (inherit: Gemini Neon)", "calls": 2, "tokens": 18000}]
}

두 신뢰도는 출처가 다르므로 절대 합치지 않는다:
- 파싱 신뢰도: 글자를 맞게 옮겼는가 (로컬 OCR 점수 + vision 모델의 확대 검증 범위)
- 정답 검증 신뢰도: 정답이 맞는가 (answer 모델이 문항별로 매긴 확신도)
"""
import argparse
import json
import sys
from pathlib import Path

from ._io import emit_json, read_text_any, safe_stdio
from ._config import load_config


def build_report(pre_dir, cfg):
    pre_dir = Path(pre_dir)
    summary = json.loads((pre_dir / "summary.json").read_text(encoding="utf-8"))
    inp_path = pre_dir / "report_input.json"
    inp, warnings = {}, []
    if inp_path.exists():
        inp = json.loads(read_text_any(inp_path))
    else:
        warnings.append("report_input.json 없음: 검증·정답·사용량이 보고되지 않았습니다")

    # ---- 파싱 신뢰도 ----
    lines = summary.get("lines", 0)
    low = summary.get("low_conf_lines", 0)
    pin = inp.get("parsing") or {}
    verified = pin.get("verified_lines")
    v = min(verified or 0, low)
    parsing = {
        "ocr_lines": lines,
        "ocr_avg_conf": summary.get("avg_conf"),
        "ocr_min_conf": summary.get("min_conf"),
        "conf_threshold": summary.get("conf_threshold"),
        "low_conf_lines": low,
        "verified_lines": verified,
        **{k: pin.get(k) for k in ("corrected_lines", "unreadable", "questions", "figures_inserted")},
        # 저신뢰 라인 중 vision 모델이 실제로 확대 검증한 비율
        "verification_coverage": None if verified is None else (round(v / low, 4) if low else 1.0),
        # (고신뢰 라인 + 검증된 저신뢰 라인) / 전체 라인
        "trusted_ratio": round((lines - low + v) / lines, 4) if lines else None,
    }
    if verified is None:
        warnings.append("parsing.verified_lines 미보고: 저신뢰 라인 검증 여부를 알 수 없습니다")
    elif v < low:
        warnings.append(f"저신뢰 라인 {low}개 중 {low - v}개가 검증되지 않았습니다")

    # ---- 정답 검증 신뢰도 ----
    thr = cfg.get("answer_conf_threshold", 0.8)
    ans_in = inp.get("answers") or []
    confs = [a["confidence"] for a in ans_in if isinstance(a.get("confidence"), (int, float))]
    review = [{"q": str(a.get("q")), "answer": a.get("answer"),
               "confidence": a.get("confidence"), "note": a.get("note", "")}
              for a in ans_in
              if not isinstance(a.get("confidence"), (int, float)) or a["confidence"] < thr]
    answers = {
        "count": len(ans_in),
        "avg_conf": round(sum(confs) / len(confs), 4) if confs else None,
        "min_conf": round(min(confs), 4) if confs else None,
        "threshold": thr,
        "needs_review": review,
        "model": (summary.get("models") or {}).get("answer"),
    }
    if not ans_in:
        warnings.append("answers 미보고: 정답 검증 신뢰도를 산출할 수 없습니다")
    elif len(confs) < len(ans_in):
        warnings.append(f"confidence 가 없는 정답 {len(ans_in) - len(confs)}개 (사람 확인 필요에 포함)")

    # ---- 사용량 ----
    if not inp.get("docx"):
        warnings.append("docx 미보고: 변환이 끝나지 않은 것으로 처리합니다 (.done 없음)")
    elif not Path(inp["docx"]).is_file():
        warnings.append(f"최종 문서가 없습니다: {inp['docx']} (.done 없음)")
    usage = inp.get("usage") or []
    if not usage:
        warnings.append("usage 미보고: 모델 사용량을 알 수 없습니다")

    return {
        "pdf": summary.get("pdf"),
        "result": {
            "preprocess_dir": str(pre_dir),
            "docx": inp.get("docx"),
            # 최종 문서가 실제로 있을 때만 완료. main() 이 이 값으로 .done 마커를 만든다
            "done": bool(inp.get("docx")) and Path(inp["docx"]).is_file(),
            "pages": summary.get("pages_ocr"),
            "figure_candidates": summary.get("figures"),
            "preprocess_elapsed_s": summary.get("elapsed_s"),
        },
        "parsing_confidence": parsing,
        "answer_confidence": answers,
        "usage": usage,
        "warnings": warnings,
    }


def _pct(v):
    return "미보고" if v is None else f"{v * 100:.1f}%"


def _val(v):
    return "미보고" if v is None else str(v)


def to_markdown(r):
    p, a, res = r["parsing_confidence"], r["answer_confidence"], r["result"]
    out = [f"# 변환 보고서: {r['pdf']}", ""]
    out += ["## 1. 결과",
            f"- 최종 문서: {_val(res['docx'])}",
            f"- 전처리 폴더: {res['preprocess_dir']} ({'변환 완료' if res['done'] else '미완료'})",
            f"- 처리 페이지: {_val(res['pages'])}쪽, 전사 문항: {_val(p['questions'])}, "
            f"삽입 그림: {_val(p['figures_inserted'])} (후보 {_val(res['figure_candidates'])})",
            ""]
    out += ["## 2. 파싱 신뢰도 (글자를 맞게 옮겼는가)",
            f"- OCR 라인 {p['ocr_lines']}개, 평균 {_pct(p['ocr_avg_conf'])}, 최저 {_pct(p['ocr_min_conf'])}",
            f"- 저신뢰(< {p['conf_threshold']}) 라인: {p['low_conf_lines']}개 → "
            f"확대 검증 {_val(p['verified_lines'])}개 (검증률 {_pct(p['verification_coverage'])}), "
            f"교정 {_val(p['corrected_lines'])}개, 판독 불가 {_val(p['unreadable'])}개",
            f"- 신뢰 가능 라인 비율(고신뢰 + 검증 완료): **{_pct(p['trusted_ratio'])}**",
            ""]
    out += ["## 3. 정답 검증 신뢰도 (정답이 맞는가)",
            f"- 검증 모델: {_val(a['model'])}, 문항 {a['count']}개",
            f"- 평균 **{_pct(a['avg_conf'])}**, 최저 {_pct(a['min_conf'])}"]
    if a["needs_review"]:
        out.append(f"- 사람 확인 필요 (< {a['threshold']}): {len(a['needs_review'])}문항")
        for x in a["needs_review"]:
            note = f" — {x['note']}" if x["note"] else ""
            out.append(f"  - {x['q']}번 {_val(x['answer'])} ({_pct(x['confidence'])}){note}")
    elif a["count"]:
        out.append(f"- 사람 확인 필요 (< {a['threshold']}): 없음")
    out.append("")
    out.append("## 4. 모델 사용량")
    if r["usage"]:
        for u in r["usage"]:
            tok = "토큰 미제공" if u.get("tokens") is None else f"{u['tokens']:,} 토큰"
            out.append(f"- {u.get('role', '?')} ({u.get('model', '?')}): {u.get('calls', '?')}회, {tok}")
    else:
        out.append("- 미보고")
    if r["warnings"]:
        out += ["", "## 주의"] + [f"- {w}" for w in r["warnings"]]
    return "\n".join(out) + "\n"


def main(argv=None):
    safe_stdio()
    p = argparse.ArgumentParser(prog="exam-report", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pre_dir", help="전처리 폴더 (exam_out/<시험지명>)")
    p.add_argument("-c", "--config", default="config.yaml")
    p.add_argument("--json", action="store_true", help="Markdown 대신 JSON 출력")
    a = p.parse_args(argv)

    pre = Path(a.pre_dir)
    if not (pre / "summary.json").is_file():
        print(f"summary.json not found in {pre} (exam-preprocess 를 먼저 실행)", file=sys.stderr)
        return 1
    report = build_report(pre, load_config(a.config))
    md = to_markdown(report)
    (pre / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (pre / "report.md").write_text(md, encoding="utf-8")
    done = pre / ".done"
    if report["result"]["done"]:
        done.touch()
    else:
        done.unlink(missing_ok=True)
    if a.json:
        emit_json(report)
    else:
        print(md, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
