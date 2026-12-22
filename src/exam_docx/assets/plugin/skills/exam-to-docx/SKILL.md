---
name: exam-to-docx
description: >-
  한국 중·고등학교 시험지 PDF/스캔본을 양일중·호곡중 스타일의 A4 2단 워드 문서(.docx)로
  정밀 변환하고, 마지막 1페이지에 정답표와 문항별 해설을 작성할 때 사용합니다.
  사용자가 "시험지 워드로 변환", "시험지 타이핑", "시험지 양식 복원" 등을 요청하면 활성화합니다.
---

# 시험지 PDF → 워드 문서(.docx) 변환

스캔한 시험지 PDF를 워드 시험지로 다시 조판하고, 마지막 쪽에 정답표와 해설을 붙인다.

이 작업에서 비용이 큰 것은 이미지를 읽는 일이다. 그래서 글자는 로컬 OCR이 먼저 뽑아두고,
이미지는 꼭 필요한 조각만 낮은 등급 모델이 보고, 높은 등급 모델은 글로 된 문항과 그 문항의
그림 조각만 받아 정답을 검증한다. 아래 절차는 전부 이 분담을 지키기 위한 것이다.

| 일 | 맡는 쪽 |
| --- | --- |
| 글자 초안, 그림 후보 좌표 | 로컬 명령 `exam-preprocess` (모델 비용 없음) |
| 크롭·개요 이미지 판독 | 서브에이전트 `exam-vision` |
| 정답 풀이·해설·확신도 | 서브에이전트 `exam-answer` |
| 조립, 명령 실행, 보고 | 당신(메인 에이전트) |

당신은 이미지 파일을 직접 열지 않는다. 이미지가 필요하면 `exam-vision` 에게 맡긴다.
문제를 직접 풀지도 않는다. 정답은 `exam-answer` 에게 맡긴다. 두 서브에이전트는 이 플러그인의
`agents/` 에 정의되어 있고, 사용할 모델 등급은 작업 폴더 `config.yaml` 의 `exam.models` 에서 온다.

모든 명령은 Windows·macOS·Linux 에서 같다. 한 줄에 명령 하나씩 실행하고, 파이프·`&&`·따옴표로
감싼 JSON 같은 셸 전용 문법은 쓰지 않는다.

## 0. 준비 확인

```
exam-setup --version
```

