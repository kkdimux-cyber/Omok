"""TTS 엔진 어댑터. 모든 엔진은 같은 모양으로 쓴다: `audio, sr = engine.synth(text, seed)`.

voice.json 이 어떤 엔진을 쓸지 정한다. 엔진을 바꿔도 파이프라인·서버·화면 코드는 그대로다.

- dummy     : GPU 없이 삐- 소리를 내는 가짜 엔진. 파이프라인·서버·화면 개발과 테스트용.
- qwen3     : Qwen3-TTS (Apache-2.0, 한국어 지원). 3초 복제 / 단일 화자 파인튜닝.
- voxcpm    : VoxCPM2 (Apache-2.0, 한국어 포함 30개 언어, 48kHz). 복제 / LoRA 파인튜닝.
- gptsovits : GPT-SoVITS (MIT, 한국어 지원). 따로 띄운 api_v2.py 서버에 HTTP로 요청.

GPU 엔진은 이 저장소의 클라우드 컨테이너에서 실행해 보지 못했다. 사용자 PC에서 처음 돌릴 때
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
    "qwen3": (120, 200),
    "voxcpm": (120, 200),
    "gptsovits": (80, 120),
}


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


ENGINES = {c.name: c for c in (DummyEngine, Qwen3Engine, VoxCPMEngine, GPTSoVITSEngine)}


def make_engine(voice: dict, override: str | None = None, device: str | None = None) -> Engine:
    name = override or voice.get("engine", "dummy")
    if name not in ENGINES:
        raise ValueError(f"모르는 엔진: {name} (가능: {', '.join(ENGINES)})")
    return ENGINES[name](voice, device)
