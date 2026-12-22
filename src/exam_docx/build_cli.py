"""exam-build: 시험지 빌드 스크립트 실행기 (크로스플랫폼).

  exam-build <build.py> [args...]

`uv tool install` 로 설치하면 exam_docx 패키지는 격리된 환경에 있어 시스템 python 에서
import 할 수 없다. 이 명령은 그 환경의 인터프리터로 스크립트를 실행하므로
`from exam_docx.builder import ExamDocxBuilder` 가 OS·python 설치 여부와 무관하게 동작한다.
"""
import sys
from pathlib import Path

from ._io import read_text_any, safe_stdio


def main(argv=None):
    safe_stdio()
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__, file=sys.stderr)
        return 0 if argv else 1
    script = Path(argv[0])
    if not script.is_file():
        print(f"build script not found: {script}", file=sys.stderr)
        return 1
    sys.argv = [str(script)] + list(argv[1:])
    sys.path.insert(0, str(script.resolve().parent))
    code = compile(read_text_any(script), str(script), "exec")
    exec(code, {"__name__": "__main__", "__file__": str(script)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
