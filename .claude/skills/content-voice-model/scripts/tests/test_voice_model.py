"""가짜 엔진으로 voice.json 만들기·시험 생성·블라인드 비교, 파인튜닝은 dry-run 으로 확인."""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import bakeoff  # noqa: E402
import finetune  # noqa: E402
import make_voice  # noqa: E402


def _dataset(tmp: Path) -> Path:
    ds = tmp / "dataset"
    (ds / "exports").mkdir(parents=True)
    sr = 48000
    t = np.arange(int(sr * 6)) / sr
    sf.write(str(ds / "ref.wav"), (0.2 * np.sin(2 * np.pi * 180 * t)).astype(np.float32), sr)
    (ds / "ref.txt").write_text("안녕하세요, 광포입니다.\n", encoding="utf-8")
    (ds / "exports" / "qwen3_train_raw.jsonl").write_text("{}\n", encoding="utf-8")
    (ds / "exports" / "voxcpm_train.jsonl").write_text("{}\n", encoding="utf-8")
    return ds


def test_make_voice_versions_and_test(tmp_path, capsys):
    ds = _dataset(tmp_path)
    vroot = tmp_path / "voices"
    make_voice.main(["--id", "gwangpo", "--engine", "qwen3", "--dataset", str(ds), "--voices", str(vroot)])
    v = json.loads((vroot / "gwangpo" / "voice.json").read_text(encoding="utf-8"))
    assert v["engine"] == "qwen3" and v["ref_audio"] == "ref.wav" and v["ref_text"] == "안녕하세요, 광포입니다."
    assert v["version"] == 1 and v["consent"] == "본인 목소리"
    make_voice.main(["--id", "gwangpo", "--engine", "qwen3", "--dataset", str(ds), "--voices", str(vroot),
                     "--set", "params={\"temperature\": 0.8}", "--test", "--engine-override", "dummy"])
    v2 = json.loads((vroot / "gwangpo" / "voice.json").read_text(encoding="utf-8"))
    assert v2["version"] == 2 and v2["params"] == {"temperature": 0.8}
    assert (vroot / "gwangpo" / "voice.v1.json").exists()
    assert len(list((vroot / "gwangpo" / "samples").glob("test*.wav"))) == 4
    assert "RTF" in capsys.readouterr().out


def test_bakeoff_page(tmp_path):
    ds = _dataset(tmp_path)
    vroot = tmp_path / "voices"
    for vid in ("a", "b"):
        make_voice.main(["--id", vid, "--engine", "dummy", "--dataset", str(ds), "--voices", str(vroot)])
    out = tmp_path / "bake"
    bakeoff.main(["--voices", str(vroot / "a" / "voice.json"), str(vroot / "b" / "voice.json"),
                  "--ref", str(ds / "ref.wav"), "--out", str(out), "--asr", "none"])
    page = (out / "listen.html").read_text(encoding="utf-8")
    assert page.count("<audio") == 2 * len(bakeoff.DEFAULT_SENTENCES) + 1
    assert "결과 보기" in page and "__KEY__" not in page
    res = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert set(res["voices"]) == {"a v1", "b v1"}


def test_finetune_dry_runs(tmp_path, capsys):
    ds = _dataset(tmp_path)
    finetune.main(["qwen3", "--dataset", str(ds), "--repo", str(tmp_path / "Q"), "--out", str(tmp_path / "v" / "ft"), "--dry-run"])
    out = capsys.readouterr().out
    assert "prepare_data.py" in out and "sft_12hz.py" in out and "--speaker_name gwangpo" in out
    assert "checkpoint-epoch-2" in out
    finetune.main(["voxcpm", "--dataset", str(ds), "--repo", str(tmp_path / "V"), "--pretrained", str(tmp_path / "w"),
                   "--out", str(tmp_path / "v" / "lora"), "--dry-run"])
    out = capsys.readouterr().out
    assert "train_voxcpm_finetune.py" in out and "train_manifest:" in out
    assert not (tmp_path / "v").exists()   # dry-run 은 아무것도 만들지 않는다
