"""가짜 녹음(삐- 소리 + 쉼 + 잡음)으로 자르기·사이드카·검토·내보내기를 확인한다. GPU·받아쓰기 모델 불필요."""
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "content-tts-longform" / "scripts"))
import prepare_dataset as P  # noqa: E402
from gwangpo_tts.engines import DummyEngine  # noqa: E402

SENTS = ["안녕하세요 광포입니다.", "오늘은 녹음 테스트를 합니다.", "숫자 세 개를 읽어 볼게요.",
         "목소리를 또렷하게 내는 게 중요해요.", "끝까지 들어 주셔서 감사합니다.", "다음에 또 만나요."]


def fake_recording(path: Path, pause=0.8):
    eng = DummyEngine({"engine": "dummy"})
    parts = []
    rng = np.random.default_rng(0)
    for s in SENTS * 2:
        a, sr = eng.synth(s, 1)
        parts += [a, np.zeros(int(pause * sr), np.float32)]
    audio = np.concatenate(parts)
    audio += rng.normal(0, 0.002, len(audio)).astype(np.float32)
    sf.write(str(path), audio, 24000)
    return len(audio) / 24000


@pytest.fixture()
def rec(tmp_path):
    src = tmp_path / "rec"
    src.mkdir()
    total = fake_recording(src / "session1.wav")
    if shutil.which("ffmpeg"):  # mp3 로도 한 번
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src / "session1.wav"), str(src / "session2.mp3")], check=True)
    # 웹 녹음 화면처럼 문장 하나 + 같은 이름 .txt
    eng = DummyEngine({"engine": "dummy"})
    a, sr = eng.synth("사이드카 문장입니다.", 3)
    sf.write(str(src / "web_0001.wav"), np.concatenate([np.zeros(sr // 2, np.float32), a, np.zeros(sr // 2, np.float32)]), sr)
    (src / "web_0001.txt").write_text("사이드카 문장입니다.", encoding="utf-8")
    return src, total


def test_build_and_review(rec, tmp_path):
    src, total = rec
    out = tmp_path / "ds"
    P.main(["--in", str(src), "--out", str(out), "--asr", "none", "--no-silero", "--min", "2", "--max", "8"])
    rows = P.read_review(out)
    session = [r for r in rows if r["source"].startswith("session1")]
    assert len(session) >= 3
    assert all(1.0 <= float(r["seconds"]) <= 10.5 for r in session)
    assert abs(sum(float(r["seconds"]) for r in session) - total) < total * 0.5
    side = [r for r in rows if "sidecar" in r["source"]]
    assert side and side[0]["text"] == "사이드카 문장입니다." and side[0]["keep"] == "1"
    assert all(r["keep"] == "0" for r in session)        # 받아쓰기 없으니 문장 없음 → 제외
    # 사람이 review.tsv 를 채운 것처럼
    for i, r in enumerate(rows):
        if not r["text"]:
            r["text"], r["keep"] = f"검토에서 채운 문장 {i}.", "1"
    P.write_review(out, rows)
    P.main(["--apply-review", str(out)])
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["clips_kept"] == len(rows)
    assert (out / "ref.wav").exists() and (out / "ref.txt").read_text(encoding="utf-8").strip()
    lst = (out / "exports" / "gptsovits.list").read_text(encoding="utf-8").splitlines()
    assert len(lst) == len(rows) and lst[0].split("|")[1:3] == ["gwangpo", "ko"]
    q = [json.loads(x) for x in (out / "exports" / "qwen3_train_raw.jsonl").read_text(encoding="utf-8").splitlines()]
    assert set(q[0]) == {"audio", "text", "ref_audio"} and Path(q[0]["audio"]).exists()
    info = sf.info(str(out / "wavs" / rows[0]["file"]))
    assert info.samplerate == 48000 and info.channels == 1
    assert "데이터셋 보고서" in (out / "report.md").read_text(encoding="utf-8")


def test_snap_to_script():
    sents = ["오늘은 2026년 12월 10일입니다.", "구독과 좋아요 부탁드려요."]
    text, ok = P.snap("구독과 조아요 부탁드려요", sents)
    assert ok and text == "구독과 좋아요 부탁드려요."
    text, ok = P.snap("전혀 다른 말", sents)
    assert not ok
