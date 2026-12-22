---
name: exam-to-docx
description: >-
  한국 중·고등학교 시험지 PDF/스캔본을 양일중·호곡중 스타일의 A4 2단 워드 문서(.docx)로
  정밀 변환하고, 마지막 1페이지에 정답표와 문항별 해설을 작성할 때 사용합니다.
  사용자가 "시험지 워드로 변환", "시험지 타이핑", "시험지 양식 복원" 등을 요청하면 활성화합니다.
---

# 시험지 PDF → 워드 문서(.docx) 변환 스킬 (크로스플랫폼)

변환할 시험지 PDF 1개만 받아 고품질 워드 시험지와 1페이지 정답·해설을 생성하는 표준 절차입니다.
모든 도구는 Python 기반(uv tool)이며 Windows/macOS/Linux에서 동일하게 동작합니다.

---

## 0. 설치 확인

```
exam-setup --version
```

없으면 (uv 가 없으면 먼저 https://docs.astral.sh/uv/ 의 OS별 설치 명령 실행):

```
uv tool install git+https://github.com/junhyeok-motech/image-ocr-pipeline
exam-setup --json
```

- 설치되는 명령: `exam-setup`, `exam-preprocess`, `exam-pdf-tools`, `exam-contact-sheet`,
  `exam-build`, `exam-report`, `scan-clean`
- `exam-setup` 은 스킬을 전역 스킬 폴더(`~/.gemini/config/skills/`)에 복사하고,
  **현재 작업 폴더에 `config.yaml` 이 없으면 기본 템플릿을 생성**합니다
  (있으면 건드리지 않음). 작업 폴더에서 실행하세요.
- 업데이트: `uv tool upgrade image-ocr-pipeline` 후 `exam-setup` 재실행.
- 모든 명령은 Windows/macOS/Linux 에서 동일합니다. 셸 전용 문법(파이프, `&&`,
  작은따옴표 JSON 등)에 의존하지 말고 명령을 한 줄씩 실행합니다.

## 1. 설정 로드 (config.yaml)

작업 폴더의 `config.yaml`의 `exam:` 섹션을 먼저 읽습니다 (없으면 `exam-setup` 실행). 사용자가 보고 수정하는 파일이므로
**여기 지정된 값(모델·경로)을 임의 변경하지 않고 그대로 따릅니다.**

- `exam.models.vision`: 이미지 판독·크롭 검수용 **하위 모델** (예: `Gemini Hydrogen`)
- `exam.models.answer`: 정답·해설 작성·검증용 **상위 모델** (예: `Gemini Neon (High)`)
- `exam.out` / `exam.docx_out`: 전처리 결과·최종 .docx 기본 경로
- `exam.conf_threshold`: OCR 저신뢰 판정 기준 / `exam.answer_conf_threshold`: 정답 '사람 확인 필요' 기준

**역할 분리 (필수)**: 페이지·크롭 이미지를 읽는 모든 작업은 `invoke_subagent`에
`Model: "<exam.models.vision>"`을 명시해 하위 모델로 수행하고, 정답·해설의 풀이·검증은
`Model: "<exam.models.answer>"`로 수행합니다. 상위 모델에 이미지를 직접 읽히지 않습니다.

## 2. OCR 전처리 (토큰 최적화의 핵심, 필수 선행)

```
exam-preprocess <시험지.pdf> --json
```

- 결과: `exam_out/<시험지명>/page_N.png`(렌더링), `page_N.json`(OCR 초안),
  `overview_N.png`(그림 후보 개요), `summary.json`
- 이미 처리된 PDF는 `.done` 마커로 건너뜁니다. 재처리는 `--force`.
- stdout의 JSON 요약만 읽습니다 (진행 로그는 stderr).

**전사 작업 규칙 — 이미지 전체 읽기 금지:**

1. 전사 초안은 `page_N.json`의 `lines[].text`를 사용한다. 페이지 이미지를 처음부터
   읽지 않는다.
2. `low_conf` 인덱스의 라인, 원문자(ⓐ·㉠·①)·특수기호 의심 라인, 밑줄/굵게 서식이
   필요한 영역만 `exam-pdf-tools crop`으로 확대 크롭해 **vision 모델**로 1회 묶음 검증한다.
3. `figures`는 그림(삽화·그래프) 후보의 정규화 [x,y,w,h]다. 후보는 **확정이 아니다** —
   긴 선으로 이어진 그림은 조각나고, 필기 낙서가 잡히거나 그림이 누락될 수 있다.
   그래서 페이지마다 `overview_N.png`(후보에 번호를 표시한 800px 축소 이미지)를
   **vision 모델이 1회만** 보고 후보를 확정한다: 맞는 번호는 그대로 쓰고, 조각난 것은
   합친 범위(최소 x,y ~ 최대 x+w,y+h)로, 누락된 그림은 좌표를 추가하고, 필기·빈 영역은
   버린다. 원본 `page_N.png` 전체를 읽는 것보다 훨씬 저렴하다. 표는 그림으로 자르지 말고
   OCR 텍스트로 `simple_table` 을 만든다.
4. 전사 세부 규칙(원문 절대 유지, 필기 제외, 원문자 적극 판독)은
   [references/typing_rules.md](./references/typing_rules.md)를 엄격히 따른다.
5. 필기가 심해 OCR 품질이 낮으면(평균 conf < 0.7) `scan-clean`으로 필기를 먼저 지운 뒤
   재전처리를 고려한다.

## 3. 그림 크롭 및 검수

```
exam-pdf-tools crop <page.png> <fig.png> <x> <y> <w> <h> 0.0 0.0 0.22 0.11
exam-contact-sheet <figsDir> <sheet.png> 3
```

- 모서리에 필기·채점 선이 걸치면 뒤에 whiteRects(크롭 결과 기준 정규화 x y w h 를
  4개씩, 여러 영역이면 이어서 나열)를 붙여 지웁니다. 따옴표·JSON 불필요.
- 삽화가 2개 이상이면 컨택트 시트 1장으로 **vision 모델이 단 1회** 검수합니다.
  낱장 반복 조회 금지.

## 4. 워드 문서(.docx) 생성

빌드 스크립트(`build.py`)를 작성해 **`exam-build build.py`** 로 실행합니다.
(`python build.py` 가 아님 — 패키지는 uv tool 격리 환경에 있어 시스템 python 에서는
import 되지 않습니다. `exam-build` 는 OS·python 설치 여부와 무관하게 동작합니다.)

```python
# build.py
from exam_docx.builder import ExamDocxBuilder
b = ExamDocxBuilder(header_prefix="2026학년도 2학년 2학기 2차 정기시험",
                    school_subject="양일중학교 과학", exam_date="2026년 12월 8일 3교시 시행",
                    assets_dir="exam_out/figs")
b.add(b.q_stem("1. 다음 설명으로 옳은 것은? [4점]"))
b.add(b.image_para("fig1.png", width_mm=60))   # 크기는 파일에서 자동 판독
b.add(b.bogi_box(["ㄱ. ...", "ㄴ. ..."]))
b.add(b.choice_grid_5("①", "②", "③", "④", "⑤"))
b.set_answer_key_page(answers=[("1", "①"), ...], explanations=[("1. [정답 ①]", "..."), ...])
b.save("output/시험지명.docx")
```

- 경로는 `/` 구분자나 `pathlib.Path` 로 작성합니다 (백슬래시 하드코딩 금지).
- 레이아웃 스펙(A4 2단, 머리글/바닥글, 글꼴, keep_next 묶음)은 빌더가 자동 보장합니다.
- 최종 .docx는 `config.yaml`의 `exam.docx_out` 폴더에 저장합니다 (사용자 지정 경로 우선).
- `save()`가 OOXML 스키마 검증을 통과하지 못하면 예외를 던지므로, 성공 메시지
  (`Saved valid OOXML docx: ...`)를 확인합니다.

## 5. 정답 및 해설 (상위 모델 전용)

- 정답표·해설 작성과 검증은 **반드시 `exam.models.answer` 모델**로 수행합니다.
  전사가 끝난 텍스트만 입력하므로 이미지 토큰이 들지 않습니다.
- 모든 정답은 학생 채점 흔적에 의존하지 않고 지문과 교과 지식으로 직접 검증하며,
  배점 합계가 만점과 일치하는지 확인합니다.
- **문항별 확신도(confidence 0~1)를 반드시 함께 산출**합니다. answer 모델이 각 문항을
  풀이한 뒤 스스로 매기며, 기준은: 풀이가 하나로 확정되고 검산까지 일치하면 0.95 이상,
  전사 불확실(저신뢰·판독 불가 라인이 조건에 포함)이나 그림 판독에 의존하면 0.8 미만,
  복수 정답 가능성·조건 누락 의심이면 0.6 이하. 낮게 준 이유는 note 에 한 줄로 남깁니다.
- 마지막 페이지 규격: 상단 1단 정답표(회색 헤더 2줄 그리드) + 연속 구역 2단 해설,
  `col_break`로 좌우 균형, 정확히 1페이지 (빌더 `set_answer_key_page`가 처리).

## 6. 최종 보고 (필수)

보고서는 직접 쓰지 않고 **`exam-report` 로 생성**합니다. 먼저 전처리 폴더
(`exam_out/<시험지명>/`)에 `report_input.json` 을 작성합니다:

```json
{
  "docx": "output/시험지명.docx",
  "parsing": {"verified_lines": 128, "corrected_lines": 31, "unreadable": 0,
              "questions": 24, "figures_inserted": 12},
  "answers": [{"q": "1", "answer": "③", "confidence": 0.95, "note": ""}],
  "usage": [{"role": "vision", "model": "<exam.models.vision>", "calls": 7, "tokens": null},
            {"role": "answer", "model": "<exam.models.answer>", "calls": 2, "tokens": 18000}]
}
```

- `parsing.verified_lines`: 저신뢰(`low_conf`) 라인 중 vision 모델로 실제 확대 검증한 수.
  `corrected_lines`: 그중 OCR 초안과 달라 고친 수. `unreadable`: `[판독 불가]` 표기 수.
- `answers`: **전 문항** 정답과 5단계에서 산출한 confidence.
- `usage`: 이번 작업의 모델 호출 횟수를 역할별로 정직하게 집계 (메인 에이전트 자신의
  사용도 `role: "main"` 으로 추가). 환경이 토큰 수를 제공하지 않으면 `null`.

그다음 실행하고, **출력된 보고서를 수정 없이 그대로** 사용자에게 전달합니다:

```
exam-report exam_out/<시험지명>
```

보고서는 결과 경로·.done 여부, **파싱 신뢰도**(글자를 맞게 옮겼는가)와
**정답 검증 신뢰도**(정답이 맞는가)를 분리해 보여주고, 기준 미만 문항을
'사람 확인 필요'로 나열하며, 모델별 사용량을 적습니다. 두 신뢰도를 하나로 합쳐
말하지 않습니다. `주의` 항목이 나오면 누락된 입력을 채워 다시 실행합니다.

## 규칙 요약

- stdout의 JSON만 읽는다. 전처리 JSON이 있는 한 페이지 이미지 전체를 읽지 않는다.
- 이미지를 읽는 호출은 vision 모델, 정답 검증은 answer 모델 — config.yaml 기준.
- 중간 산출물(크롭 PNG, 임시 스크립트)은 임시 폴더에서 작업하고 종료 시 정리한다.
- 결과 품질의 최종 판단은 사용자에게 맡긴다.
