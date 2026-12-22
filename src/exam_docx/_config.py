"""config.yaml 읽기. yaml 만 의존하므로 가벼운 명령(exam-setup, exam-report)도 부담 없이 쓴다."""
import copy
from pathlib import Path

import yaml

from ._io import read_text_any

DEFAULTS = {
    "inbox": ".",             # 파일을 지정하지 않았을 때 PDF 를 찾는 폴더
    "out": "exam_out",        # 전처리 결과 폴더
    "docx_out": "output",     # 최종 .docx 폴더 (inbox 탐색에서 제외)
    "render_width": 1600,
    "render_height": 2266,
    "conf_threshold": 0.85,   # 이 미만이면 저신뢰(확대 검증 대상)로 플래그
    "fig_min_area": 0.005,    # 페이지 면적 대비 그림 후보 최소 비율
    "ocr_lang": "korean",     # OCR 인식 언어 (korean/ch/en/japan ...)
    "answer_conf_threshold": 0.8,  # 정답 신뢰도. 미만이면 사람 확인 필요로 표시
    "models": {               # Antigravity 서브에이전트 모델 등급 (inherit/flash/pro)
        "vision": "flash",    # 이미지 판독·검수 (exam-vision)
        "answer": "inherit",  # 정답·해설 작성·검증 (exam-answer). 대화에서 고른 모델을 그대로 쓴다
    },
}


def read_yaml(path):
    """YAML 파일을 dict 로 읽는다. 파일이 없거나 비어 있으면 {}."""
    p = Path(path)
    return (yaml.safe_load(read_text_any(p)) or {}) if p.exists() else {}


def overlay(defaults, values):
    """defaults 위에 values 를 덮은 새 dict. 값을 비워 둔 키(None)는 기본값을 유지하고,
    dict 값은 한 단계 병합한다."""
    cfg = copy.deepcopy(defaults)
    for k, v in (values or {}).items():
        if v is None:
            continue
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def load_config(path="config.yaml"):
    """config.yaml 의 exam: 섹션."""
    return overlay(DEFAULTS, read_yaml(path).get("exam"))
