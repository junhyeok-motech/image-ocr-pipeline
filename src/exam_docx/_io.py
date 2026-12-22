"""CLI 입출력 공통 처리 (크로스플랫폼)."""
import json
import sys


def safe_stdio():
    """파이프 출력 인코딩을 UTF-8로 고정한다.

    Windows에서 파이프 stdout은 로캘 코드페이지(cp949 등)라 한글 경로·파일명이
    깨지거나 UnicodeEncodeError가 난다. 에이전트는 UTF-8로 읽으므로 OS와 무관하게 통일.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except Exception:
            pass


def emit_json(obj):
    """에이전트 파싱용 요약 JSON. ASCII 이스케이프라 어떤 콘솔 인코딩에서도 안전."""
    print(json.dumps(obj, ensure_ascii=True))
