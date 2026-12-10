"""생성된 조각이 대본대로 말했는지 검사한다.

자기회귀 TTS 모델은 가끔 말을 반복하거나, 건너뛰거나, 끝에 웅얼거림을 붙인다(환각).
긴 대본일수록 한 번은 꼭 나온다. 그래서 조각마다 두 가지를 본다.
1) 길이 검사: 글자 수에 비해 너무 길거나 짧으면 이상하다 (ASR 없이도 된다)
2) 받아쓰기 검사: faster-whisper 로 받아 적어 원문과 글자 오류율(CER)을 비교한다
문제가 있으면 시드를 바꿔 다시 만들고, 가장 나은 결과를 고른다.
(ebook2audiobook 의 환각 검사 방식을 조각 단위 재시도로 옮긴 것)
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

import numpy as np

from .textnorm_ko import normalize


def syllables(text: str) -> float:
    return len(re.findall(r"[가-힣]", text)) + 0.5 * len(re.findall(r"[A-Za-z0-9]", text))


def duration_ratio(seconds: float, tts_text: str, rate: float = 6.2) -> float | None:
    """실제 길이 / 예상 길이. 음절이 너무 적으면 판단하지 않는다(None)."""
    syl = syllables(tts_text)
    if syl < 6:
        return None
    return seconds / (syl / rate)


def _clean(s: str) -> str:
    return re.sub(r"[^가-힣a-z0-9]", "", normalize(s).lower())


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(reference: str, hypothesis: str) -> float:
    r, h = _clean(reference), _clean(hypothesis)
    return levenshtein(r, h) / max(1, len(r))


class Verifier:
    """faster-whisper 받아쓰기. 설치돼 있지 않으면 Verifier.create() 가 None 을 돌려준다."""

    def __init__(self, model_size: str | None = None, device: str | None = None, language: str = "ko"):
        from faster_whisper import WhisperModel
        try:
            import torch
            cuda = torch.cuda.is_available()
        except ImportError:
            cuda = False
        device = device or ("cuda" if cuda else "cpu")
        size = model_size or ("large-v3-turbo" if device == "cuda" else "small")
        compute = "float16" if device == "cuda" else "int8"
        kw = {}
        if device == "cpu":  # CPU 에서는 코어를 다 쓴다 (TTS 와 번갈아 돌므로 겹치지 않는다)
            from .engines import cpu_threads
            kw["cpu_threads"] = cpu_threads()
        try:
            self.model = WhisperModel(size, device=device, compute_type=compute, **kw)
        except Exception:
            if size != "large-v3-turbo":
                raise
            self.model = WhisperModel("large-v3", device=device, compute_type=compute, **kw)
        self.language = language

    @classmethod
    def create(cls, **kw) -> "Verifier | None":
        try:
            return cls(**kw)
        except ImportError:
            return None

    def transcribe(self, audio: np.ndarray, sr: int) -> str:
        import soundfile as sf
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.wav"
            sf.write(p, audio, sr)
            segments, _ = self.model.transcribe(str(p), language=self.language, beam_size=5,
                                                condition_on_previous_text=False, vad_filter=False)
            return " ".join(s.text.strip() for s in segments)
