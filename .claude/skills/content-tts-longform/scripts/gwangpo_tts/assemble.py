"""조각 음성을 하나로 잇고, 소리 크기를 맞추고, 자막을 만든다.

- 조각 앞뒤 무음을 잘라 내고(5ms 페이드로 '틱' 소리 방지) 정해진 쉼을 넣어 잇는다.
- 디스크에 차례로 써 나가므로 몇 시간짜리도 메모리를 거의 쓰지 않는다.
- ffmpeg loudnorm 2-pass 로 목표 음량(LUFS)에 맞춘다. 유튜브 -14, 팟캐스트 -16 이 흔한 기준이다.
- 조각마다 실제 길이를 알기 때문에 자막 시간이 정확하다(SRT·VTT·유튜브 챕터·timeline.json).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from .qa import syllables
from .textnorm_ko import normalize


def trim_silence(audio: np.ndarray, sr: int, threshold_db: float = -45.0, pad_ms: int = 40) -> np.ndarray:
    if audio.size == 0:
        return audio
    frame = max(1, int(sr * 0.01))
    n = len(audio) // frame
    if n == 0:
        return audio
    rms = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-12)
    voiced = np.where(db > threshold_db)[0]
    if voiced.size == 0:
        return audio[:0]
    pad = int(sr * pad_ms / 1000)
    start = max(0, voiced[0] * frame - pad)
    end = min(len(audio), (voiced[-1] + 1) * frame + pad)
    return audio[start:end]


def level(audio: np.ndarray, sr: int, target_db: float = -20.0, max_gain_db: float = 6.0) -> np.ndarray:
    """조각마다 말소리 부분의 평균 크기를 맞춘다. 따로 만든 조각을 이으면 크기가 들쭉날쭉해지기 쉽다.
    무음은 계산에서 빼고, ±max_gain_db 까지만 움직여 잡음을 키우지 않는다."""
    frame = max(1, int(sr * 0.02))
    n = len(audio) // frame
    if n < 3:
        return audio
    rms = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    voiced = rms[db > db.max() - 30]
    if voiced.size == 0:
        return audio
    cur = 20 * np.log10(np.sqrt(np.mean(voiced ** 2)))
    gain = 10 ** (np.clip(target_db - cur, -max_gain_db, max_gain_db) / 20)
    out = audio * gain
    peak = float(np.max(np.abs(out)))
    return out * (0.95 / peak) if peak > 0.95 else out


def fade(audio: np.ndarray, sr: int, ms: float = 5.0) -> np.ndarray:
    n = min(len(audio) // 2, int(sr * ms / 1000))
    if n <= 0:
        return audio
    a = audio.copy()
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    a[:n] *= ramp
    a[-n:] *= ramp[::-1]
    return a


def _ts(sec: float, sep: str) -> str:
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _split_caption(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    words = text.split()
    n_parts = -(-len(text) // max_chars)
    target = len(text) / n_parts
    parts, cur = [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > target * 1.15:
            parts.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        parts.append(cur)
    return parts


def build_cues(timeline: list[dict], max_chars: int = 40) -> list[tuple[float, float, str]]:
    """조각 하나의 시간을 문장·자막 줄 길이에 비례해 나눈다."""
    cues = []
    for item in timeline:
        lines: list[str] = []
        for s in item["sentences"]:
            lines.extend(_split_caption(s, max_chars))
        # 화면 글자 수가 아니라 실제로 읽는 음절 수로 시간을 나눈다 ("2026년"은 4글자지만 6음절)
        weights = [max(1.0, syllables(normalize(ln))) for ln in lines]
        total = sum(weights)
        t = item["start"]
        span = item["end"] - item["start"]
        for ln, w in zip(lines, weights):
            d = span * w / total
            cues.append((t, t + d, ln))
            t += d
    return cues


def write_subtitles(cues, out_dir: Path) -> dict:
    srt = []
    vtt = ["WEBVTT", ""]
    for i, (a, b, text) in enumerate(cues, 1):
        srt += [str(i), f"{_ts(a, ',')} --> {_ts(b, ',')}", text, ""]
        vtt += [f"{_ts(a, '.')} --> {_ts(b, '.')}", text, ""]
    (out_dir / "final.srt").write_text("\n".join(srt), encoding="utf-8")
    (out_dir / "final.vtt").write_text("\n".join(vtt), encoding="utf-8")
    return {"srt": "final.srt", "vtt": "final.vtt"}


def write_chapters(timeline: list[dict], out_dir: Path) -> str | None:
    heads = [t for t in timeline if t.get("heading")]
    if not heads:
        return None
    lines = []
    if heads[0]["start"] > 1.0:
        lines.append("00:00 인트로")
    for h in heads:
        s = int(h["start"])
        stamp = f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"
        lines.append(f"{'00:00' if not lines and s < 1 else stamp} {h['text']}")
    (out_dir / "chapters.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "chapters.txt"


def _loudnorm(src: Path, dst: Path, lufs: float, tp: float, sr_out: int, extra: list[str]) -> bool:
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    base = f"loudnorm=I={lufs}:TP={tp}:LRA=11"
    p = subprocess.run([ff, "-hide_banner", "-nostats", "-i", str(src), "-af", base + ":print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.findall(r"\{[^{}]*\}", p.stderr)
    af = base
    if m:
        try:
            meas = json.loads(m[-1])
            if all(meas.get(k) not in (None, "-inf", "inf") for k in ("input_i", "input_tp", "input_lra", "input_thresh")):
                af = (f"{base}:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:measured_LRA={meas['input_lra']}"
                      f":measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:linear=true")
        except (ValueError, KeyError):
            pass
    r = subprocess.run([ff, "-hide_banner", "-y", "-i", str(src), "-af", af, "-ar", str(sr_out), *extra, str(dst)],
                       capture_output=True, text=True)
    return r.returncode == 0


def assemble(items: list[dict], lead_ms: int, out_dir: Path, settings: dict) -> dict:
    """items: [{index, path, text, sentences, pause_after_ms, heading}] (순서대로)"""
    out_dir.mkdir(parents=True, exist_ok=True)
    first = sf.info(str(items[0]["path"]))
    sr = first.samplerate
    raw = out_dir / "_raw.wav"
    timeline = []
    t = lead_ms / 1000
    with sf.SoundFile(str(raw), "w", samplerate=sr, channels=1, subtype="FLOAT") as w:
        w.write(np.zeros(int(sr * lead_ms / 1000), np.float32))
        for it in items:
            audio, csr = sf.read(str(it["path"]), dtype="float32", always_2d=False)
            if csr != sr:  # 한 작업 안에서는 엔진이 같아서 보통 일어나지 않는다
                idx = np.linspace(0, len(audio) - 1, int(len(audio) * sr / csr))
                audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
            if settings.get("chunk_leveling", True):
                audio = level(audio, sr)
            audio = fade(audio, sr)
            w.write(audio)
            start, end = t, t + len(audio) / sr
            timeline.append({"index": it["index"], "start": round(start, 3), "end": round(end, 3),
                             "text": it["text"], "sentences": it["sentences"], "heading": it.get("heading", False)})
            pause = it.get("pause_after_ms", 0)
            w.write(np.zeros(int(sr * pause / 1000), np.float32))
            t = end + pause / 1000

    outputs = {"duration": round(t, 3)}
    lufs, tp = float(settings.get("lufs", -16)), float(settings.get("true_peak", -1.5))
    sr_out = int(settings.get("sample_rate_out", 48000))
    formats = settings.get("formats", ["mp3", "wav"])
    normalized = False
    if "wav" in formats or "mp3" in formats:
        normalized = _loudnorm(raw, out_dir / "final.wav", lufs, tp, sr_out, ["-c:a", "pcm_s16le"])
        if not normalized:  # ffmpeg 가 없으면 음량 보정 없이 WAV 만 (블록 단위라 길어도 메모리를 적게 쓴다)
            block = sr * 30
            peak = 0.0
            for b in sf.blocks(str(raw), blocksize=block, dtype="float32"):
                peak = max(peak, float(np.max(np.abs(b))) if b.size else 0.0)
            gain = 0.98 / peak if peak > 0.98 else 1.0
            with sf.SoundFile(str(out_dir / "final.wav"), "w", samplerate=sr, channels=1, subtype="PCM_16") as w2:
                for b in sf.blocks(str(raw), blocksize=block, dtype="float32"):
                    w2.write(b * gain)
        outputs["wav"] = "final.wav"
    if "mp3" in formats and shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-y", "-i", str(out_dir / "final.wav"), "-c:a", "libmp3lame",
                            "-b:a", str(settings.get("mp3_bitrate", "192k")), str(out_dir / "final.mp3")],
                           capture_output=True, text=True)
        if r.returncode == 0:
            outputs["mp3"] = "final.mp3"
    if "wav" not in formats and "wav" in outputs:
        (out_dir / "final.wav").unlink(missing_ok=True)
        outputs.pop("wav")
    raw.unlink(missing_ok=True)

    outputs.update(write_subtitles(build_cues(timeline, int(settings.get("srt_max_chars", 40))), out_dir))
    ch = write_chapters(timeline, out_dir)
    if ch:
        outputs["chapters"] = ch
    (out_dir / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")
    outputs["timeline"] = "timeline.json"
    outputs["loudness_normalized"] = normalized
    return outputs
