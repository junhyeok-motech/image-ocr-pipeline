"""exam-setup: 에이전트용 스킬·설정 설치 (크로스플랫폼).

  exam-setup [--workspace | --skills-dir DIR] [--config-dir DIR] [--force] [--json]

- 스킬: 패키지에 내장된 SKILL.md 들을 에이전트 스킬 폴더에 복사한다.
    기본(전역)   ~/.gemini/config/skills/<name>/SKILL.md   (Antigravity 전역 발견 위치)
    --workspace  ./.agents/skills/<name>/SKILL.md          (프로젝트 한정, VCS 공유용)
    --skills-dir 임의 폴더 (다른 에이전트용)
  스킬은 패키지 소유물이므로 항상 최신으로 덮어쓴다.
- 설정: --config-dir(기본 현재 폴더)에 config.yaml 이 없으면 기본 템플릿을 만든다.
  사용자가 수정하는 파일이므로 --force 없이는 덮어쓰지 않는다.
"""
import argparse
import shutil
import sys
from importlib import resources
from pathlib import Path

from . import __version__
from ._io import emit_json, safe_stdio


def assets_dir():
    return Path(str(resources.files("exam_docx"))) / "assets"


def default_skills_dir(workspace=False):
    if workspace:
        return Path.cwd() / ".agents" / "skills"
    return Path.home() / ".gemini" / "config" / "skills"


def install_skills(dest):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    installed = []
    for skill in sorted((assets_dir() / "skills").iterdir()):
        if not (skill / "SKILL.md").is_file():
            continue
        target = dest / skill.name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(skill, target)
        installed.append(skill.name)
    return installed


def install_config(config_dir, force=False):
    target = Path(config_dir) / "config.yaml"
    if target.exists() and not force:
        return target, False
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(assets_dir() / "config.yaml", target)
    return target, True


def main(argv=None):
    safe_stdio()
    p = argparse.ArgumentParser(prog="exam-setup", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--workspace", action="store_true",
                   help="현재 폴더의 .agents/skills 에 설치 (기본: 전역)")
    g.add_argument("--skills-dir", help="스킬 설치 폴더 직접 지정")
    p.add_argument("--config-dir", default=".", help="config.yaml 을 만들 폴더 (기본 현재 폴더)")
    p.add_argument("--force", action="store_true", help="기존 config.yaml 도 템플릿으로 덮어쓰기")
    p.add_argument("--json", action="store_true", help="결과 JSON만 stdout으로 출력")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)

    skills_dir = Path(a.skills_dir) if a.skills_dir else default_skills_dir(a.workspace)
    skills = install_skills(skills_dir)
    config_path, created = install_config(a.config_dir, a.force)

    result = {
        "version": __version__,
        "skills_dir": str(skills_dir),
        "skills": skills,
        "config": str(config_path.resolve()),
        "config_created": created,
    }
    print(f"[skills] {', '.join(skills)} -> {skills_dir}", file=sys.stderr)
    print(f"[config] {config_path.resolve()} "
          f"({'created' if created else 'kept existing'})", file=sys.stderr)
    if a.json:
        emit_json(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
