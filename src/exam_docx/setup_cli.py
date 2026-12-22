"""exam-setup: 작업 폴더에 Antigravity 플러그인과 설정을 설치 (크로스플랫폼).

  exam-setup [--dir 작업폴더] [--force] [--json]

작업 폴더(기본: 현재 폴더)에 두 가지를 만든다.

- .agents/plugins/exam-to-docx/   플러그인 (스킬 + 서브에이전트)
    skills/exam-to-docx, skills/scan-clean
    agents/exam-vision.md   이미지 판독 담당 (config 의 exam.models.vision 등급)
    agents/exam-answer.md   정답 검증 담당 (config 의 exam.models.answer 등급)
- config.yaml                     사용자가 보고 고치는 설정

플러그인은 **이 작업 폴더에서만** 로드된다. 전역에는 아무것도 설치하지 않으므로
다른 프로젝트의 에이전트 동작은 바뀌지 않는다.

config.yaml 은 사용자 파일이라 --force 없이는 덮어쓰지 않는다. 플러그인은 패키지 소유물이라
실행할 때마다 최신 내용과 현재 config.yaml 의 모델 등급으로 다시 만든다.
모델 등급을 바꿨다면 config.yaml 을 고친 뒤 exam-setup 을 다시 실행하고 새 대화를 연다.
"""
import argparse
import shutil
import sys
from importlib import resources
from pathlib import Path

from . import __version__
from ._io import emit_json, safe_stdio
from ._config import DEFAULTS, load_config

PLUGIN_NAME = "exam-to-docx"
MODEL_TIERS = ("inherit", "flash", "pro")  # Antigravity 서브에이전트 model 필드 허용값


def assets_dir():
    return Path(str(resources.files("exam_docx"))) / "assets"


def install_config(work_dir, force=False):
    target = Path(work_dir) / "config.yaml"
    if target.exists() and not force:
        return target, False
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(assets_dir() / "config.yaml", target)
    return target, True


def install_plugin(work_dir, models):
    """플러그인을 <work_dir>/.agents/plugins/exam-to-docx 에 설치하고 경로를 반환."""
    target = Path(work_dir) / ".agents" / "plugins" / PLUGIN_NAME
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(assets_dir() / "plugin", target)
    for agent in sorted((target / "agents").glob("*.md")):
        text = agent.read_text(encoding="utf-8")
        for role, tier in models.items():
            text = text.replace("{{%s_model}}" % role, tier)
        agent.write_text(text, encoding="utf-8", newline="\n")
    return target


def main(argv=None):
    safe_stdio()
    p = argparse.ArgumentParser(prog="exam-setup", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", default=".", help="작업 폴더 (기본 현재 폴더)")
    p.add_argument("--force", action="store_true", help="기존 config.yaml 도 템플릿으로 덮어쓰기")
    p.add_argument("--json", action="store_true", help="결과 JSON만 stdout으로 출력")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)

    work = Path(a.dir).resolve()
    config_path, created = install_config(work, a.force)
    models = load_config(config_path)["models"]
    roles = DEFAULTS["models"]  # 역할 이름 = agents/exam-<역할>.md
    bad = {k: v for k, v in models.items() if k not in roles or v not in MODEL_TIERS}
    if bad:
        print(f"config.yaml 의 exam.models 가 잘못되었습니다: {bad}\n"
              f"역할: {', '.join(roles)} / 허용값: {', '.join(MODEL_TIERS)}\n"
              f"Antigravity 서브에이전트는 모델 이름(Neon, Helium 등)을 받지 않고 등급만 받습니다. "
              f"특정 모델을 쓰려면 inherit 로 두고 대화를 그 모델로 시작하세요.", file=sys.stderr)
        return 1
    plugin_dir = install_plugin(work, models)

    result = {
        "version": __version__,
        "work_dir": str(work),
        "plugin_dir": str(plugin_dir),
        "skills": sorted(d.name for d in (plugin_dir / "skills").iterdir() if d.is_dir()),
        "agents": {f"exam-{role}": tier for role, tier in models.items()},
        "config": str(config_path),
        "config_created": created,
    }
    print(f"[plugin] {plugin_dir}", file=sys.stderr)
    print("[agents] " + " ".join(f"{k}={v}" for k, v in result["agents"].items()), file=sys.stderr)
    print(f"[config] {config_path} ({'created' if created else 'kept existing'})", file=sys.stderr)
    print("[next] 새 대화를 열고 /exam-to-docx 를 입력하세요", file=sys.stderr)
    if a.json:
        emit_json(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
