"""대본을 TTS 조각(chunk)으로 나눈다.

길이 제한 없이 생성하는 핵심은 "한 번에 다 넣지 않는 것"이다. 모델은 짧은 입력에서 가장 안정적이고,
조각마다 따로 만들면 중간에 실패해도 그 조각만 다시 만들면 된다.

대본 문법 (모두 선택 사항)
- 빈 줄            : 문단 구분 (조금 긴 쉼)
- ---  또는 ***    : 장면 구분 (긴 쉼)
- # 제목           : 읽고 나서 장면 쉼. 챕터(유튜브 타임스탬프)로 기록
- // 메모          : 읽지 않는다
- [쉼 2] [쉼 1.5초] [pause 2] : 그 자리에 2초 쉼
- 줄바꿈           : 문장 경계로 본다
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from .textnorm_ko import normalize

DEFAULT_PAUSES = {"sentence": 250, "paragraph": 700, "section": 1500}

_PAUSE_TAG = re.compile(r"\[\s*(?:쉼|pause|휴식)\s*([\d.]+)\s*(?:초|s|sec)?\s*\]", re.I)
_SECTION = re.compile(r"^\s*(?:-{3,}|\*{3,}|={3,})\s*$")
_SENT_END = re.compile(r"(?<=[.!?…])[\"'”’)\]]*\s+")
_BREAKS = [r"[,，;；:]\s+", r"\s+(?=그리고|그런데|하지만|그래서|그러나|또한|특히)",
           r"(?<=[고며서데지만면])\s+", r"\s+"]


@dataclass
class Chunk:
    index: int
    text: str                      # 자막·화면에 보이는 원문
    tts_text: str                  # 모델에 넣는 정규화된 문장
    sentences: list[str] = field(default_factory=list)
    pause_after_ms: int = 250
    paragraph: int = 0
    heading: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def split_sentences(line: str) -> list[str]:
    parts = [p.strip() for p in _SENT_END.split(line.strip())]
    return [p for p in parts if p]


def _split_long(sentence: str, max_chars: int) -> list[str]:
    """max_chars보다 긴 문장을 쉼표 → 접속어 → 연결어미 → 공백 순으로 가운데 가까운 곳에서 자른다."""
    if len(sentence) <= max_chars:
        return [sentence]
    mid = len(sentence) / 2
    for pat in _BREAKS:
        cuts = [m.end() for m in re.finditer(pat, sentence) if 8 < m.end() < len(sentence) - 8]
        if cuts:
            cut = min(cuts, key=lambda c: abs(c - mid))
            left, right = sentence[:cut].strip(), sentence[cut:].strip()
            return _split_long(left, max_chars) + _split_long(right, max_chars)
    cut = int(mid)  # 띄어쓰기가 전혀 없는 아주 긴 문자열
    return _split_long(sentence[:cut], max_chars) + _split_long(sentence[cut:], max_chars)


def plan_chunks(script: str, *, target_chars: int = 120, max_chars: int = 200,
                pauses: dict | None = None, lexicon: dict | None = None,
                spell_acronyms: bool = False) -> tuple[list[Chunk], int]:
    """대본 → (조각 목록, 맨 앞 무음 ms).

    한 문단 안에서는 짧은 문장을 target_chars까지 묶는다. 문단·장면 경계는 넘지 않는다.
    """
    pz = {**DEFAULT_PAUSES, **(pauses or {})}
    chunks: list[Chunk] = []
    lead_ms = 0
    para = 0
    buf: list[str] = []          # 현재 문단의 문장들
    pending_pause = None         # 다음 경계에서 쓸 쉼 종류

    def add_pause(ms: int) -> None:
        """[쉼 N]은 그 자리의 쉼을 N초로 만든다(이미 더 길면 그대로)."""
        nonlocal lead_ms
        if chunks:
            chunks[-1].pause_after_ms = max(chunks[-1].pause_after_ms, ms)
        else:
            lead_ms += ms

    def flush(boundary: str) -> None:
        nonlocal buf, para
        if not buf:
            if chunks and boundary != "sentence":
                chunks[-1].pause_after_ms = max(chunks[-1].pause_after_ms, pz[boundary])
            return
        pieces: list[str] = []
        for s in buf:
            pieces.extend(_split_long(s, max_chars))
        groups: list[list[str]] = []
        for s in pieces:
            if groups and len(" ".join(groups[-1] + [s])) <= target_chars:
                groups[-1].append(s)
            else:
                groups.append([s])
        for g in groups:
            text = " ".join(g)
            tts = normalize(text, lexicon, spell_acronyms)
            if not re.search(r"[\w가-힣]", tts):
                continue
            chunks.append(Chunk(index=len(chunks), text=text, tts_text=tts, sentences=g,
                                pause_after_ms=pz["sentence"], paragraph=para))
        if chunks:
            chunks[-1].pause_after_ms = max(chunks[-1].pause_after_ms, pz[boundary])
        buf = []
        if boundary != "sentence":
            para += 1

    for raw in script.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if line.startswith("//"):
            continue
        if not line:
            flush("paragraph")
            continue
        if _SECTION.match(line):
            flush("section")
            continue
        if line.startswith("#"):
            flush("paragraph")
            title = line.lstrip("#").strip()
            if title:
                chunks.append(Chunk(index=len(chunks), text=title, tts_text=normalize(title, lexicon, spell_acronyms),
                                    sentences=[title], pause_after_ms=pz["section"], paragraph=para, heading=True))
                para += 1
            continue
        # 줄 안의 [쉼 N] 처리
        pos = 0
        for m in _PAUSE_TAG.finditer(line):
            before = line[pos:m.start()].strip()
            if before:
                buf.extend(split_sentences(before))
            flush("sentence")
            add_pause(int(float(m.group(1)) * 1000))
            pos = m.end()
        rest = line[pos:].strip()
        if rest:
            buf.extend(split_sentences(rest))
    flush("paragraph")
    for i, c in enumerate(chunks):
        c.index = i
    if chunks:
        chunks[-1].pause_after_ms = 0
    return chunks, lead_ms


def estimate_seconds(chunks: list[Chunk], lead_ms: int = 0, syllables_per_sec: float = 6.2) -> float:
    """대략적인 재생 시간. 한국어 내레이션은 초당 5.5~7음절 정도다."""
    total = lead_ms / 1000
    for c in chunks:
        syl = len(re.findall(r"[가-힣]", c.tts_text)) + 0.5 * len(re.findall(r"[A-Za-z0-9]", c.tts_text))
        total += max(0.6, syl / syllables_per_sec) + c.pause_after_ms / 1000
    return total
