# image-ocr-pipeline

스캔 시험지 파이프라인 (크로스플랫폼, UV-Python 기반):

1. **scan-clean** — 스캔 이미지에서 필기 제거
2. **exam-preprocess** — 시험지 PDF 렌더링 + OCR 초안/신뢰도/그림 후보 추출 (LLM 토큰 최적화용 전처리)
3. **exam-pdf-tools / exam-contact-sheet** — 그림 크롭·검수 유틸
4. **exam_docx.builder** — 양일중·호곡중 스타일 A4 2단 시험지 .docx 빌더 (strict OOXML)

## 설치 (Windows / macOS / Linux 공통)

```
uv tool install git+https://github.com/junhyeok-motech/image-ocr-pipeline
exam-setup
```

`exam-setup` 은 패키지에 내장된 에이전트 스킬(`exam-to-docx`, `scan-clean`)을 Antigravity 전역
스킬 폴더(`~/.gemini/config/skills/`)에 복사하고, 현재 폴더에 `config.yaml` 템플릿을 만든다
(이미 있으면 유지). 프로젝트 한정 설치는 `exam-setup --workspace` (`./.agents/skills/`),
다른 에이전트는 `--skills-dir <폴더>`.

Antigravity 에서는 에이전트에게 이 저장소 주소를 주고 "설치해줘" 라고 하면 위 두 줄을 수행한다.
업데이트: `uv tool upgrade image-ocr-pipeline` 후 `exam-setup` 재실행.

## 사용 흐름 (에이전트)

1. 사용자가 깃헙 주소로 설치 (`uv tool install ...` + `exam-setup`)
2. 스킬 활성화 → `config.yaml` 로드 (모델·경로 설정)
3. `exam-preprocess <pdf> --json` 으로 OCR 전처리 → 저신뢰 라인·그림 후보만 선별 검증
4. `.docx` 생성 → 결과 폴더·.done·confidence·총 사용량 보고

## 설정 (config.yaml)

`exam-setup` 이 작업 폴더에 생성한다 (원본: `src/exam_docx/assets/config.yaml`). 작업 폴더에
있으면 자동 로드, CLI 인자가 우선. 사용자가 직접 보고 수정하는 파일이다.

```yaml
# scan-clean
scans: scans        # 스캔 폴더
out: cleaned        # 결과 폴더
blank: null         # 원안 이미지, 없으면 흰색
concurrency: 2
dark: 160
pad: 2

# exam-to-docx
exam:
  out: exam_out            # 전처리 결과 폴더
  docx_out: output         # 최종 .docx 폴더
  conf_threshold: 0.85     # OCR 저신뢰 판정 기준
  models:
    vision: "Gemini Hydrogen"     # 이미지 판독용 하위 모델
    answer: "Gemini Neon (High)"  # 정답 검증용 상위 모델
```

## CLI

```
scan-clean --scans ./scans --blank blank.png --out cleaned --json
exam-preprocess exam.pdf --json          # 렌더링 + OCR + 그림 후보 → exam_out/
exam-pdf-tools render exam.pdf pages/    # 페이지 PNG 렌더링만
exam-pdf-tools crop page_1.png fig.png 0.1 0.2 0.3 0.25 0 0 0.2 0.1   # 뒤 4개: 흰색으로 지울 영역
exam-contact-sheet figs/ sheet.png 3     # 크롭 검수용 컨택트 시트
exam-build build.py                      # ExamDocxBuilder 스크립트 실행 (.docx 생성)
exam-report exam_out/<시험지명>           # 최종 보고서 (파싱 신뢰도 / 정답 검증 신뢰도 / 사용량)
```

- 모든 CLI 는 파이프 출력이 UTF-8 고정, 요약 JSON 은 ASCII 이스케이프라 OS·콘솔 인코딩과 무관.
- 인자에 따옴표·JSON·셸 전용 문법이 필요 없도록 설계 (PowerShell/bash/zsh/cmd 동일 명령).

- 처리된 입력은 `.done` 마커가 생기고 다음 실행 때 건너뜀. `--force` 로 전부 재처리.
- 진행 로그는 stderr, stdout은 `--json` 요약 전용 (에이전트 파싱용).

## 테스트

`test/` 폴더는 로컬 전용 자산(실제 시험지 스캔)을 사용하므로 **git에 올리지 않는다**
(.gitignore 처리). 로컬에서:

```
uv sync
uv run pytest test/ -v
```
