# scan-clean

스캔한 시험지에서 필기 제거 (최소 구성).

```
uv tool install git+https://github.com/junhyeok-motech/image-ocr-pipeline
scan-clean ./scans --blank blank.png --out cleaned --json
```

- `skill/SKILL.md` 를 Antigravity skills 폴더에 복사하면 에이전트가 명령 한 줄로 호출.

## 설정

`config.yaml` (작업 폴더에 두면 자동 로드, CLI 인자가 우선):

```yaml
scans: scans        # 스캔 폴더
out: cleaned        # 결과 폴더
blank: null         # 원안 이미지, 없으면 흰색
concurrency: 2
dark: 160
pad: 2
```

처리된 파일은 `scans/<name>.done` 마커가 생기고 다음 실행 때 건너뜀. `--force` 로 전부 재처리.