명령이 없으면 설치한다 (uv 가 없으면 https://docs.astral.sh/uv/ 의 OS별 설치 명령을 먼저 실행):

```
uv tool install git+https://github.com/junhyeok-motech/image-ocr-pipeline
exam-setup
```

`exam-setup` 은 작업 폴더에 이 플러그인과 `config.yaml` 을 만든다. 방금 처음 설치했다면
서브에이전트가 아직 로드되지 않았을 수 있으니, 사용자에게 새 대화를 열어 다시 요청해 달라고 한다.

## 1. 설정과 대상 파일

작업 폴더의 `config.yaml` 에서 `exam:` 아래 값을 읽는다. 사용자가 직접 고치는 파일이므로
값을 바꾸지 말고 그대로 따른다.

- `inbox`: 변환할 PDF 를 두는 폴더 (기본은 작업 폴더, 하위 폴더 포함)
- `out`: 전처리 결과 폴더 / `docx_out`: 최종 .docx 폴더
- `conf_threshold`: OCR 저신뢰 기준 / `answer_conf_threshold`: 정답 '사람 확인 필요' 기준
- `models.vision`, `models.answer`: 두 서브에이전트의 모델 등급 (보고서에 적는 용도로만 읽는다).
  `inherit` 는 지금 대화의 모델을 뜻하므로, 보고서에는 `inherit: <현재 모델 이름>` 으로 적는다

사용자가 파일을 지정했으면 그 파일을, 지정하지 않았으면 `inbox` 의 미처리 PDF 전부를 대상으로 한다.

## 2. OCR 전처리

```
exam-preprocess --json
exam-preprocess <시험지.pdf> --json
```

첫 줄은 `inbox` 의 PDF 중 아직 처리하지 않은 것을 전부, 둘째 줄은 지정한 파일 하나를 처리한다.
이미 전처리한 PDF 는 건너뛴다 (다시 하려면 `--force`). 요약의 PDF 마다 `converted` 가 있다:
`true` 면 docx 까지 끝난 것이니 손대지 않고, `false` 인 것만 3단계부터 진행한다. 한국어 OCR 모델은 첫 실행 때
한 번 내려받는다.

stdout 은 요약 JSON 한 줄이다. PDF 마다 요약의 `out` 경로(`<out>/<하위 폴더>/<시험지명>/`)에 아래가 생긴다.

- `page_N.png` 렌더링한 페이지
- `page_N.json` OCR 초안: `lines[].text / box / conf`, `low_conf`(저신뢰 라인 번호), `figures`(그림 후보)
- `overview_N.png` 그림 후보에 번호를 표시한 축소 이미지
- `summary.json` 전체 통계

PDF 가 여러 개면 3~7단계를 PDF 하나씩 끝까지 마친 뒤 다음으로 넘어간다.

## 3. 전사 (글자 옮기기)

`page_N.json` 의 `lines[].text` 를 초안으로 삼아 문항·지문·보기·선지를 재구성한다. 2단 시험지이므로
`box` 의 x 좌표로 왼쪽 단과 오른쪽 단을 나눠 위에서 아래로 읽는다.

세부 규칙은 [references/typing_rules.md](./references/typing_rules.md) 를 따른다. 핵심은 원문을
고치지 않는 것, 학생 필기와 채점 흔적을 빼는 것, 원문자와 특수기호를 끝까지 구분하는 것이다.

이 파이프라인의 목적은 이미지를 읽는 양을 줄이는 것이다. **글자는 OCR 초안에서 가져오고,
이미지는 초안을 믿을 수 없는 좁은 영역만 본다.** 문항을 통째로 자르거나 페이지 전체를 조각내
다시 읽으면 전처리를 한 의미가 없다. conf 가 기준 이상이고 아래 항목에 해당하지 않는 라인은
이미지 확인 없이 초안을 그대로 쓴다.

아래에 해당하는 영역만 `exam-pdf-tools crop` 으로 잘라 `exam-vision` 에게 확인받는다.

- `low_conf` 에 든 라인
- 원문자·특수기호가 있거나 있어야 할 자리 (ⓐ, ㉠, ①, 첨자, 단위)
- 밑줄·굵게가 문제 풀이에 쓰이는 자리 ("밑줄 친 ㉠" 등)

크롭 범위는 해당 라인의 `box` 에 위아래로 한 줄 정도의 여유만 둔다. 세로로 붙어 있는 대상
라인은 한 조각으로 묶되, 한 조각이 문항 하나를 통째로 덮을 만큼 커지면 나눈다. 머리말·꼬리말,
conf 가 높은 본문은 자르지 않는다. 한 페이지 분량을 모아 한 번에 위임한다.
위임할 때는 크롭 파일 경로와 해당 OCR 초안 라인을 함께 넘겨, 라인마다 일치·교정·판독 불가를
답받는다. 확인받은 라인 수와 교정된 라인 수를 세어 둔다 (7단계 보고에 쓴다).

**페이지 하나를 끝낼 때마다 전사 결과를 `<전처리 폴더>/transcript_N.md` 로 저장한다.** 사용량
한도나 오류로 중단돼도 이어서 할 수 있게 하기 위함이다. 작업을 시작할 때 이 파일이 이미 있는
페이지는 다시 전사하지 않고 그 내용을 쓴다. 파일 끝에 `확인 라인: N, 교정 라인: M` 을 적어 둔다.
그림 크롭(4단계)과 정답(5단계, `answers.json`)도 받은 즉시 같은 폴더에 저장하고, 있으면 재사용한다.

평균 conf 가 0.7 아래로 나올 만큼 필기가 심하면 그 사실을 사용자에게 알리고, 필기가 없는
원안 PDF 가 있는지 묻는다 (`scan-clean` 은 이미지 파일만 처리하므로 PDF 에는 바로 쓸 수 없다).

## 4. 그림

`figures` 는 후보일 뿐이다. 긴 선으로 이어진 그림은 조각나고, 필기 낙서가 잡히거나 그림이 빠질 수 있다.
페이지마다 `overview_N.png` 한 장을 `exam-vision` 에게 넘겨 번호별로 유지·병합·버림·추가를 답받는다.

- 병합: 해당 상자들의 가장 왼쪽 위에서 가장 오른쪽 아래까지를 하나의 범위로 쓴다.
- 표는 그림으로 자르지 않는다. OCR 텍스트로 `simple_table` 을 만든다.

확정한 범위로 자른다. 뒤에 숫자 4개(x y w h, 크롭 결과 기준 비율)를 더 붙이면 그 영역을 흰색으로
지운다. 모서리에 걸친 필기·채점 선을 없앨 때 쓰고, 여러 영역이면 4개씩 이어 쓴다.

```
exam-pdf-tools crop <page.png> <fig.png> <x> <y> <w> <h>
exam-pdf-tools crop <page.png> <fig.png> <x> <y> <w> <h> 0.0 0.0 0.22 0.11
exam-contact-sheet <figs폴더> <sheet.png> 3
```

자른 그림이 2개 이상이면 컨택트 시트 한 장을 만들어 `exam-vision` 에게 한 번만 검수받는다.
그림을 낱장으로 하나씩 보내지 않는다.

## 5. 정답과 해설

여기서 정하는 것은 답지에 실을 정답이다. 학생이 쓴 답을 채점하는 일이 아니다.

전사한 전 문항을 글로 정리해 `exam-answer` 에게 넘긴다. **그림이 있는 문항은 4단계에서 만든
문항별 그림 파일(`figs/` 의 크롭)의 경로를 문항 번호와 짝지어 함께 넘긴다.** `exam-answer` 가
그 그림을 직접 열어 보고 푼다. 회로 연결, 전류·자기장 방향, 그래프 값처럼 그림에만 있는 조건을
글 설명으로만 넘기면 정답이 틀리거나 확신도가 떨어진다. `exam-vision` 의 그림 설명이 있으면
참고용으로 덧붙이되, 그림 파일을 대신하지는 않는다.

- 넘기는 이미지는 문항별 그림 크롭뿐이다. 페이지 전체 이미지나 전사 검수용 크롭(`crops/`)은 넘기지 않는다.
- 한 문항의 그림이 여러 조각(선지별 그림 등)이면 전부 넘기고, 각 조각이 무엇인지(예: 선지 ①) 적는다.
- 여러 문항이 한 그림을 같이 쓰면(예: "[9~10]") 해당 문항 모두에 그 그림을 짝지어 준다.
- `[판독 불가]` 나 확인받지 못한 저신뢰 라인이 들어간 문항은 그 사실을 표시해 넘긴다.

`exam-answer` 는 문항마다 정답, 확신도(0~1), 낮게 준 이유, 한두 문장 해설을 돌려준다.
확신도가 `answer_conf_threshold` 보다 낮다고 해서 정답을 당신이 고치지 않는다. 보고서가
'사람 확인 필요'로 표시한다.

## 6. 워드 문서 생성

빌드 스크립트를 쓰고 `exam-build` 로 실행한다. `python build.py` 로는 동작하지 않는다
(패키지가 uv tool 의 격리 환경에 있다).

```python
# build.py
from exam_docx.builder import ExamDocxBuilder

b = ExamDocxBuilder(header_prefix="2026학년도 2학년 2학기 2차 정기시험",
                    school_subject="양일중학교 과학",
                    exam_date="2026년 12월 8일 3교시 시행",
                    assets_dir="figs")
b.add(b.q_stem("1. 다음 설명으로 옳은 것은? [4점]"))
b.add(b.image_para("fig1.png", width_mm=60))
b.add(b.bogi_box(["ㄱ. ...", "ㄴ. ..."]))
b.add(b.choice_grid_5("①", "②", "③", "④", "⑤"))
b.set_answer_key_page(answers=[("1", "①")],
                      explanations=[("1. [정답 ①]", "해설 한두 문장")])
b.save("output/시험지명.docx")
```

```
exam-build build.py
```

- 머리글의 시험명·학교·과목·시행일은 시험지에 인쇄된 대로 적는다.
- 블록 종류: `q_stem`(발문), `group_header`([9-10] 같은 묶음 안내), `passage_para`(지문),
  `bogi_box`(보기), `dialogue_box`(대화), `box`(테두리 상자), `simple_table`(표),
  `image_para`(그림), `inner_side_by_side`(그림 옆 글), `blank_line`, `col_break`.
- 선지: 긴 문장은 `choice_lines([...])`, 짧은 조합형은 `choice_grid_3_2` 나 `choice_grid_5`,
  중간 길이는 `choice_grid_2_2_1`.
- 본문 안에서 `<u>밑줄</u>`, `<b>굵게</b>`, `<i>기울임</i>`, `<box>테두리</box>` 를 쓸 수 있다 (겹쳐 쓰기는 안 된다).
- 경로는 `/` 로 쓴다. 문서는 `docx_out` 폴더에 저장한다 (사용자가 경로를 지정했으면 그곳).
- `Saved valid OOXML docx: ...` 가 출력되면 성공이다. 예외가 나면 메시지에 적힌 구조 문제를 고친다.

## 7. 최종 보고

보고서는 직접 쓰지 않고 `exam-report` 로 만든다. 먼저 전처리 폴더(`<out>/<시험지명>/`)에
`report_input.json` 을 쓴다.

```json
{
  "docx": "output/시험지명.docx",
  "parsing": {"verified_lines": 128, "corrected_lines": 31, "unreadable": 0,
              "questions": 24, "figures_inserted": 12},
  "answers": [{"q": "1", "answer": "③", "confidence": 0.95, "note": ""}],
  "usage": [{"role": "main", "model": "<당신의 모델>", "calls": 1, "tokens": null},
            {"role": "vision", "model": "exam-vision (<models.vision>)", "calls": 7, "tokens": null},
            {"role": "answer", "model": "exam-answer (<models.answer>)", "calls": 1, "tokens": null}]
}
```

- `parsing.verified_lines`: 저신뢰 라인 중 `exam-vision` 이 실제로 확인한 수.
  `corrected_lines`: 그중 초안과 달라 고친 수. `unreadable`: `[판독 불가]` 로 남긴 수.
- `answers`: `exam-answer` 가 준 전 문항의 정답·확신도·note 를 그대로 옮긴다.
- `usage`: 이번 작업에서 실제로 위임한 횟수를 센 그대로 적는다. 토큰 수는 환경이 알려줄 때만 적고,
  모르면 `null` 로 둔다. 추정해서 채우지 않는다.

```
exam-report <out>/<시험지명>
```

`exam-report` 는 `docx` 파일이 실제로 있을 때 결과 폴더에 `.done` 을 만든다. 이 파일이 "이 PDF 는
변환이 끝났다"는 유일한 표시이므로 직접 만들거나 지우지 않는다. 중간에 멈추면 `.done` 이 없고,
다음에 `transcript_N.md` 등 저장된 중간 결과부터 이어서 한다.

출력된 보고서를 고치지 않고 그대로 사용자에게 전달한다. 보고서는 결과 경로, 파싱 신뢰도(글자를 맞게
옮겼는가), 정답 검증 신뢰도(정답이 맞는가), 사람 확인이 필요한 문항, 모델 사용량을 나눠 보여준다.
두 신뢰도는 출처가 달라 하나로 합쳐 말하지 않는다. `주의` 항목이 있으면 빠진 입력을 채워 다시 실행한다.

마지막으로 크롭 이미지·컨택트 시트·빌드 스크립트 같은 중간 파일을 정리할지 사용자에게 묻는다.
전처리 폴더와 최종 문서는 지우지 않는다.
