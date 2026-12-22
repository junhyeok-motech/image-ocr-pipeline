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


def read_text_any(path):
    """에이전트·사용자가 만든 텍스트 파일을 인코딩에 관계없이 읽는다.

    Windows PowerShell 은 `>` 로 쓰면 UTF-16, `Out-File -Encoding utf8` 이면 BOM 붙은
    UTF-8 로 저장한다. macOS/Linux 는 BOM 없는 UTF-8. 셋 다 받아들인다.
    """
    data = open(path, "rb").read()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def emit_json(obj, file=None):
    """에이전트 파싱용 JSON 한 줄. ASCII 이스케이프라 어떤 콘솔 인코딩에서도 안전.

    file 기본은 stdout(요약). 오류 객체는 file=sys.stderr 로 보낸다.
    """
    print(json.dumps(obj, ensure_ascii=True), file=file)
