"""광포 보이스 · 녹음 → 학습/복제용 데이터셋.

  python prepare_dataset.py --in recordings/ --out dataset/ [--script 녹음대본.txt] [--asr large-v3|small|none]
  python prepare_dataset.py --apply-review dataset/      # review.tsv 를 고친 뒤 내보내기만 다시

하는 일 (GPT-SoVITS WebUI 의 '자르기 → 받아쓰기 → 교정' 흐름을 명령 하나로)
 1. 어떤 형식이든(wav/mp3/m4a/webm/mp4…) ffmpeg 으로 모노 48kHz 로 바꾼다. 70Hz 아래 웅웅거림 제거.
 2. 무음 기준으로 2~12초 조각으로 자른다(silero-vad 가 있으면 쓰고, 없으면 에너지 기준).
    같은 이름의 .txt 가 옆에 있으면(웹 녹음 화면이 문장마다 저장한 것) 자르지 않고 그 문장을 대본으로 쓴다.
 3. 조각마다 크기를 맞추고(-20 dBFS), 클리핑·잡음(SNR)을 잰다.
 4. faster-whisper 로 받아쓴다. --script 를 주면 받아쓴 문장을 녹음 대본의 가장 비슷한 문장으로 바로잡는다.
 5. 참조 음성 후보(5~10초, 또렷하고 문장이 끝나는 것)를 골라 ref.wav / ref.txt 로 둔다.
 6. review.tsv(사람이 고치는 표)와 엔진별 학습 파일을 만든다.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".webm", ".mp4", ".mov", ".mkv", ".wma"}
SR = 48000
REVIEW_COLS = ["keep", "file", "seconds", "text", "asr_conf", "snr_db", "flags", "source"]


# ---------------------------------------------------------------- 오디오

def decode(path: Path, sr: int, denoise: str) -> np.ndarray:
    ff = shutil.which("ffmpeg")
    if not ff:
        if path.suffix.lower() in {".wav", ".flac", ".ogg"}:
            a, s = sf.read(str(path), dtype="float32", always_2d=True)
            a = a.mean(axis=1)
            if s != sr:
                idx = np.linspace(0, len(a) - 1, int(len(a) * sr / s))
                a = np.interp(idx, np.arange(len(a)), a).astype(np.float32)
            return a
        sys.exit("ffmpeg 이 필요합니다 (wav/flac/ogg 가 아닌 파일).")
    af = ["highpass=f=70"]
    if denoise == "afftdn":
        af.append("afftdn=nf=-25")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "a.wav"
        r = subprocess.run([ff, "-hide_banner", "-y", "-i", str(path), "-ac", "1", "-ar", str(sr), "-af", ",".join(af),
                            "-c:a", "pcm_f32le", str(out)], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg 변환 실패: {path.name}: {r.stderr[-300:]}")
        a, _ = sf.read(str(out), dtype="float32")
    return a


def frame_db(a: np.ndarray, sr: int, ms: int = 20) -> tuple[np.ndarray, int]:
    f = max(1, int(sr * ms / 1000))
    n = len(a) // f
    if n == 0:
        return np.array([-120.0]), f
    rms = np.sqrt(np.mean(a[: n * f].reshape(n, f) ** 2, axis=1) + 1e-12)
    return 20 * np.log10(rms), f


def speech_mask(a: np.ndarray, sr: int, use_silero: bool) -> tuple[np.ndarray, int]:
    """프레임(20ms)별 말소리 여부."""
    db, f = frame_db(a, sr)
    if use_silero:
        try:
            import torch
            from silero_vad import get_speech_timestamps, load_silero_vad
            model = load_silero_vad()
            a16 = np.interp(np.linspace(0, len(a) - 1, int(len(a) * 16000 / sr)), np.arange(len(a)), a).astype(np.float32)
            ts = get_speech_timestamps(torch.from_numpy(a16), model, sampling_rate=16000, min_silence_duration_ms=250)
            mask = np.zeros(len(db), bool)
            for t in ts:
                s0, s1 = int(t["start"] / 16000 * sr / f), int(t["end"] / 16000 * sr / f)
                mask[s0:s1 + 1] = True
            return mask, f
        except ImportError:
            pass
    floor = np.percentile(db, 10)
    thr = max(floor + 12, db.max() - 40, -50)
    return db > thr, f


def segment(a: np.ndarray, sr: int, mask: np.ndarray, f: int, min_s: float, max_s: float,
            min_sil: float = 0.3) -> list[tuple[int, int]]:
    """무음 한가운데에서 자른다. 조각 길이는 min_s~max_s 를 목표로 한다."""
    n = len(mask)
    if not mask.any():
        return []
    sil_runs, i = [], 0
    while i < n:
        if not mask[i]:
            j = i
            while j < n and not mask[j]:
                j += 1
            if (j - i) * f / sr >= min_sil or i == 0 or j == n:
                sil_runs.append((i, j))
            i = j
        else:
            i += 1
    cuts = sorted({(s + e) // 2 * f for s, e in sil_runs if 0 < s and e < n})
    first = int(np.argmax(mask)) * f
    last = (n - int(np.argmax(mask[::-1]))) * f
    target = (min_s + max_s) / 2 * sr
    segs, start = [], first
    while last - start > 0.3 * sr:
        if last - start <= max_s * sr:
            segs.append((start, last))
            break
        cands = [c for c in cuts if start < c < last]
        ok = [c for c in cands if min_s * sr <= c - start <= max_s * sr]
        if ok:  # 목표 길이에 가장 가까운 무음에서 자른다
            end = min(ok, key=lambda c: abs((c - start) - target))
        else:   # 쉼 없이 길게 말한 경우: 짧게라도 무음에서 자르고, 그것도 없으면 최대 길이에서 자른다
            short = [c for c in cands if 1.0 * sr <= c - start < min_s * sr]
            end = short[-1] if short else start + int(max_s * sr)
        segs.append((start, end))
        start = end
    return [s for s in segs if s[1] - s[0] > 0.3 * sr]


def trim(a: np.ndarray, sr: int, pad: float = 0.1) -> np.ndarray:
    db, f = frame_db(a, sr, 10)
    v = np.where(db > max(db.max() - 40, -55))[0]
    if v.size == 0:
        return a[:0]
    p = int(pad * sr)
    return a[max(0, v[0] * f - p): min(len(a), (v[-1] + 1) * f + p)]


def level(a: np.ndarray, target_db: float = -20.0, peak: float = 0.89) -> np.ndarray:
    db, f = frame_db(a, SR)
    voiced = db[db > db.max() - 30]
    if voiced.size == 0:
        return a
    cur = 10 * np.log10(np.mean(10 ** (voiced / 10)))
    out = a * 10 ** ((target_db - cur) / 20)
    pk = float(np.max(np.abs(out))) if out.size else 0
    return out * (peak / pk) if pk > peak else out


def snr_db(a: np.ndarray, sr: int) -> float:
    db, _ = frame_db(a, sr)
    return float(np.percentile(db, 90) - np.percentile(db, 10))


# ---------------------------------------------------------------- 글자

def lev(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _clean(s: str) -> str:
    return re.sub(r"[^가-힣a-z0-9]", "", s.lower())


def load_script_sentences(path: str | None) -> list[str]:
    if not path:
        return []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    numbered = [ln for ln in lines if re.match(r"^\s*\d+[.)]\s", ln)]
    out = []
    # 번호 붙은 줄이 있으면(녹음 대본 형식) 그 줄만, 없으면 주석·빈 줄을 뺀 모든 줄
    for line in numbered or lines:
        line = re.sub(r"^\s*(\d+[.)]|[-*])\s*", "", line).strip()
        line = re.sub(r"^\([^)]*\)\s*", "", line)  # (차분하게) 같은 지시는 읽지 않는다
        if line and not line.startswith(("#", "//", ">")):
            out.append(line)
    return out


def snap(text: str, sentences: list[str], max_err: float = 0.35) -> tuple[str, bool]:
    """받아쓴 문장을 녹음 대본에서 가장 비슷한 문장으로 바꾼다(맞춤법·숫자 표기까지 대본과 같아진다)."""
    t = _clean(text)
    if not t or not sentences:
        return text, False
    best, err = None, 1.0
    for s in sentences:
        c = _clean(s)
        if abs(len(c) - len(t)) > max(len(c), len(t)) * max_err:
            continue
        e = lev(t, c) / max(1, len(c))
        if e < err:
            best, err = s, e
    return (best, True) if best is not None and err <= max_err else (text, False)


class ASR:
    def __init__(self, size: str, lang: str):
        import os
        from faster_whisper import WhisperModel
        try:
            import torch
            cuda = torch.cuda.is_available()
        except ImportError:
            cuda = False
        if size == "auto":  # CPU 에서 large-v3 는 너무 느리다. medium int8 + --script 교정이면 충분하다
            size = "large-v3" if cuda else "medium"
        kw = {} if cuda else {"cpu_threads": os.cpu_count() or 4}
        self.m = WhisperModel(size, device="cuda" if cuda else "cpu", compute_type="float16" if cuda else "int8", **kw)
        self.lang = lang

    def __call__(self, path: Path) -> tuple[str, float]:
        segs, _ = self.m.transcribe(str(path), language=self.lang, beam_size=5, temperature=0.0,
                                    condition_on_previous_text=False, vad_filter=False)
        segs = list(segs)
        text = " ".join(s.text.strip() for s in segs).strip()
        conf = float(np.mean([np.exp(s.avg_logprob) for s in segs])) if segs else 0.0
        return text, round(conf, 3)


# ---------------------------------------------------------------- 내보내기

def read_review(out: Path) -> list[dict]:
    with open(out / "review.tsv", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write_review(out: Path, rows: list[dict]) -> None:
    with open(out / "review.tsv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=REVIEW_COLS, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def pick_refs(rows: list[dict]) -> list[dict]:
    def score(r):
        s = float(r["seconds"])
        dur = 1.0 if 5 <= s <= 10 else (0.6 if 3 <= s <= 12 else 0.1)
        end = 1.0 if re.search(r"[.!?다요죠까]$", r["text"].strip()) else 0.6
        flags = 0.3 if r["flags"] else 1.0
        conf = float(r["asr_conf"] or 0.7)
        snr = min(1.0, float(r["snr_db"] or 30) / 40)
        return dur * end * flags * (0.5 + conf / 2) * (0.5 + snr / 2)
    good = [r for r in rows if r["keep"] == "1" and r["text"].strip()]
    return sorted(good, key=score, reverse=True)[:3]


def export(out: Path, speaker: str, lang: str) -> dict:
    rows = read_review(out)
    keep = [r for r in rows if r["keep"] == "1" and r["text"].strip()]
    wavs = out / "wavs"
    ex = out / "exports"
    ex.mkdir(exist_ok=True)
    refdir = out / "ref"
    refdir.mkdir(exist_ok=True)
    refs = pick_refs(rows)
    for i, r in enumerate(refs, 1):
        shutil.copy(wavs / r["file"], refdir / f"candidate{i}.wav")
        (refdir / f"candidate{i}.txt").write_text(r["text"].strip() + "\n", encoding="utf-8")
    if refs:
        shutil.copy(wavs / refs[0]["file"], out / "ref.wav")
        (out / "ref.txt").write_text(refs[0]["text"].strip() + "\n", encoding="utf-8")
    ref_abs = str((out / "ref.wav").resolve())
    lang_code = {"ko": "ko", "korean": "ko"}.get(lang.lower(), lang)
    with open(ex / "gptsovits.list", "w", encoding="utf-8") as fh:  # 경로|화자|언어|문장
        for r in keep:
            fh.write(f"{(wavs / r['file']).resolve()}|{speaker}|{lang_code}|{r['text'].strip()}\n")
    with open(ex / "qwen3_train_raw.jsonl", "w", encoding="utf-8") as fh:  # Qwen3-TTS finetuning/README 형식
        for r in keep:
            fh.write(json.dumps({"audio": str((wavs / r["file"]).resolve()), "text": r["text"].strip(),
                                 "ref_audio": ref_abs}, ensure_ascii=False) + "\n")
    with open(ex / "voxcpm_train.jsonl", "w", encoding="utf-8") as fh:  # VoxCPM training/data.py: text, audio, duration
        for r in keep:
            fh.write(json.dumps({"audio": str((wavs / r["file"]).resolve()), "text": r["text"].strip(),
                                 "duration": float(r["seconds"])}, ensure_ascii=False) + "\n")
    with open(ex / "ljspeech_metadata.csv", "w", encoding="utf-8") as fh:  # 범용: 파일명|문장|문장
        for r in keep:
            fh.write(f"{Path(r['file']).stem}|{r['text'].strip()}|{r['text'].strip()}\n")
    total = sum(float(r["seconds"]) for r in keep)
    flagged = [r for r in rows if r["flags"]]
    summary = {"clips_total": len(rows), "clips_kept": len(keep), "minutes_kept": round(total / 60, 2),
               "flagged": len(flagged), "ref": refs[0]["file"] if refs else None,
               "ref_text": refs[0]["text"].strip() if refs else None}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    write_report(out, summary, flagged)
    return summary


def write_report(out: Path, s: dict, flagged: list[dict]) -> None:
    m = s["minutes_kept"]
    if m < 1:
        advice = "1분 미만: 참조 음성 복제(제로샷)만 가능. 녹음을 더 하면 좋다."
    elif m < 10:
        advice = "1~10분: 제로샷 복제로 시작. GPT-SoVITS 는 1분부터 파인튜닝 가능."
    elif m < 30:
        advice = "10~30분: 파인튜닝 권장(Qwen3-TTS 단일 화자 SFT, VoxCPM2 LoRA 5~10분 이상)."
    else:
        advice = "30분 이상: 파인튜닝으로 가장 비슷한 목소리를 기대할 수 있다. 여러 체크포인트를 비교해 고른다."
    lines = [f"# 데이터셋 보고서", "",
             f"- 남긴 조각: {s['clips_kept']} / {s['clips_total']}개, 총 {m}분",
             f"- 확인 필요(플래그): {s['flagged']}개 → review.tsv 에서 text 를 고치거나 keep 을 0 으로",
             (f"- 참조 음성: ref.wav ({s['ref']}) — \"{s['ref_text']}\"" if s["ref"] else
              "- 참조 음성: 아직 없음 (review.tsv 에 문장을 채우고 keep=1 로 한 뒤 --apply-review)"),
             f"- 다음 단계: {advice}", ""]
    if flagged:
        lines += ["## 확인이 필요한 조각 (최대 30개)", "", "| 파일 | 초 | 문제 | 받아쓴 문장 |", "|---|---|---|---|"]
        for r in flagged[:30]:
            lines.append(f"| {r['file']} | {r['seconds']} | {r['flags']} | {r['text'][:40]} |")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- 본체

def build(args) -> dict:
    src, out = Path(args.inp), Path(args.out)
    files = sorted(p for p in (src.rglob("*") if src.is_dir() else [src]) if p.suffix.lower() in AUDIO_EXT)
    if not files:
        sys.exit(f"오디오 파일이 없습니다: {src}")
    (out / "wavs").mkdir(parents=True, exist_ok=True)
    sentences = load_script_sentences(args.script)
    asr = None
    if args.asr != "none":
        try:
            asr = ASR(args.asr, args.lang)
        except ImportError:
            print("! faster-whisper 가 없어 받아쓰기를 건너뜁니다. review.tsv 의 text 를 직접 채우세요.")
    rows = []
    for fi, path in enumerate(files, 1):
        print(f"[{fi}/{len(files)}] {path.name}", flush=True)
        a = decode(path, SR, args.denoise)
        clip_ratio = float(np.mean(np.abs(a) >= 0.999))
        side = path.with_suffix(".txt")
        if side.exists() and len(a) / SR <= args.max * 1.5:
            pieces = [(trim(a, SR), side.read_text(encoding="utf-8").strip(), "sidecar")]
        else:
            mask, f = speech_mask(a, SR, not args.no_silero)
            pieces = [(trim(a[s:e], SR), None, "vad") for s, e in segment(a, SR, mask, f, args.min, args.max)]
        for pi, (clip, text, how) in enumerate(pieces, 1):
            secs = len(clip) / SR
            if secs < 0.8:
                continue
            name = f"{re.sub(r'[^0-9A-Za-z가-힣_-]+', '_', path.stem)}_{pi:04d}.wav"
            snr = snr_db(clip, SR)
            sf.write(str(out / "wavs" / name), level(clip), SR, subtype="PCM_16")
            flags, conf = [], ""
            if text is None and asr is not None:
                text, c = asr(out / "wavs" / name)
                conf = c
                if c < args.min_conf:
                    flags.append("받아쓰기 낮은 확신")
            if text and sentences and how != "sidecar":
                text, snapped = snap(text, sentences)
                if snapped:
                    how += "+script"
            text = text or ""
            if not text:
                flags.append("문장 없음")
            if secs < args.min or secs > args.max * 1.25:
                flags.append("길이")
            if clip_ratio > 0.001:
                flags.append("클리핑")
            if snr < 25:
                flags.append("잡음")
            rows.append({"keep": "0" if "문장 없음" in flags else "1", "file": name, "seconds": f"{secs:.2f}",
                         "text": text, "asr_conf": conf, "snr_db": f"{snr:.1f}", "flags": ",".join(flags),
                         "source": f"{path.name}:{how}"})
    write_review(out, rows)
    return export(out, args.speaker, args.lang)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="광포 보이스 녹음 → 데이터셋")
    ap.add_argument("--in", dest="inp", help="녹음 파일 또는 폴더")
    ap.add_argument("--out", default="dataset")
    ap.add_argument("--speaker", default="gwangpo")
    ap.add_argument("--lang", default="ko")
    ap.add_argument("--script", help="녹음할 때 읽은 대본(받아쓰기를 이 문장들로 바로잡는다)")
    ap.add_argument("--asr", default="auto",
                    help="faster-whisper 모델 이름, none, 또는 auto(GPU면 large-v3, CPU면 medium)")
    ap.add_argument("--min-conf", dest="min_conf", type=float, default=0.55)
    ap.add_argument("--min", type=float, default=2.0, help="조각 최소 초")
    ap.add_argument("--max", type=float, default=12.0, help="조각 최대 초")
    ap.add_argument("--denoise", choices=["none", "afftdn"], default="none",
                    help="가벼운 잡음 제거. 음악·소음이 깔렸으면 먼저 UVR/demucs 로 목소리만 분리한다")
    ap.add_argument("--no-silero", action="store_true")
    ap.add_argument("--apply-review", dest="apply_review", help="review.tsv 를 고친 뒤 이 폴더의 내보내기만 다시 만든다")
    a = ap.parse_args(argv)
    if a.apply_review:
        s = export(Path(a.apply_review), a.speaker, a.lang)
    elif a.inp:
        s = build(a)
    else:
        ap.error("--in 또는 --apply-review 가 필요합니다")
    print(json.dumps(s, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
