"""광포 보이스 명령줄 도구.

  python -m gwangpo_tts normalize "2026년 6월 10일 3개"
  python -m gwangpo_tts plan   --script 대본.txt [--voice voice.json] [--lexicon lexicon.tsv]
  python -m gwangpo_tts synth  --script 대본.txt --voice voices/gwangpo/voice.json --out work/ [--engine dummy]
  python -m gwangpo_tts regen  --job work/jobs/<id> --chunk 12 [--text "고친 문장"]
  python -m gwangpo_tts resume --job work/jobs/<id>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .chunker import estimate_seconds, plan_chunks
from .pipeline import Runner, create_job, edit_chunk
from .textnorm_ko import load_lexicon, normalize


def _progress(e: dict) -> None:
    t = e.get("type")
    if t == "chunk_done":
        mark = "캐시" if e["cached"] else ("OK" if e["ok"] else "주의 " + ", ".join(e["problems"]))
        print(f"  [{e['done']}/{e['total']}] 조각 {e['index']:>4}  {e.get('seconds') or 0:6.2f}s  {mark}", flush=True)
    elif t in ("status", "warning", "error"):
        print(f"- {e.get('status') or e.get('message')}", flush=True)


def _settings(a) -> dict:
    s = {}
    for k in ("qa", "lufs", "seed", "target_chars", "max_chars", "srt_max_chars", "asr_model"):
        v = getattr(a, k, None)
        if v is not None:
            s[k] = v
    if getattr(a, "formats", None):
        s["formats"] = a.formats.split(",")
    return s


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gwangpo_tts", description="광포 보이스: 길이 제한 없는 대본 → 음성")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("normalize", help="TTS 입력용 정규화 결과 보기")
    p.add_argument("text", nargs="+")
    p.add_argument("--lexicon")

    p = sub.add_parser("plan", help="생성 없이 조각 나누기만 보기")
    p.add_argument("--script", required=True)
    p.add_argument("--lexicon")
    p.add_argument("--target-chars", dest="target_chars", type=int, default=120)
    p.add_argument("--max-chars", dest="max_chars", type=int, default=200)
    p.add_argument("--json", action="store_true")

    for name in ("synth",):
        p = sub.add_parser(name, help="대본으로 음성 만들기")
        p.add_argument("--script", required=True, help="대본 파일(.txt/.md). '-' 이면 표준입력")
        p.add_argument("--voice", required=True, help="voice.json 경로")
        p.add_argument("--out", default="work", help="작업 폴더 루트 (jobs/, cache/ 가 생긴다)")
        p.add_argument("--title")
        p.add_argument("--lexicon")
        p.add_argument("--engine", help="voice.json 의 엔진 대신 쓸 엔진 (예: dummy)")
        p.add_argument("--qa", choices=["off", "check", "retry", "auto"])
        p.add_argument("--lufs", type=float, help="목표 음량. 유튜브 -14, 내레이션 -16")
        p.add_argument("--seed", type=int)
        p.add_argument("--formats", help="mp3,wav")
        p.add_argument("--target-chars", dest="target_chars", type=int)
        p.add_argument("--max-chars", dest="max_chars", type=int)
        p.add_argument("--srt-max-chars", dest="srt_max_chars", type=int)
        p.add_argument("--asr-model", dest="asr_model")
        p.add_argument("--device")

    p = sub.add_parser("regen", help="조각 하나만 다시 만들기")
    p.add_argument("--job", required=True)
    p.add_argument("--chunk", type=int, required=True)
    p.add_argument("--text", help="문장을 고쳐서 다시 만들 때")
    p.add_argument("--keep-seed", action="store_true", help="시드는 그대로 두고 문장만 바꾼다")
    p.add_argument("--cache")
    p.add_argument("--device")

    p = sub.add_parser("resume", help="끊긴 작업 이어서 하기")
    p.add_argument("--job", required=True)
    p.add_argument("--cache")
    p.add_argument("--device")

    a = ap.parse_args(argv)

    if a.cmd == "normalize":
        print(normalize(" ".join(a.text), load_lexicon(a.lexicon)))
        return 0

    if a.cmd == "plan":
        script = Path(a.script).read_text(encoding="utf-8")
        chunks, lead = plan_chunks(script, target_chars=a.target_chars, max_chars=a.max_chars,
                                   lexicon=load_lexicon(a.lexicon))
        if a.json:
            print(json.dumps({"lead_ms": lead, "chunks": [c.to_dict() for c in chunks]}, ensure_ascii=False, indent=1))
        else:
            for c in chunks:
                tag = " [제목]" if c.heading else ""
                print(f"{c.index:>4}{tag} ({len(c.text)}자, 쉼 {c.pause_after_ms}ms)\n     원문: {c.text}\n     읽기: {c.tts_text}")
            print(f"\n조각 {len(chunks)}개, 예상 길이 약 {estimate_seconds(chunks, lead) / 60:.1f}분")
        return 0

    if a.cmd == "synth":
        script = sys.stdin.read() if a.script == "-" else Path(a.script).read_text(encoding="utf-8")
        out = Path(a.out)
        d = create_job(out / "jobs", script, a.voice, settings=_settings(a), title=a.title,
                       lexicon_path=a.lexicon, engine_override=a.engine)
        print(f"작업 폴더: {d}")
        outputs = Runner(out / "cache", device=a.device).run(d, progress=_progress)
        print(json.dumps(outputs, ensure_ascii=False, indent=1))
        print(f"결과: {d / 'out'}")
        return 0

    if a.cmd in ("regen", "resume"):
        d = Path(a.job)
        cache = Path(a.cache) if a.cache else d.parent.parent / "cache"
        only = None
        if a.cmd == "regen":
            c = edit_chunk(d, a.chunk, a.text, reroll=not a.keep_seed)
            print(f"조각 {a.chunk} 다시 만들기: {c['text']}")
            only = {a.chunk}
        outputs = Runner(cache, device=a.device).run(d, progress=_progress, only=only)
        print(json.dumps(outputs, ensure_ascii=False, indent=1))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
