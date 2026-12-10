"""TTS 엔진 어댑터. 모든 엔진은 같은 모양으로 쓴다: `audio, sr = engine.synth(text, seed)`.

voice.json 이 어떤 엔진을 쓸지 정한다. 엔진을 바꿔도 파이프라인·서버·화면 코드는 그대로다.

CPU 전용 PC(광포 보이스 기본 환경)
- mossnano  : MOSS-TTS-Nano ONNX (Apache-2.0, 0.1B, 한국어 포함 20개 언어, 48kHz). CPU 실시간을 목표로 만든 모델. 기본값.
- qwen3cpp  : qwentts.cpp (MIT, Qwen3-TTS 를 GGML 로 옮긴 C++ 판). CPU 에서 Qwen3-TTS 품질. 더 느리다.
              tts-server(OpenAI 호환)를 따로 띄워 두고 HTTP 로 부른다.
- gptsovits : GPT-SoVITS (MIT). CPU 로도 돌지만 느릴 수 있다. api_v2.py 서버에 HTTP 로 요청.
GPU 가 있을 때
- qwen3     : Qwen3-TTS PyTorch (Apache-2.0). 3초 복제 / 단일 화자 파인튜닝.
- voxcpm    : VoxCPM2 (Apache-2.0, 30개 언어, 48kHz). 복제 / LoRA 파인튜닝.
시험용
- dummy     : 삐- 소리를 내는 가짜 엔진. 파이프라인·서버·화면 개발과 테스트용.

실제 모델은 이 저장소의 클라우드 컨테이너에서 돌려 보지 못했다(모델 다운로드가 막혀 있음). mossnano·qwen3cpp 어댑터는
공식 소스의 함수·API 모양을 흉내 낸 가짜 모듈/서버로만 시험했다. 사용자 PC에서 처음 돌릴 때
content-voice-model 스킬의 "첫 실행 점검" 순서대로 확인한다.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import math
import random
import re
import zlib
from pathlib import Path

import numpy as np

# 엔진마다 안정적으로 읽는 조각 길이(글자 수). voice.json 의 target_chars / max_chars 가 우선한다.
CHUNK_DEFAULTS = {
    "dummy": (120, 200),
    "mossnano": (80, 120),   # 모델 안의 자동 분할(기본 75 토큰)에 걸리지 않을 만큼 짧게
    "qwen3cpp": (120, 200),
    "qwen3": (120, 200),
    "voxcpm": (120, 200),
    "gptsovits": (80, 120),
}
CPU_ENGINES = {"dummy", "mossnano", "qwen3cpp", "gptsovits"}


def cpu_threads(voice: dict | None = None) -> int:
    """CPU 스레드 수. voice.json "threads" > 환경 변수 GWANGPO_THREADS > 물리 코어 추정(논리 코어 수)."""
    import os
    v = (voice or {}).get("threads") or os.environ.get("GWANGPO_THREADS")
    return max(1, int(v)) if v else max(1, (os.cpu_count() or 4))


def load_voice(path: str | Path) -> dict:
    p = Path(path).expanduser().resolve()
    voice = json.loads(p.read_text(encoding="utf-8"))
    voice["_path"] = str(p)
    voice["_dir"] = str(p.parent)
    voice.setdefault("id", p.parent.name)
    voice.setdefault("engine", "dummy")
    return voice


def resolve(voice: dict, rel: str | None) -> str | None:
    if not rel:
        return None
    p = Path(rel).expanduser()
    if not p.is_absolute():
        p = Path(voice["_dir"]) / p
    return str(p)


def voice_fingerprint(voice: dict) -> str:
    """캐시 키용. voice.json 내용과 참조 음성 파일 내용이 바뀌면 값이 바뀐다."""
    h = hashlib.sha256()
    clean = {k: v for k, v in voice.items() if not k.startswith("_") and k not in ("name", "notes", "description")}
    h.update(json.dumps(clean, sort_keys=True, ensure_ascii=False).encode())
    for key in ("ref_audio", "gpt_weights", "sovits_weights", "lora_path"):
        f = resolve(voice, voice.get(key))
        if f and Path(f).is_file():
            h.update(Path(f).read_bytes() if Path(f).stat().st_size < 50_000_000 else str(Path(f).stat().st_mtime).encode())
    return h.hexdigest()[:16]


def pick_device(pref: str | None = None) -> str:
    if pref:
        return pref
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda:0"
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return "mps"
    except ImportError:
        pass
    return "cpu"


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed % (2 ** 32))
    try:
        import torch
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
    except ImportError:
        pass


def _mono_f32(x) -> np.ndarray:
    try:
        import torch
        if isinstance(x, torch.Tensor):
            x = x.detach().float().cpu().numpy()
    except ImportError:
        pass
    a = np.asarray(x, dtype=np.float32)
    if a.ndim == 2:
        a = a.mean(axis=0 if a.shape[0] < a.shape[1] else 1)
    return np.squeeze(a).astype(np.float32)


class Engine:
    name = "base"

    def __init__(self, voice: dict, device: str | None = None):
        self.voice = voice
        self.device = device
        self.params = dict(voice.get("params") or {})
        t, m = CHUNK_DEFAULTS.get(self.name, (120, 200))
        self.target_chars = int(voice.get("target_chars", t))
        self.max_chars = int(voice.get("max_chars", m))

    def synth(self, text: str, seed: int) -> tuple[np.ndarray, int]:
        raise NotImplementedError

    def close(self) -> None:
        pass


class DummyEngine(Engine):
    """음절마다 짧은 음을 내는 가짜 엔진. 길이가 글자 수에 비례하므로 진행률·자막·이어붙이기 검증에 쓴다.
    params.glitch_seeds 에 든 시드는 일부러 3배 길게 만들어 품질 검사·재시도 경로를 시험한다."""
    name = "dummy"

    def synth(self, text: str, seed: int) -> tuple[np.ndarray, int]:
        sr = int(self.params.get("sample_rate", 24000))
        rate = float(self.params.get("syllables_per_sec", 6.2))
        stretch = 3.0 if seed in set(self.params.get("glitch_seeds", [])) else 1.0
        syl = 1.0 / rate * stretch
        rng = np.random.default_rng(zlib.crc32(text.encode()) ^ seed)
        out = [np.zeros(int(0.05 * sr), np.float32)]
        for ch in text:
            if re.match(r"[가-힣A-Za-z0-9]", ch):
                n = int(syl * sr)
                t = np.arange(n) / sr
                f0 = 150 + (ord(ch) % 37) * 3 + rng.normal(0, 2)
                tone = sum(np.sin(2 * math.pi * f0 * k * t) / k for k in (1, 2, 3))
                env = np.sin(np.pi * np.arange(n) / n) ** 2
                out.append((0.25 * tone * env).astype(np.float32))
            elif ch in ",.!?…":
                out.append(np.zeros(int(0.18 * sr), np.float32))
            elif ch.isspace():
                out.append(np.zeros(int(0.04 * sr), np.float32))
        out.append(np.zeros(int(0.05 * sr), np.float32))
        return np.concatenate(out), sr


class Qwen3Engine(Engine):
    """voice.json 예
    {"engine": "qwen3", "model": "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "mode": "clone",
     "ref_audio": "ref.wav", "ref_text": "참조 음성에서 실제로 말한 문장", "language": "Korean"}
    파인튜닝한 체크포인트는 {"mode": "finetuned", "model": "<checkpoint 폴더>", "speaker": "<학습 때 speaker_name>"}"""
    name = "qwen3"

    def __init__(self, voice: dict, device: str | None = None):
        super().__init__(voice, device)
        import torch
        from qwen_tts import Qwen3TTSModel
        self.device = pick_device(device)
        if self.device == "cpu":
            torch.set_num_threads(cpu_threads(voice))
        cuda = self.device.startswith("cuda")
        attn = voice.get("attn") or ("flash_attention_2" if cuda and importlib.util.find_spec("flash_attn") else "sdpa")
        self.model = Qwen3TTSModel.from_pretrained(
            resolve(voice, voice.get("model")) if voice.get("model", "").startswith((".", "/", "~")) else voice.get("model", "Qwen/Qwen3-TTS-12Hz-1.7B-Base"),
            device_map=self.device,
            dtype=torch.bfloat16 if cuda else torch.float32,
            attn_implementation=attn,
            **(voice.get("load_kwargs") or {}),
        )
        self.mode = voice.get("mode", "clone")
        self.language = voice.get("language", "Korean")
        self.prompt = None
        if self.mode == "clone":
            ref_text = voice.get("ref_text") or None
            self.prompt = self.model.create_voice_clone_prompt(
                ref_audio=resolve(voice, voice["ref_audio"]), ref_text=ref_text,
                x_vector_only_mode=ref_text is None)

    def synth(self, text: str, seed: int) -> tuple[np.ndarray, int]:
        seed_everything(seed)
        if self.mode == "clone":
            wavs, sr = self.model.generate_voice_clone(
                text=text, language=self.language, voice_clone_prompt=self.prompt, **self.params)
        else:
            wavs, sr = self.model.generate_custom_voice(
                text=text, speaker=self.voice["speaker"], language=self.language,
                instruct=self.voice.get("instruct"), **self.params)
        return _mono_f32(wavs[0]), int(sr)


class VoxCPMEngine(Engine):
    """voice.json 예
    {"engine": "voxcpm", "model": "openbmb/VoxCPM2", "ref_audio": "ref.wav", "ref_text": "...",
     "params": {"cfg_value": 2.0, "inference_timesteps": 10}}
    LoRA 로 파인튜닝했으면 "lora_path": "<학습 결과 폴더 또는 .pth>" 를 넣는다
    (VoxCPM.from_pretrained 의 lora_weights_path 로 전달된다. 폴더에 lora_config.json 이 있으면 r/alpha 를 그대로 읽는다)."""
    name = "voxcpm"

    def __init__(self, voice: dict, device: str | None = None):
        super().__init__(voice, device)
        from voxcpm import VoxCPM
        model = voice.get("model", "openbmb/VoxCPM2")
        if model.startswith((".", "/", "~")):
            model = resolve(voice, model)
        kw = dict(voice.get("load_kwargs") or {})
        if voice.get("lora_path"):
            kw["lora_weights_path"] = resolve(voice, voice["lora_path"])
        self.model = VoxCPM.from_pretrained(model, load_denoiser=bool(voice.get("denoiser", False)), **kw)
        self.ref = resolve(voice, voice.get("ref_audio"))
        self.ref_text = voice.get("ref_text") or None

    def synth(self, text: str, seed: int) -> tuple[np.ndarray, int]:
        kw = {"cfg_value": 2.0, "inference_timesteps": 10, **self.params}
        if self.ref:
            kw["reference_wav_path"] = self.ref
            if self.ref_text:  # 참조 음성 + 그 대본을 같이 주면 가장 비슷하게 복제된다
                kw["prompt_wav_path"] = self.ref
                kw["prompt_text"] = self.ref_text
        seed_everything(seed)
        wav = self.model.generate(text=text, seed=seed, **kw)
        return _mono_f32(wav), int(self.model.tts_model.sample_rate)


class GPTSoVITSEngine(Engine):
    """GPT-SoVITS 의 api_v2.py 를 먼저 띄워 둔다: python api_v2.py -a 127.0.0.1 -p 9880
    voice.json 예
    {"engine": "gptsovits", "api_url": "http://127.0.0.1:9880", "ref_audio": "ref.wav", "ref_text": "...",
     "gpt_weights": "GPT_weights_v2ProPlus/gwangpo-e15.ckpt", "sovits_weights": "SoVITS_weights_v2ProPlus/gwangpo_e8.pth"}"""
    name = "gptsovits"

    def __init__(self, voice: dict, device: str | None = None):
        super().__init__(voice, device)
        self.url = voice.get("api_url", "http://127.0.0.1:9880").rstrip("/")
        for key, ep in (("gpt_weights", "set_gpt_weights"), ("sovits_weights", "set_sovits_weights")):
            if voice.get(key):
                self._get(f"/{ep}", {"weights_path": voice[key]})

    def _get(self, path: str, query: dict) -> bytes:
        from urllib.parse import urlencode
        from urllib.request import urlopen
        with urlopen(f"{self.url}{path}?{urlencode(query)}", timeout=120) as r:
            return r.read()

    def synth(self, text: str, seed: int) -> tuple[np.ndarray, int]:
        import soundfile as sf
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        body = {
            "text": text, "text_lang": self.voice.get("language", "ko"),
            "ref_audio_path": resolve(self.voice, self.voice["ref_audio"]),
            "prompt_text": self.voice.get("ref_text", ""), "prompt_lang": self.voice.get("language", "ko"),
            "text_split_method": "cut0",  # 이미 잘라서 보내므로 서버에서는 자르지 않는다
            "batch_size": 1, "media_type": "wav", "streaming_mode": False, "seed": seed,
            **self.params,
        }
        req = Request(self.url + "/tts", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=600) as r:
                data = r.read()
        except HTTPError as e:
            raise RuntimeError(f"GPT-SoVITS 오류 {e.code}: {e.read()[:300]!r}") from e
        audio, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=False)
        return _mono_f32(audio), int(sr)


class MossNanoEngine(Engine):
    """MOSS-TTS-Nano ONNX CPU 런타임을 같은 프로세스에서 쓴다(PyTorch GPU 불필요).
    준비: git clone https://github.com/OpenMOSS/MOSS-TTS-Nano && pip install -r requirements.txt && pip install -e .
    voice.json 예
    {"engine": "mossnano", "repo_dir": "C:/tools/MOSS-TTS-Nano", "model_dir": "C:/tools/MOSS-TTS-Nano/models",
     "ref_audio": "ref.wav", "threads": 8, "params": {"audio_temperature": 0.8}}
    repo_dir 를 비우면 환경 변수 MOSS_TTS_NANO_DIR 을 쓴다. model_dir 가 비어 있으면 첫 실행 때 Hugging Face 에서 받는다.
    복제는 참조 음성만 쓴다(ref_text 불필요). 한국어 정규화는 우리 쪽에서 이미 했으므로 WeTextProcessing(중·영 전용)은 끈다."""
    name = "mossnano"
    GEN_KEYS = ("text_temperature", "text_top_p", "text_top_k", "audio_temperature", "audio_top_p", "audio_top_k",
                "audio_repetition_penalty")
    CALL_KEYS = ("voice_clone_max_text_tokens", "max_new_frames", "sample_mode", "do_sample", "enable_normalize_tts_text")

    def __init__(self, voice: dict, device: str | None = None):
        super().__init__(voice, device)
        import os
        import sys
        import tempfile
        repo = resolve(voice, voice.get("repo_dir")) or os.environ.get("MOSS_TTS_NANO_DIR")
        if not repo or not Path(repo).is_dir():
            raise RuntimeError("MOSS-TTS-Nano 저장소 폴더를 voice.json repo_dir 또는 MOSS_TTS_NANO_DIR 로 알려 주세요.")
        if repo not in sys.path:
            sys.path.insert(0, repo)
        from onnx_tts_runtime import OnnxTtsRuntime
        model_dir = resolve(voice, voice.get("model_dir")) or str(Path(repo) / "models")
        self.rt = OnnxTtsRuntime(model_dir=model_dir, thread_count=cpu_threads(voice),
                                 execution_provider=voice.get("execution_provider", "cpu"))
        gd = self.rt.manifest.setdefault("generation_defaults", {})
        for k in self.GEN_KEYS:
            if k in self.params:
                gd[k] = self.params[k]
        self.ref = resolve(voice, voice.get("ref_audio"))
        self.preset = voice.get("preset_voice")  # 참조 음성 대신 내장 목소리(시험용)
        self._tmp = tempfile.mkdtemp(prefix="gwangpo-moss-")

    def synth(self, text: str, seed: int) -> tuple[np.ndarray, int]:
        kw = {k: self.params[k] for k in self.CALL_KEYS if k in self.params}
        r = self.rt.synthesize(text=text, voice=self.preset, prompt_audio_path=self.ref,
                               output_audio_path=str(Path(self._tmp) / "chunk.wav"),
                               enable_wetext=False, seed=seed, **kw)
        return _mono_f32(r["waveform"]), int(r["sample_rate"])

    def close(self) -> None:
        import shutil
        shutil.rmtree(self._tmp, ignore_errors=True)


class QwenCppEngine(Engine):
    """qwentts.cpp 의 tts-server(OpenAI 호환, CPU 빌드)에 HTTP 로 요청한다.
    준비: ./buildcpu.sh 로 빌드(Windows 는 WSL 또는 CPU Docker 이미지), GGUF 모델(0.6B/1.7B base, Q8_0 권장)을 받고
      build/qwen-codec --model <tokenizer.gguf> --talker <talker.gguf> -i ref.wav   → ref.spk, ref.rvq
      build/tts-server --model <talker.gguf> --codec <tokenizer.gguf> --port 8080
    voice.json 예
    {"engine": "qwen3cpp", "api_url": "http://127.0.0.1:8080", "voice_name": "gwangpo",
     "spk": "ref.spk", "rvq": "ref.rvq", "ref_text": "참조 음성에서 실제로 한 말", "language": "Korean"}"""
    name = "qwen3cpp"

    def __init__(self, voice: dict, device: str | None = None):
        super().__init__(voice, device)
        import base64
        self.url = voice.get("api_url", "http://127.0.0.1:8080").rstrip("/")
        self.vname = voice.get("voice_name") or voice.get("id", "gwangpo")
        self.language = voice.get("language", "Korean")
        spk, rvq = resolve(voice, voice.get("spk")), resolve(voice, voice.get("rvq"))
        if spk and rvq:  # 서버에 복제 목소리를 등록한다(이름이 같으면 덮어쓴다)
            body = {"name": self.vname, "ref_text": voice.get("ref_text", ""),
                    "spk_b64": base64.b64encode(Path(spk).read_bytes()).decode(),
                    "rvq_b64": base64.b64encode(Path(rvq).read_bytes()).decode()}
            self._post("/v1/audio/voices", body)

    def _post(self, path: str, body: dict) -> bytes:
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        req = Request(self.url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=1800) as r:
                return r.read()
        except HTTPError as e:
            raise RuntimeError(f"qwentts.cpp 오류 {e.code}: {e.read()[:300]!r}") from e

    def synth(self, text: str, seed: int) -> tuple[np.ndarray, int]:
        import soundfile as sf
        body = {"input": text, "voice": self.vname, "language": self.language, "response_format": "wav",
                "seed": seed, **self.params}
        audio, sr = sf.read(io.BytesIO(self._post("/v1/audio/speech", body)), dtype="float32", always_2d=False)
        return _mono_f32(audio), int(sr)


ENGINES = {c.name: c for c in (DummyEngine, MossNanoEngine, QwenCppEngine, Qwen3Engine, VoxCPMEngine, GPTSoVITSEngine)}


def make_engine(voice: dict, override: str | None = None, device: str | None = None) -> Engine:
    name = override or voice.get("engine", "dummy")
    if name not in ENGINES:
        raise ValueError(f"모르는 엔진: {name} (가능: {', '.join(ENGINES)})")
    return ENGINES[name](voice, device)
