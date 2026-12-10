import json
import shutil
from pathlib import Path

import soundfile as sf

from gwangpo_tts.pipeline import Runner, create_job, edit_chunk

HERE = Path(__file__).resolve().parent.parent
VOICE = HERE / "examples" / "voice.dummy.json"
SCRIPT = "# 시작\n\n첫째 문장입니다. 둘째 문장입니다.\n\n셋째 문단은 조금 더 길게 써 봅니다. 숫자 3개도 넣고요.\n\n마지막 문장."


def _run(tmp, script=SCRIPT, **kw):
    d = create_job(tmp / "jobs", script, VOICE, settings={"qa": "retry", **kw})
    events = []
    out = Runner(tmp / "cache").run(d, progress=events.append)
    return d, out, events


def test_end_to_end(tmp_path):
    d, out, events = _run(tmp_path)
    o = d / "out"
    assert (o / "final.wav").exists()
    info = sf.info(str(o / "final.wav"))
    assert abs(info.duration - out["duration"]) < 0.3
    if shutil.which("ffmpeg"):
        assert (o / "final.mp3").exists() and out["loudness_normalized"]
        assert info.samplerate == 48000
    srt = (o / "final.srt").read_text(encoding="utf-8")
    assert "첫째 문장입니다." in srt and "3개" in srt          # 자막은 원문
    tl = json.loads((o / "timeline.json").read_text(encoding="utf-8"))
    assert all(a["end"] <= b["start"] for a, b in zip(tl, tl[1:]))
    assert (o / "chapters.txt").read_text(encoding="utf-8").startswith("00:00 시작")
    job = json.loads((d / "job.json").read_text(encoding="utf-8"))
    assert job["status"] == "done" and job["progress"]["done"] == job["progress"]["total"]
    assert events[-1]["type"] == "done"


def test_cache_reuses_unchanged_sentences(tmp_path):
    _run(tmp_path)
    edited = SCRIPT.replace("마지막 문장.", "고친 마지막 문장.")
    _, _, events = _run(tmp_path, script="새 문단을 맨 앞에 넣었습니다.\n\n" + edited)
    done = [e for e in events if e["type"] == "chunk_done"]
    fresh = [e for e in done if not e["cached"]]
    assert len(fresh) == 2       # 새 첫 문단 + 고친 마지막 문장만 새로 만든다 (번호가 밀려도 캐시 유지)


def test_regen_one_chunk(tmp_path):
    d, _, _ = _run(tmp_path)
    edit_chunk(d, 2, text="고쳐 쓴 문장입니다.")
    events = []
    Runner(tmp_path / "cache").run(d, progress=events.append, only={2})
    fresh = [e["index"] for e in events if e["type"] == "chunk_done" and not e["cached"]]
    assert fresh == [2]
    assert "고쳐 쓴 문장입니다." in (d / "out" / "final.srt").read_text(encoding="utf-8")


def test_qa_retries_glitch(tmp_path):
    voice = json.loads(VOICE.read_text(encoding="utf-8"))
    voice["params"] = {"glitch_seeds": [1234]}        # 첫 시도는 일부러 3배 길게
    vp = tmp_path / "voice.json"
    vp.write_text(json.dumps(voice), encoding="utf-8")
    d = create_job(tmp_path / "jobs", "이 문장은 첫 시도에 일부러 늘어지게 만들어 봅니다.", vp, settings={"qa": "retry"})
    Runner(tmp_path / "cache").run(d)
    rep = json.loads((d / "out" / "report.json").read_text(encoding="utf-8"))
    c = rep["chunks"][0]
    assert c["tries"] == 2 and c["ok"] and c["seed"] != 1234
    assert rep["flagged"] == []


def test_cancel(tmp_path):
    d = create_job(tmp_path / "jobs", SCRIPT, VOICE)
    out = Runner(tmp_path / "cache").run(d, should_cancel=lambda: True)
    assert out == {}
    assert json.loads((d / "job.json").read_text(encoding="utf-8"))["status"] == "cancelled"
