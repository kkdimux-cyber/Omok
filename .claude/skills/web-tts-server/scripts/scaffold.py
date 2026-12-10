"""광포 보이스 서버 프로젝트 만들기 / 엔진 코드 갱신.

  python scaffold.py --dest ~/gwangpo-voice            # 새 프로젝트 (server/, data/, run.sh, run.ps1, .gitignore)
  python scaffold.py --dest ~/gwangpo-voice --update   # content-tts-longform 의 gwangpo_tts 만 다시 복사(데이터는 그대로)

만드는 구조
  gwangpo-voice/
    server/app.py, requirements.txt, tests/   ← 이 스킬의 template/server
    server/gwangpo_tts/                         ← content-tts-longform/scripts/gwangpo_tts 사본(VENDORED.txt 에 출처)
    studio/                                     ← web-voice-studio 스킬이 채운다
    data/ (voices/, jobs/, cache/, recordings/, lexicon.tsv, recording-script-ko.md)   ← 커밋 금지
    run.sh, run.ps1, .gitignore, README.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

def find_skill_path(skill: str, rel: str) -> Path:
    """다른 광포 보이스 스킬의 파일을 찾는다. 스킬이 저장소(.claude/skills), 전역(~/.claude/skills),
    계정 동기화 폴더(~/.claude/skills/synced/<id>/) 어디에 있든 찾도록 여러 곳을 본다.
    환경 변수 GWANGPO_SKILLS 에 스킬들이 든 폴더를 주면 그곳을 먼저 본다."""
    import os
    roots = []
    if os.environ.get("GWANGPO_SKILLS"):
        roots.append(Path(os.environ["GWANGPO_SKILLS"]))
    roots.append(Path(__file__).resolve().parents[2])           # 같은 폴더에 나란히 설치된 경우
    home = Path.home() / ".claude" / "skills"
    roots += [home, *sorted(home.glob("*")), *sorted(home.glob("*/*"))]
    roots += [d / ".claude" / "skills" for d in (Path.cwd(), *Path.cwd().parents)]
    for r in roots:
        p = r / skill / rel
        if p.exists():
            return p
    sys.exit(f"{skill} 스킬을 찾을 수 없습니다({rel}). 광포 보이스 스킬 5개를 같은 곳에 설치하거나 GWANGPO_SKILLS 를 지정하세요.")


SKILL = Path(__file__).resolve().parents[1]
TEMPLATE = SKILL / "template"
ENGINE = find_skill_path("content-tts-longform", "scripts/gwangpo_tts")
LEXICON = find_skill_path("content-tts-longform", "scripts/examples/lexicon.tsv")
REC_SCRIPT = find_skill_path("content-voice-dataset", "references/recording-script-ko.md")

README = """# 광포 보이스

나만 쓰는 TTS. 내 목소리 모델로 길이 제한 없는 대본을 음성·자막으로 만든다.

## 실행
1. 엔진을 설치한 가상환경을 켠다 (CPU 기본: MOSS-TTS-Nano, content-voice-model 스킬 참고).
2. `pip install -r server/requirements.txt`
3. 목소리 폴더를 `data/voices/<id>/voice.json` 에 두거나, 다른 곳이면 `GWANGPO_VOICES=<그 폴더>`.
4. `./run.sh` (Windows: `./run.ps1`) → http://127.0.0.1:7788 → 토큰은 `data/.token`.
엔진 없이 화면만 시험: `GWANGPO_ENGINE=dummy ./run.sh`
CPU 스레드 조절: `GWANGPO_THREADS=4 ./run.sh` (PC로 다른 일을 같이 할 때)

## 폴더
- `server/` API 서버(FastAPI). `server/gwangpo_tts/` 는 content-tts-longform 스킬의 사본이다. 직접 고치지 말고 스킬을 고친 뒤 `scaffold.py --update`.
- `studio/` 화면(web-voice-studio 스킬).
- `data/` 목소리·작업·캐시·녹음. **커밋하지 않는다.**

## 밖에서(폰) 쓰기
기본은 내 PC 에서만 열린다. 밖에서 쓰려면 Tailscale 또는 Cloudflare Tunnel + Access(내 이메일만 허용)를 쓴다.
포트를 공유기에서 직접 열지 않는다.
"""


def digest(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*.py")):
        h.update(p.relative_to(folder).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def vendor_engine(dest: Path) -> None:
    target = dest / "server" / "gwangpo_tts"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(ENGINE, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (target / "VENDORED.txt").write_text(
        f"source: .claude/skills/content-tts-longform/scripts/gwangpo_tts\ndigest: {digest(ENGINE)}\n"
        f"copied: {datetime.now().isoformat(timespec='seconds')}\n이 폴더를 직접 고치지 말 것. 스킬을 고친 뒤 scaffold.py --update.\n",
        encoding="utf-8")
    print(f"엔진 코드 복사: {target} (digest {digest(ENGINE)})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="광포 보이스 서버 프로젝트")
    ap.add_argument("--dest", required=True)
    ap.add_argument("--update", action="store_true", help="엔진 코드와 서버 템플릿만 갱신(data 는 그대로)")
    ap.add_argument("--force", action="store_true", help="비어 있지 않은 폴더에도 만든다")
    a = ap.parse_args(argv)
    dest = Path(a.dest).expanduser().resolve()

    if a.update:
        if not (dest / "server" / "app.py").exists():
            sys.exit(f"광포 보이스 프로젝트가 아닙니다: {dest}")
        for f in ("app.py", "requirements.txt"):
            shutil.copy(TEMPLATE / "server" / f, dest / "server" / f)
        shutil.copytree(TEMPLATE / "server" / "tests", dest / "server" / "tests", dirs_exist_ok=True)
        vendor_engine(dest)
        return 0

    if dest.exists() and any(dest.iterdir()) and not a.force:
        sys.exit(f"비어 있지 않은 폴더입니다: {dest} (--force 로 덮어쓰기, 또는 --update)")
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copytree(TEMPLATE / "server", dest / "server", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
    for f in ("run.sh", "run.ps1"):
        shutil.copy(TEMPLATE / f, dest / f)
    (dest / "run.sh").chmod(0o755)
    shutil.copy(TEMPLATE / "gitignore.txt", dest / ".gitignore")
    (dest / "README.md").write_text(README, encoding="utf-8")
    vendor_engine(dest)
    data = dest / "data"
    for d in ("voices", "jobs", "cache", "recordings"):
        (data / d).mkdir(parents=True, exist_ok=True)
    if LEXICON.exists() and not (data / "lexicon.tsv").exists():
        shutil.copy(LEXICON, data / "lexicon.tsv")
    if REC_SCRIPT.exists():
        shutil.copy(REC_SCRIPT, data / "recording-script-ko.md")
    dummy = data / "voices" / "dummy"
    dummy.mkdir(exist_ok=True)
    (dummy / "voice.json").write_text(json.dumps({"id": "dummy", "name": "테스트(가짜 엔진)", "engine": "dummy"},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    (dest / "studio").mkdir(exist_ok=True)
    print(f"만듦: {dest}")
    print("다음: web-voice-studio 스킬로 studio/ 를 채우고, 목소리를 data/voices/ 에 넣은 뒤 ./run.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
