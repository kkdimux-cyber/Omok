"""광포 보이스 스튜디오 화면을 서버 프로젝트에 넣는다.

  python install_studio.py --dest ~/gwangpo-voice        # studio/index.html 복사 (있으면 index.html.bak 로 보관)

서버 프로젝트는 web-tts-server 스킬의 scaffold.py 로 먼저 만든다. 화면은 서버가 / 에서 그대로 내보낸다(같은 주소 = 쿠키 인증이 그대로 동작).
"""
import argparse
import shutil
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "template" / "studio"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", required=True, help="광포 보이스 서버 프로젝트 폴더")
    a = ap.parse_args(argv)
    dest = Path(a.dest).expanduser().resolve()
    if not (dest / "server" / "app.py").exists():
        sys.exit(f"서버 프로젝트가 아닙니다: {dest} (web-tts-server 의 scaffold.py 를 먼저)")
    out = dest / "studio"
    out.mkdir(exist_ok=True)
    for f in SRC.iterdir():
        target = out / f.name
        if target.exists() and target.read_bytes() != f.read_bytes():
            shutil.copy(target, target.with_name(target.name + ".bak"))
        shutil.copy(f, target)
        print(f"복사: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
