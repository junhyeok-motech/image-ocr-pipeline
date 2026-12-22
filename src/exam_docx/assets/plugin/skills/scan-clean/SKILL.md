---
name: scan-clean
description: 스캔한 시험지 이미지에서 학생 필기를 제거하고 원안으로 복원한다. 스캔 폴더 경로를 받아 정리된 PNG를 출력. 시험지, 답안지, 필기 제거, 스캔 정리 요청 시 사용.
---

## 설치 확인

```
scan-clean --version
```

없으면:

```
uv tool install git+https://github.com/junhyeok-motech/image-ocr-pipeline
exam-setup
```

## 실행

작업 폴더에 `config.yaml`(scans, out, blank, concurrency, dark, pad)이 있으면 그대로:

```
scan-clean --json
```

(`config.yaml` 템플릿은 `exam-setup` 으로 생성)

없거나 덮어쓸 때:

```
scan-clean --scans <dir> --blank <blank.png> --out <dir> --json
```

- 이미 처리된 파일은 `<파일>.done` 마커로 건너뛴다. 전부 다시 하려면 `--force`.
- `--dark N`: 어두운 픽셀 임계값(기본 160). 연필이 안 지워지면 올리고, 인쇄가 지워지면 내린다.

## 로그

진행 상황은 stderr로 한 줄씩 나온다 (stdout은 `--json` 요약 전용):

```
[start] total=30 todo=25 skipped=5 concurrency=2
[1/25] 006.png ok boxes=41 ink=3.1%  elapsed=2s eta=48s
...
[done] processed=25 failed=0 skipped=5 elapsed=51s
```

장시간 작업이면 백그라운드로 돌리고 stderr 마지막 줄만 확인해 진행률·ETA를 보고한다.

## 규칙

- **stdout의 JSON만 읽는다. 입력/출력 이미지 파일을 절대 열지 않는다.**
- `failed > 0` 일 때만 해당 파일명과 error를 사용자에게 보고한다.
- 결과 품질 판단은 사용자에게 맡긴다. 확인용 스크린샷이나 이미지 보기를 하지 않는다.

## 출력 예

```json
{"total": 7, "todo": 2, "processed": 2, "failed": 0, "skipped": 5, "elapsed_s": 4.1, "out": "cleaned",
 "files": [{"in": "001.png", "out": "001.png", "boxes": 41, "ink_removed_pct": 3.1}]}
```
