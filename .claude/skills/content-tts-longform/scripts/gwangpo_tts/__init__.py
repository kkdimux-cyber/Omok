"""광포 보이스 TTS 엔진: 길이 제한 없는 대본 → 내 목소리 음성 + 자막.

from gwangpo_tts import synth_script, Runner, create_job, plan_chunks, normalize
"""
from .chunker import plan_chunks, estimate_seconds
from .pipeline import DEFAULTS, Runner, create_job, edit_chunk, load_job, synth_script
from .textnorm_ko import load_lexicon, normalize

__version__ = "1.0.0"
__all__ = ["plan_chunks", "estimate_seconds", "DEFAULTS", "Runner", "create_job", "edit_chunk",
           "load_job", "synth_script", "load_lexicon", "normalize", "__version__"]
