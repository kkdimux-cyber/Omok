"""CPU 엔진 어댑터를 공식 API 모양을 흉내 낸 가짜로 시험한다(실제 모델은 이 환경에서 받을 수 없다).
- mossnano : MOSS-TTS-Nano onnx_tts_runtime.OnnxTtsRuntime(model_dir, thread_count, execution_provider).synthesize(...)
- qwen3cpp : qwentts.cpp tts-server  POST /v1/audio/voices, POST /v1/audio/speech (README 기준)
"""
import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import soundfile as sf

from gwangpo_tts.engines import make_engine, load_voice
from gwangpo_tts.pipeline import Runner, create_job

FAKE_MOSS = '''
import numpy as np
CALLS = []
class OnnxTtsRuntime:
    def __init__(self, model_dir=None, *, thread_count=4, max_new_frames=None, do_sample=None,
                 sample_mode=None, execution_provider="cpu", output_dir="generated_audio"):
        CALLS.append(("init", dict(model_dir=model_dir, thread_count=thread_count, execution_provider=execution_provider)))
        self.manifest = {"generation_defaults": {"audio_temperature": 0.8}}
    def synthesize(self, *, text, voice=None, prompt_audio_path=None, output_audio_path=None, sample_mode=None,
                   do_sample=True, streaming=False, max_new_frames=None, voice_clone_max_text_tokens=75,
                   enable_wetext=True, enable_normalize_tts_text=True, seed=None):
        CALLS.append(("synth", dict(text=text, voice=voice, prompt=prompt_audio_path, wetext=enable_wetext, seed=seed,
                                     max_tokens=voice_clone_max_text_tokens)))
        n = 48000 * max(1, len(text)) // 7
        t = np.arange(n) / 48000
        wav = np.stack([0.2 * np.sin(2 * np.pi * 200 * t)] * 2, axis=1).astype(np.float32)  # (frames, 2) 스테레오
        return {"waveform": wav, "sample_rate": 48000, "audio_path": output_audio_path}
'''


def test_mossnano_adapter(tmp_path):
    repo = tmp_path / "MOSS-TTS-Nano"
    repo.mkdir()
    (repo / "onnx_tts_runtime.py").write_text(FAKE_MOSS, encoding="utf-8")
    vdir = tmp_path / "voice"
    vdir.mkdir()
    sf.write(str(vdir / "ref.wav"), np.zeros(48000, np.float32), 48000)
    (vdir / "voice.json").write_text(json.dumps({
        "engine": "mossnano", "repo_dir": str(repo), "ref_audio": "ref.wav", "threads": 3,
        "params": {"audio_temperature": 0.7, "voice_clone_max_text_tokens": 60}}), encoding="utf-8")
    eng = make_engine(load_voice(vdir / "voice.json"))
    import onnx_tts_runtime as fake
    audio, sr = eng.synth("안녕하세요 광포입니다", 77)
    assert sr == 48000 and audio.ndim == 1 and len(audio) > 0          # 스테레오 → 모노
    init = fake.CALLS[0][1]
    assert init["thread_count"] == 3 and init["execution_provider"] == "cpu"
    assert init["model_dir"].endswith("models")
    syn = fake.CALLS[-1][1]
    assert syn["wetext"] is False and syn["seed"] == 77 and syn["prompt"].endswith("ref.wav") and syn["max_tokens"] == 60
    assert eng.rt.manifest["generation_defaults"]["audio_temperature"] == 0.7
    eng.close()
    sys.modules.pop("onnx_tts_runtime", None)


class _Fake(BaseHTTPRequestHandler):
    voices = {}
    speech = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/audio/voices":
            assert {"name", "ref_text", "spk_b64", "rvq_b64"} <= set(body)
            _Fake.voices[body["name"]] = body
            out, ctype = b'{"ok":true}', "application/json"
        elif self.path == "/v1/audio/speech":
            assert body["voice"] in _Fake.voices and body["response_format"] == "wav" and body["language"] == "Korean"
            _Fake.speech.append(body)
            buf = io.BytesIO()
            n = 24000 * max(1, len(body["input"])) // 7
            sf.write(buf, (0.2 * np.sin(np.arange(n) / 10)).astype(np.float32), 24000, format="WAV")
            out, ctype = buf.getvalue(), "audio/wav"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def test_qwen3cpp_adapter_through_pipeline(tmp_path):
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        vdir = tmp_path / "voice"
        vdir.mkdir()
        (vdir / "ref.spk").write_bytes(b"spk")
        (vdir / "ref.rvq").write_bytes(b"rvq")
        (vdir / "voice.json").write_text(json.dumps({
            "engine": "qwen3cpp", "api_url": f"http://127.0.0.1:{srv.server_port}", "voice_name": "gwangpo",
            "spk": "ref.spk", "rvq": "ref.rvq", "ref_text": "안녕하세요.", "params": {"temperature": 0.8}}), encoding="utf-8")
        d = create_job(tmp_path / "jobs", "첫 문장입니다. 두 번째 문장입니다.\n\n새 문단입니다.", vdir / "voice.json",
                       settings={"qa": "retry"})
        out = Runner(tmp_path / "cache").run(d)
        assert (d / "out" / "final.wav").exists() and out["duration"] > 1
        assert _Fake.voices["gwangpo"]["spk_b64"] == "c3Br"           # base64("spk")
        assert all(b["temperature"] == 0.8 and "seed" in b for b in _Fake.speech)
    finally:
        srv.shutdown()
