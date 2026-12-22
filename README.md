# image-ocr-pipeline

스캔한 시험지 PDF를 워드 문서로 변환하는 Antigravity 플러그인과 명령줄 도구.
Windows · macOS · Linux 에서 같은 명령으로 동작한다.

글자는 로컬 OCR이 먼저 뽑고, 이미지는 낮은 등급 모델이 필요한 조각만 보고, 높은 등급 모델은
글로 된 문항만 받아 정답을 검증한다. 모델 사용량을 줄이는 것이 목적이다.

## 설치

작업 폴더(시험지 PDF를 둘 폴더)에서 두 줄을 실행한다.

```
uv tool install git+https://github.com/junhyeok-motech/image-ocr-pipeline
exam-setup
```

`uv` 가 없으면 먼저 설치한다: https://docs.astral.sh/uv/getting-started/installation/

- 첫 줄은 명령줄 도구를 설치한다 (컴퓨터에 한 번).
- 둘째 줄은 **현재 폴더에** Antigravity 플러그인(`.agents/plugins/exam-to-docx/`)과
  설정 파일(`config.yaml`)을 만든다 (작업 폴더마다 한 번).

플러그인은 그 폴더에서만 로드된다. 전역에는 아무것도 설치하지 않으므로 다른 프로젝트의
에이전트 동작은 바뀌지 않는다.

> **에이전트에게**: 사용자가 이 저장소 주소를 주며 설치를 요청하면, 사용자의 작업 폴더에서 위
> 두 줄을 한 줄씩 실행한다. 끝나면 "새 대화를 열고 `/exam-to-docx` 를 입력하세요"라고 안내한다
> (플러그인의 스킬과 서브에이전트는 새 대화부터 로드된다).

업데이트는 `uv tool upgrade image-ocr-pipeline` 후 작업 폴더에서 `exam-setup` 을 다시 실행한다.
제거는 `uv tool uninstall image-ocr-pipeline` 과 작업 폴더의 `.agents/plugins/exam-to-docx` 삭제.

## 사용

1. 작업 폴더에 시험지 PDF를 넣는다.
2. Antigravity 에서 그 폴더를 열고, 정답 검증에 쓸 모델을 고른 새 대화에 `/exam-to-docx` 를 입력한다
   ("이 시험지 워드로 변환해줘"처럼 말해도 된다).
3. 에이전트가 미처리 PDF를 찾아 변환하고, 마지막에 보고서를 보여준다.

보고서에는 결과 파일 위치, 파싱 신뢰도(글자를 맞게 옮겼는가), 정답 검증 신뢰도(정답이 맞는가),
사람이 확인해야 할 문항, 모델 사용량이 나뉘어 나온다. 이미 전처리한 PDF는 OCR을 다시 하지 않는다.

## 설정 (config.yaml)

`exam-setup` 이 작업 폴더에 만든다. 직접 열어 고치면 된다.

```yaml
exam:
  inbox: .                 # 변환할 PDF 를 두는 폴더
  out: exam_out            # 전처리 결과 폴더
  docx_out: output         # 최종 .docx 폴더
  ocr_lang: korean         # OCR 인식 언어 (scan-clean 도 이 값을 쓴다)
  conf_threshold: 0.85     # OCR 신뢰도. 미만 라인은 이미지로 다시 확인
  answer_conf_threshold: 0.8   # 정답 확신도. 미만 문항은 '사람 확인 필요'
  models:
    vision: flash          # 이미지 판독 담당 (exam-vision)
    answer: inherit        # 정답 검증 담당 (exam-answer)
```

`models` 는 Antigravity 서브에이전트의 모델 등급이다. 모델 이름(Neon, Helium 등)은 쓸 수 없고
아래 셋 중 하나만 된다. 바꾼 뒤에는 `exam-setup` 을 다시 실행하고 새 대화를 연다.

| 값 | 뜻 |
| --- | --- |
| `inherit` | 대화창에서 고른 모델을 그대로 쓴다 |
| `flash` | 대화창 모델과 무관하게 가벼운 등급으로 고정 |
| `pro` | 대화창 모델과 무관하게 상위 등급으로 고정 |

기본 구성에서는 **대화를 정답 검증에 쓸 모델(예: Gemini Neon)로 시작한다.** 정답 검증은 그
모델로, 이미지 판독은 가벼운 등급으로 돈다. `flash` · `pro` 가 실제로 어느 모델인지는
Antigravity 문서에 없으므로, 한 번 실행한 뒤 사용량 화면에서 확인한다.

같은 파일 위쪽의 `scans` · `out` · `blank` · `dark` 등은 필기 제거 도구 `scan-clean` 의 설정이다.
`scan-clean` 은 인쇄 글자를 찾을 때 `exam.ocr_lang` 의 언어 모델을 쓴다.

## 구성

| 구성 요소 | 하는 일 |
| --- | --- |
| 스킬 `exam-to-docx` | 변환 절차서. 에이전트가 읽고 따른다 |
| 스킬 `scan-clean` | 스캔 이미지에서 필기 제거 |
| 서브에이전트 `exam-vision` | 크롭·개요 이미지 판독 |
| 서브에이전트 `exam-answer` | 정답 풀이, 해설, 문항별 확신도 |

## 명령

에이전트가 쓰는 명령이지만 직접 실행해도 된다.

```
exam-setup                               # 현재 폴더에 플러그인과 config.yaml 설치
exam-preprocess --json                   # inbox 의 미처리 PDF 전부: 렌더링 + OCR + 그림 후보
exam-preprocess exam.pdf --json          # PDF 하나만
exam-pdf-tools render exam.pdf pages     # 페이지 PNG 렌더링만
exam-pdf-tools crop page_1.png fig.png 0.1 0.2 0.3 0.25           # 비율 좌표로 자르기
exam-pdf-tools crop page_1.png fig.png 0.1 0.2 0.3 0.25 0 0 0.2 0.1   # 뒤 4개: 흰색으로 지울 영역
exam-contact-sheet figs sheet.png 3      # 자른 그림을 한 장으로 모으기
exam-build build.py                      # ExamDocxBuilder 스크립트 실행 (.docx 생성)
exam-report exam_out/<시험지명>           # 최종 보고서
scan-clean --scans scans --out cleaned --json   # 필기 제거
```

- `exam-preprocess` · `exam-setup` · `scan-clean` 은 진행 로그를 stderr 로 내고, stdout 에는 `--json` 요약만 쓴다.
- 출력은 UTF-8 로 고정되고 요약 JSON 은 ASCII 로 이스케이프되어, 운영체제나 콘솔 설정과 무관하게 읽힌다.
- 인자에 따옴표나 JSON 이 필요 없어 PowerShell · bash · zsh · cmd 에서 같은 명령을 쓴다.
- 결과 폴더의 `.preprocessed` 는 OCR 전처리가 끝났다는 표시, `.done` 은 docx 와 보고서까지 끝났다는 표시다.
  전처리는 `.preprocessed` 가 있으면 건너뛰고 `--force` 로 다시 한다. (`scan-clean` 은 입력 이미지 옆에 `.done` 을 남긴다.)
- 한국어 OCR 모델(약 23MB)은 첫 실행 때 한 번 내려받는다.

## 개발

```
uv sync
uv run pytest test -v
```

`test/` 는 실제 시험지 스캔을 쓰는 로컬 전용 테스트라 저장소에 올리지 않는다(.gitignore).
