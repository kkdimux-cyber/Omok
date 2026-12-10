"""광포 보이스 · 목소리 비교 듣기(블라인드).

  python bakeoff.py --voices voices/a/voice.json voices/b/voice.json [--ref dataset/ref.wav] --out bakeoff/

엔진·체크포인트·참조 음성을 바꿔 가며 만든 목소리들로 같은 문장을 만들고, 문장마다 순서를 섞어 A/B/C 로 이름을 붙인다.
listen.html 을 브라우저로 열어 문장마다 가장 나은 것을 고른 뒤 "결과 보기"를 누르면 어느 목소리가 몇 번 뽑혔는지 나온다.
숫자로 보는 지표(results.json): 받아쓰기 글자 오류율(CER, faster-whisper 있을 때), 생성 속도(RTF).
듣는 판단은 사람이 한다. Claude는 소리를 들을 수 없으니 숫자 지표와 사용자의 선택을 함께 보고 정한다.
"""
from __future__ import annotations

import argparse
import html
import json
import random
import shutil
import sys
import time
from pathlib import Path

import soundfile as sf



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


sys.path.insert(0, str(find_skill_path("content-tts-longform", "scripts")))

from gwangpo_tts.assemble import trim_silence  # noqa: E402
from gwangpo_tts.engines import load_voice, make_engine  # noqa: E402
from gwangpo_tts.qa import Verifier, cer  # noqa: E402
from gwangpo_tts.textnorm_ko import normalize  # noqa: E402

DEFAULT_SENTENCES = [
    "안녕하세요, 광포입니다. 오늘도 영상 찾아 주셔서 감사합니다.",
    "결론부터 말씀드리면, 굳이 비싼 장비가 필요하지 않습니다.",
    "정말 이게 된다고요? 와, 이건 진짜 예상 못 했네요!",
    "가격은 3만 9천 원이고, 지금은 20% 할인 중이에요.",
    "이번 영상은 AI 툴 리뷰인데요, 유튜브 스튜디오에서 바로 써 볼게요.",
    "녹음할 때는 방의 울림을 줄이는 게 가장 중요한데, 옷장 안에서 녹음하면 생각보다 훨씬 깨끗한 소리가 나요.",
    "음, 이건 조금 더 생각해 봐야겠네요.",
    "끝까지 봐 주셔서 정말 고맙습니다. 다음 영상에서 만나요.",
]

PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>광포 보이스 비교 듣기</title>
<style>
body{font:16px/1.6 system-ui,sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#1d1d1f;background:#fafafa}
h1{font-size:22px} .s{background:#fff;border:1px solid #e3e3e8;border-radius:12px;padding:14px 16px;margin:14px 0}
.t{font-weight:600;margin-bottom:8px} .row{display:flex;align-items:center;gap:10px;margin:6px 0}
.row b{width:22px} audio{flex:1;height:36px} button{font:inherit;padding:8px 16px;border-radius:8px;border:0;background:#2f6fed;color:#fff;cursor:pointer}
#res{white-space:pre-wrap;background:#fff;border:1px solid #e3e3e8;border-radius:12px;padding:14px;display:none}
.ref{background:#fffbe8}
</style>
<h1>광포 보이스 비교 듣기</h1>
<p>문장마다 이름이 섞여 있습니다. 원래 목소리와 가장 비슷하고 자연스러운 것을 고르세요. 다 고른 뒤 아래 버튼을 누릅니다.</p>
__REF__
__ROWS__
<p><button onclick="reveal()">결과 보기</button></p>
<div id="res"></div>
<script>
const KEY=__KEY__, NAMES=__NAMES__;
function reveal(){const tally={};NAMES.forEach(n=>tally[n]=0);let picked=0;
 document.querySelectorAll('input[type=radio]:checked').forEach(r=>{const v=KEY[r.name][r.value];tally[v]++;picked++;});
 const lines=Object.entries(tally).sort((a,b)=>b[1]-a[1]).map(([n,c])=>`${n}: ${c}번`);
 const map=Object.entries(KEY).map(([s,m])=>`${+s+1}번 문장: `+Object.entries(m).map(([l,n])=>`${l}=${n}`).join(', '));
 const el=document.getElementById('res');el.style.display='block';
 el.textContent=`고른 문장 ${picked}개\\n\\n`+lines.join('\\n')+'\\n\\n'+map.join('\\n');}
</script></html>"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="목소리 블라인드 비교")
    ap.add_argument("--voices", nargs="+", required=True)
    ap.add_argument("--ref", help="원래 목소리(참조 음성) — 페이지 맨 위에 함께 둔다")
    ap.add_argument("--sentences", help="문장 파일(한 줄에 하나). 없으면 기본 8문장")
    ap.add_argument("--out", default="bakeoff")
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--engine-override", dest="engine_override")
    ap.add_argument("--asr", default="auto", help="auto | none | faster-whisper 모델 이름")
    a = ap.parse_args(argv)

    sents = DEFAULT_SENTENCES
    if a.sentences:
        sents = [s.strip() for s in Path(a.sentences).read_text(encoding="utf-8").splitlines() if s.strip()]
    out = Path(a.out)
    (out / "audio").mkdir(parents=True, exist_ok=True)
    verifier = None if a.asr == "none" else Verifier.create(model_size=None if a.asr == "auto" else a.asr)

    names, results, files = [], {}, {}
    for vp in a.voices:
        voice = load_voice(vp)
        name = f"{voice['id']} v{voice.get('version', 1)}"
        if name in names:  # 같은 목소리의 체크포인트 여러 개를 비교할 때
            name += f" ({Path(vp).parent.name}/{Path(vp).stem})"
        names.append(name)
        print(f"== {name}", flush=True)
        eng = make_engine(voice, a.engine_override)
        metrics = {"cer": [], "rtf": []}
        for i, s in enumerate(sents):
            t = time.time()
            audio, sr = eng.synth(normalize(s), a.seed)
            dt = time.time() - t
            audio = trim_silence(audio, sr)
            f = out / "audio" / f"{len(names)}_{i}.wav"
            sf.write(str(f), audio, sr)
            files[(name, i)] = f.name
            metrics["rtf"].append(dt / max(len(audio) / sr, 1e-6))
            if verifier:
                metrics["cer"].append(cer(normalize(s), verifier.transcribe(audio, sr)))
        eng.close()
        del eng
        results[name] = {
            "rtf": round(sum(metrics["rtf"]) / len(metrics["rtf"]), 3),
            "cer": round(sum(metrics["cer"]) / len(metrics["cer"]), 3) if metrics["cer"] else None,
        }

    rng = random.Random(a.seed)
    rows, key = [], {}
    for i, s in enumerate(sents):
        order = names[:]
        rng.shuffle(order)
        key[i] = {}
        cells = []
        for j, n in enumerate(order):
            label = chr(65 + j)
            key[i][label] = n
            cells.append(f'<div class="row"><b>{label}</b><audio controls preload="none" src="audio/{files[(n, i)]}"></audio>'
                         f'<label><input type="radio" name="{i}" value="{label}"> 이게 낫다</label></div>')
        rows.append(f'<div class="s"><div class="t">{i + 1}. {html.escape(s)}</div>{"".join(cells)}</div>')
    ref_html = ""
    if a.ref:
        shutil.copy(a.ref, out / "audio" / ("ref" + Path(a.ref).suffix))
        ref_html = f'<div class="s ref"><div class="t">원래 목소리 (참조)</div><audio controls src="audio/ref{Path(a.ref).suffix}"></audio></div>'
    page = (PAGE.replace("__REF__", ref_html).replace("__ROWS__", "\n".join(rows))
            .replace("__KEY__", json.dumps(key, ensure_ascii=False)).replace("__NAMES__", json.dumps(names, ensure_ascii=False)))
    (out / "listen.html").write_text(page, encoding="utf-8")
    (out / "results.json").write_text(json.dumps({"voices": results, "sentences": sents}, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=1))
    print(f"브라우저로 열기: {out / 'listen.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
