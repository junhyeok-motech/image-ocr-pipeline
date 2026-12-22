"""OpenCV 이미지 입출력과 OCR 엔진·결과 변환. exam-preprocess 와 scan-clean 이 함께 쓴다."""
import functools
from pathlib import Path

import cv2
import numpy as np


def imread_unicode(path):
    """한글 등 비ASCII 경로에서도 동작하는 imread (Windows cv2.imread 한계 우회). 실패 시 None."""
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite_unicode(path, img):
    """비ASCII 경로에서도 동작하는 imwrite. 형식은 확장자로 정한다. 성공 여부 반환."""
    ok, buf = cv2.imencode(Path(path).suffix, img)
    if ok:
        buf.tofile(str(path))
    return ok


def ocr_result_boxes(result):
    """RapidOCR 결과의 사각형 꼭짓점들을 [x1, y1, x2, y2] 목록으로. 결과가 없으면 []."""
    if result is None or result.boxes is None:
        return []
    boxes = []
    for pts in result.boxes:
        pts = np.array(pts, dtype=np.int32)
        x1, y1 = pts.min(axis=0)
        x2, y2 = pts.max(axis=0)
        boxes.append([int(x1), int(y1), int(x2), int(y2)])
    return boxes


@functools.lru_cache(maxsize=None)
def make_engine(lang):
    """언어별 RapidOCR 엔진. 한국어 등 비중국어 모델은 첫 실행 시 1회 다운로드.

    엔진마다 첫 추론이 수 초 느리므로 프로세스당 언어별로 하나만 만들어 재사용한다
    (inbox 의 PDF 여러 개를 한 번에 처리할 때 효과).
    """
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
    if lang in (None, "", "ch", "default"):
        return RapidOCR()
    return RapidOCR(params={
        "Rec.lang_type": getattr(LangRec, lang.upper()),
        "Rec.ocr_version": OCRVersion.PPOCRV4,
        "Rec.model_type": ModelType.MOBILE,
    })
