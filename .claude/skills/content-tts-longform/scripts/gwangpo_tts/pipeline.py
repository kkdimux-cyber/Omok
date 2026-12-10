"""작업(job) 단위 생성 파이프라인: 계획 → 조각 생성(+검사·재시도) → 잇기 → 결과물.

작업 폴더
  jobs/<id>/script.txt    원본 대본
  jobs/<id>/job.json      설정·상태·진행률·결과물 목록
  jobs/<id>/plan.json     조각 목록(원문, 모델 입력, 쉼, 시드 보정)
  jobs/<id>/lexicon.tsv   이 작업에 쓴 발음 사전 사본
  jobs/<id>/out/          final.mp3 / final.wav / final.srt / final.vtt / chapters.txt / timeline.json / report.json
  cache/<키 앞 2자>/<키>.wav  조각 음성 캐시 (작업끼리 공유)

캐시 키 = 엔진 + 목소리 지문 + 모델 입력 문장 + 시드 + 엔진 설정.
그래서 대본 한 줄만 고쳐서 다시 돌리면 바뀐 문장만 새로 만든다. 중간에 끊겨도 다시 돌리면 이어서 한다.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

from .assemble import assemble, trim_silence
from .chunker import DEFAULT_PAUSES, Chunk, estimate_seconds, plan_chunks
from .engines import Engine, load_voice, make_engine, voice_fingerprint
from .qa import Verifier, cer, duration_ratio
from .textnorm_ko import load_lexicon, normalize

DEFAULTS = {
    "seed": 1234,
    "qa": "auto",              # off | check | retry | auto(받아쓰기 가능하면 받아쓰기+길이, 아니면 길이만 보고 재시도)
    "cer_threshold": 0.2,      # 받아쓰기 글자 오류율이 이보다 크면 다시 만든다
    "duration_range": [0.45, 2.3],
    "max_retries": 2,
    "pauses": DEFAULT_PAUSES,
    "lufs": -16.0,             # 유튜브는 -14, 팟캐스트·내레이션은 -16
    "true_peak": -1.5,
    "formats": ["mp3", "wav"],
    "srt_max_chars": 40,
    "sample_rate_out": 48000,
    "mp3_bitrate": "192k",
    "spell_acronyms": False,
    "chunk_leveling": True,    # 조각마다 말소리 크기를 맞춘 뒤 잇는다
    "asr_model": None,
}

Progress = Callable[[dict], None]


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def create_job(jobs_root: str | Path, script: str, voice_path: str | Path, *, settings: dict | None = None,
               title: str | None = None, lexicon_path: str | Path | None = None, engine_override: str | None = None,
               job_id: str | None = None) -> Path:
    """대본을 조각으로 나눠 작업 폴더를 만든다. GPU 없이 빠르게 끝난다."""
    voice = load_voice(voice_path)
    s = {**DEFAULTS, **(settings or {})}
    s["pauses"] = {**DEFAULT_PAUSES, **(s.get("pauses") or {})}
    lex = load_lexicon(lexicon_path)
    from .engines import CHUNK_DEFAULTS
    engine_name = engine_override or voice.get("engine", "dummy")
    t_def, m_def = CHUNK_DEFAULTS.get(engine_name, (120, 200))
    target = int(s.get("target_chars") or voice.get("target_chars") or t_def)
    mx = int(s.get("max_chars") or voice.get("max_chars") or m_def)
    chunks, lead = plan_chunks(script, target_chars=target, max_chars=mx, pauses=s["pauses"],
                               lexicon=lex, spell_acronyms=bool(s.get("spell_acronyms")))
    if not chunks:
        raise ValueError("읽을 문장이 없습니다.")
    jid = job_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    d = Path(jobs_root) / jid
    d.mkdir(parents=True, exist_ok=False)
    (d / "script.txt").write_text(script, encoding="utf-8")
    if lex:
        (d / "lexicon.tsv").write_text("\n".join(f"{k}\t{v}" for k, v in lex.items()) + "\n", encoding="utf-8")
    _write_json(d / "plan.json", {"lead_ms": lead, "chunks": [c.to_dict() for c in chunks]})
    _write_json(d / "job.json", {
        "id": jid, "title": title or _auto_title(script),
        "created": datetime.now().isoformat(timespec="seconds"),
        "voice_path": str(Path(voice_path).resolve()), "voice_id": voice["id"], "engine": engine_name,
        "settings": s, "status": "queued", "progress": {"done": 0, "total": len(chunks)},
        "estimated_seconds": round(estimate_seconds(chunks, lead), 1), "chars": len(script),
        "outputs": {}, "error": None,
    })
    return d


def _auto_title(script: str) -> str:
    for line in script.splitlines():
        t = re.sub(r"^#+\s*", "", line.strip())
        if t and not t.startswith("//") and not re.fullmatch(r"[-*=]{3,}", t):
            return t[:40]
    return "제목 없음"


def load_job(job_dir: str | Path) -> tuple[dict, dict]:
    d = Path(job_dir)
    return _read_json(d / "job.json"), _read_json(d / "plan.json")


def _update_job(job_dir: Path, **fields) -> dict:
    job = _read_json(job_dir / "job.json")
    job.update(fields)
    _write_json(job_dir / "job.json", job)
    return job


def chunk_key(engine: Engine, vfp: str, tts_text: str, seed: int) -> str:
    blob = json.dumps({"e": engine.name, "v": vfp, "t": tts_text, "s": seed, "p": engine.params},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def _cache_paths(cache_dir: Path, key: str) -> tuple[Path, Path]:
    sub = cache_dir / key[:2]
    sub.mkdir(parents=True, exist_ok=True)
    return sub / f"{key}.wav", sub / f"{key}.json"


def synth_checked(engine: Engine, tts_text: str, seed: int, settings: dict, verifier: Verifier | None) -> tuple[np.ndarray, int, dict]:
    """한 조각을 만들고 검사한다. 문제가 있으면 시드를 바꿔 다시 만들고 가장 나은 것을 고른다."""
    mode = settings.get("qa", "auto")
    retries = int(settings.get("max_retries", 2)) if mode in ("retry", "auto") else 0
    lo, hi = settings.get("duration_range", [0.45, 2.3])
    thr = float(settings.get("cer_threshold", 0.2))
    tries = []
    for k in range(retries + 1):
        s = seed + k * 7919
        audio, sr = engine.synth(tts_text, s)
        audio = trim_silence(audio, sr)
        secs = len(audio) / sr if sr else 0
        ratio = duration_ratio(secs, tts_text)
        problems = []
        if secs < 0.15:
            problems.append("무음")
        if ratio is not None and not lo <= ratio <= hi:
            problems.append("너무 김" if ratio > hi else "너무 짧음")
        heard, err = None, None
        if verifier is not None and mode != "off" and secs >= 0.15:
            heard = verifier.transcribe(audio, sr)
            err = cer(tts_text, heard)
            if err > thr:
                problems.append(f"받아쓰기 불일치 {err:.0%}")
        tries.append({"seed": s, "audio": audio, "sr": sr, "seconds": round(secs, 3), "ratio": ratio,
                      "cer": err, "heard": heard, "problems": problems})
        if mode == "off" or not problems:
            break
    best = min(tries, key=lambda x: (len(x["problems"]), x["cer"] or 0.0,
                                     abs(math.log(x["ratio"])) if x["ratio"] else 0.0))
    meta = {k: best[k] for k in ("seed", "seconds", "ratio", "cer", "heard", "problems")}
    meta.update(ok=not best["problems"], tries=len(tries), text=tts_text)
    return best["audio"], best["sr"], meta


class Runner:
    """엔진과 받아쓰기 모델을 한 번 불러 두고 여러 작업에 다시 쓴다(서버가 이걸 쓴다)."""

    def __init__(self, cache_dir: str | Path, device: str | None = None):
        self.cache_dir = Path(cache_dir)
        self.device = device
        self._engine: Engine | None = None
        self._engine_sig: tuple | None = None
        self._vfp = ""
        self._verifier: Verifier | None | bool = False  # False = 아직 안 불러옴

    def engine_for(self, voice_path: str, override: str | None) -> Engine:
        voice = load_voice(voice_path)
        sig = (voice["_path"], override, voice_fingerprint(voice))
        if self._engine is None or self._engine_sig != sig:
            if self._engine is not None:
                self._engine.close()
                self._engine = None
            self._engine = make_engine(voice, override, self.device)
            self._engine_sig = sig
            self._vfp = sig[2]
        return self._engine

    def verifier(self, settings: dict) -> Verifier | None:
        if settings.get("qa") in ("off",):
            return None
        if self._verifier is False:
            self._verifier = Verifier.create(model_size=settings.get("asr_model"))
        return self._verifier or None

    def run(self, job_dir: str | Path, progress: Progress | None = None,
            should_cancel: Callable[[], bool] | None = None, only: set[int] | None = None) -> dict:
        d = Path(job_dir)
        job, plan = load_job(d)
        settings = job["settings"]
        emit = progress or (lambda e: None)
        try:
            _update_job(d, status="loading", error=None)
            emit({"type": "status", "status": "loading"})
            engine = self.engine_for(job["voice_path"], job["engine"] if job["engine"] != load_voice(job["voice_path"])["engine"] else None)
            verifier = self.verifier(settings)
            if settings.get("qa") == "retry" and verifier is None:
                emit({"type": "warning", "message": "faster-whisper 가 없어 받아쓰기 검사 없이 길이만 검사합니다."})
            chunks = plan["chunks"]
            total = len(chunks)
            _update_job(d, status="running", started=datetime.now().isoformat(timespec="seconds"))
            emit({"type": "status", "status": "running", "total": total})
            items, report, done = [], [], 0
            t0 = time.time()
            for c in chunks:
                if should_cancel and should_cancel():
                    _update_job(d, status="cancelled")
                    emit({"type": "status", "status": "cancelled"})
                    return {}
                # 조각 번호는 시드에 넣지 않는다: 대본 앞부분을 고쳐 번호가 밀려도 같은 문장은 캐시를 그대로 쓴다
                seed = int(settings["seed"]) + int(c.get("seed_offset", 0)) * 104729
                key = chunk_key(engine, self._vfp, c["tts_text"], seed)
                wav, meta_p = _cache_paths(self.cache_dir, key)
                cached = wav.exists() and meta_p.exists() and (only is None or c["index"] not in only)
                if cached:
                    meta = _read_json(meta_p)
                else:
                    emit({"type": "chunk_start", "index": c["index"], "total": total})
                    audio, sr, meta = synth_checked(engine, c["tts_text"], seed, settings, verifier)
                    tmp = wav.with_name(wav.stem + ".part.wav")
                    sf.write(str(tmp), audio, sr, subtype="FLOAT")
                    os.replace(tmp, wav)
                    _write_json(meta_p, meta)
                done += 1
                items.append({**c, "path": str(wav)})
                report.append({"index": c["index"], "key": key, "cached": cached, **meta})
                elapsed = time.time() - t0
                _update_job(d, progress={"done": done, "total": total, "elapsed": round(elapsed, 1)})
                emit({"type": "chunk_done", "index": c["index"], "done": done, "total": total, "cached": cached,
                      "ok": meta.get("ok", True), "seconds": meta.get("seconds"), "problems": meta.get("problems", []),
                      "key": key})
            _update_job(d, status="assembling")
            emit({"type": "status", "status": "assembling"})
            outputs = assemble(items, plan.get("lead_ms", 0), d / "out", settings)
            flagged = [r["index"] for r in report if not r.get("ok", True)]
            _write_json(d / "out" / "report.json", {"chunks": report, "flagged": flagged})
            outputs["report"] = "report.json"
            outputs["flagged"] = flagged
            _update_job(d, status="done", outputs=outputs, finished=datetime.now().isoformat(timespec="seconds"))
            emit({"type": "done", "outputs": outputs})
            return outputs
        except Exception as e:  # 실패해도 만든 조각은 캐시에 남아 다시 돌리면 이어서 한다
            _update_job(d, status="error", error=f"{type(e).__name__}: {e}")
            emit({"type": "error", "message": f"{type(e).__name__}: {e}"})
            raise


def edit_chunk(job_dir: str | Path, index: int, text: str | None = None, reroll: bool = True) -> dict:
    """조각 하나를 고친다. text 를 주면 문장을 바꾸고, reroll 이면 시드를 바꿔 다른 버전을 만든다.
    고친 뒤 Runner.run(job_dir, only={index}) 를 부르면 그 조각만 새로 만들고 다시 잇는다."""
    d = Path(job_dir)
    job, plan = load_job(d)
    c = plan["chunks"][index]
    if text is not None and text.strip() and text.strip() != c["text"]:
        lex = load_lexicon(d / "lexicon.tsv")
        c["text"] = text.strip()
        c["sentences"] = [text.strip()]
        c["tts_text"] = normalize(text.strip(), lex, bool(job["settings"].get("spell_acronyms")))
    if reroll:
        c["seed_offset"] = int(c.get("seed_offset", 0)) + 1
    _write_json(d / "plan.json", plan)
    _update_job(d, status="queued")
    return c


def synth_script(script: str, voice_path: str | Path, out_root: str | Path, *, settings: dict | None = None,
                 title: str | None = None, lexicon_path: str | Path | None = None, engine_override: str | None = None,
                 cache_dir: str | Path | None = None, progress: Progress | None = None) -> tuple[Path, dict]:
    """한 번에: 작업 만들기 → 생성 → 결과물. CLI 와 다른 스킬이 쓰는 진입점."""
    out_root = Path(out_root)
    d = create_job(out_root / "jobs", script, voice_path, settings=settings, title=title,
                   lexicon_path=lexicon_path, engine_override=engine_override)
    runner = Runner(cache_dir or out_root / "cache")
    return d, runner.run(d, progress=progress)
