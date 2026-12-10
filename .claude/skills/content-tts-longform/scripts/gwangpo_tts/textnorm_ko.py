"""한국어 TTS용 텍스트 정규화.

TTS 모델이 가장 자주 틀리는 곳은 숫자·단위·기호다. "3개"를 "삼개"로, "6월"을 "육월"로 읽으면
아무리 목소리가 좋아도 바로 티가 난다. 그래서 모델에 넣기 전에 사람이 읽는 그대로 한글로 바꾼다.

규칙 요약
- 고유어 수(한, 두, 세 …)를 쓰는 단위: 개, 명, 살, 시(시각), 시간, 마리, 번, 배, 달 … (1~99)
- 한자어 수(일, 이, 삼 …)를 쓰는 단위: 원, 년, 월, 일, 분, 초, 층, 개월, 퍼센트 … 와 단위 없는 숫자
- 6월 → 유월, 10월 → 시월 / 1번째 → 첫 번째 / 20살 → 스무 살 / 10000 → 만
- 전화번호는 한 자리씩(0 → 공), 소수점은 "점" 뒤 한 자리씩
- 사용자 발음 사전(lexicon)을 숫자 변환보다 먼저 적용한다. 브랜드·영어 약어 읽기는 사전으로 고친다.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

__all__ = ["normalize", "sino", "native", "load_lexicon", "spell_digits"]

SINO_DIGITS = "영일이삼사오육칠팔구"
PHONE_DIGITS = "공일이삼사오육칠팔구"
NATIVE_TENS = {1: "열", 2: "스물", 3: "서른", 4: "마흔", 5: "쉰", 6: "예순", 7: "일흔", 8: "여든", 9: "아흔"}
NATIVE_ONES_ATTR = {1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯", 6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉"}
NATIVE_ONES = {1: "하나", 2: "둘", 3: "셋", 4: "넷", 5: "다섯", 6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉"}
BIG_UNITS = ["", "만", "억", "조", "경"]

# 고유어 수를 쓰는 단위 (1~99일 때). 100 이상은 한자어로 읽는다.
NATIVE_COUNTERS = [
    "개", "명", "살", "마리", "시간", "시", "번", "잔", "권", "장", "대", "곳", "가지", "달", "줄",
    "벌", "켤레", "송이", "그루", "군데", "사람", "채", "척", "통", "병", "그릇", "모금", "배",
    "판", "쌍", "편", "곡", "자루", "알", "봉지", "칸", "발", "걸음", "바퀴", "방울", "조각", "글자", "마디",
]
# 한자어 수를 쓰는 단위. "개월"처럼 고유어 단위로 시작하는 긴 단위도 여기 넣어 먼저 잡히게 한다.
SINO_COUNTERS = [
    "원", "년", "년생", "월", "일", "분", "초", "층", "호", "회", "등", "위", "점", "개월", "주", "주년",
    "세", "퍼센트", "프로", "도", "킬로", "미터", "그램", "리터", "페이지", "쪽", "회차", "화", "부", "편째",
    "인분", "학년", "반", "단계", "레벨", "기", "차", "강", "장째", "만", "억", "조", "달러", "엔", "유로", "위안",
]
# "3번 출구"처럼 번 뒤에 이런 말이 오면 순서(한자어)로 읽는다.
BEON_SINO_NEXT = ("출구", "문제", "선수", "버스", "트랙", "채널", "방", "게이트", "라인", "타자", "항목", "국도", "고속도로", "홀", "테이블", "카메라")

UNIT_WORDS = {
    "km/h": "킬로미터 퍼 아워", "km": "킬로미터", "cm": "센티미터", "mm": "밀리미터", "m": "미터",
    "kg": "킬로그램", "mg": "밀리그램", "g": "그램", "ml": "밀리리터", "mL": "밀리리터", "L": "리터",
    "TB": "테라바이트", "GB": "기가바이트", "MB": "메가바이트", "KB": "킬로바이트",
    "°C": "도", "℃": "도", "kcal": "킬로칼로리", "Hz": "헤르츠", "kHz": "킬로헤르츠", "fps": "프레임",
}
CURRENCY_PREFIX = {"₩": "원", "$": "달러", "€": "유로", "¥": "엔", "£": "파운드"}
LETTER_NAMES = {
    "A": "에이", "B": "비", "C": "씨", "D": "디", "E": "이", "F": "에프", "G": "지", "H": "에이치",
    "I": "아이", "J": "제이", "K": "케이", "L": "엘", "M": "엠", "N": "엔", "O": "오", "P": "피",
    "Q": "큐", "R": "알", "S": "에스", "T": "티", "U": "유", "V": "브이", "W": "더블유", "X": "엑스",
    "Y": "와이", "Z": "제트",
}

_EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF️‍⃣]")
_URL = re.compile(r"https?://\S+|www\.\S+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


# ---------------------------------------------------------------- 숫자 읽기

def _sino4(n: int) -> str:
    """0 < n < 10000 을 한자어로. 십·백·천 앞의 '일'은 생략한다 (1111 → 천백십일)."""
    out = []
    for value, unit in ((1000, "천"), (100, "백"), (10, "십"), (1, "")):
        d, n = divmod(n, value)
        if d == 0:
            continue
        if d == 1 and unit:
            out.append(unit)
        else:
            out.append(SINO_DIGITS[d] + unit)
    return "".join(out)


def sino(n: int) -> str:
    """정수를 한자어 수로 읽는다. 10000 → 만, 15000 → 만 오천, 1억 → 일억."""
    if n < 0:
        return "마이너스 " + sino(-n)
    if n == 0:
        return "영"
    if n >= 10 ** 20:
        return spell_digits(str(n))
    parts = []
    i = 0
    while n > 0:
        n, g = divmod(n, 10000)
        if g:
            word = "" if (i == 1 and g == 1) else _sino4(g)
            parts.append(word + BIG_UNITS[i])
        i += 1
    return " ".join(reversed(parts))


def native(n: int, attributive: bool = True) -> str:
    """1~99를 고유어 수로. attributive=True면 단위 앞 형태(한, 두, 세, 네, 스무)."""
    if not 1 <= n <= 99:
        return sino(n)
    tens, ones = divmod(n, 10)
    if attributive and n == 20:
        return "스무"
    ones_map = NATIVE_ONES_ATTR if attributive else NATIVE_ONES
    return NATIVE_TENS.get(tens, "") + ones_map.get(ones, "")


def spell_digits(s: str, zero: str = "영") -> str:
    digits = PHONE_DIGITS if zero == "공" else SINO_DIGITS
    return "".join(digits[int(c)] if c.isdigit() else c for c in s)


def _decimal(s: str) -> str:
    whole, _, frac = s.partition(".")
    head = sino(int(whole)) if whole else "영"
    return f"{head} 점 {spell_digits(frac)}" if frac else head


def _number_word(raw: str) -> str:
    """단위 없는 숫자. 앞자리가 0이면(007) 한 자리씩 읽는다."""
    raw = raw.replace(",", "")
    if "." in raw:
        return _decimal(raw)
    if len(raw) > 1 and raw.startswith("0"):
        return spell_digits(raw, zero="공")
    return sino(int(raw))


# ---------------------------------------------------------------- 사전

def load_lexicon(path: str | Path | None) -> dict[str, str]:
    """`단어<TAB>읽기` 형식의 TSV. '#'으로 시작하는 줄은 주석."""
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    lex: dict[str, str] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if "\t" in line:
            k, v = line.split("\t", 1)
        elif "=" in line:
            k, v = line.split("=", 1)
        else:
            continue
        k, v = k.strip(), v.strip()
        if k:
            lex[k] = v
    return lex


def _apply_lexicon(text: str, lexicon: dict[str, str]) -> str:
    if not lexicon:
        return text
    keys = sorted(lexicon, key=len, reverse=True)
    pat = re.compile("|".join(re.escape(k) for k in keys))
    return pat.sub(lambda m: lexicon[m.group(0)], text)


# ---------------------------------------------------------------- 본체

_ALL_COUNTERS = sorted(set(NATIVE_COUNTERS) | set(SINO_COUNTERS), key=len, reverse=True)
_COUNTER_RE = re.compile(r"(?<![\d.])(\d+)\s?(" + "|".join(map(re.escape, _ALL_COUNTERS)) + r")")
_NUM = r"\d[\d,]*(?:\.\d+)?"


def _counter_word(n: int, counter: str, following: str) -> str:
    if counter == "시":
        return (native(n) if 1 <= n <= 12 else sino(n)) + " 시"
    if counter == "대" and n >= 10 and n % 10 == 0:
        return sino(n) + " 대"  # 20대, 30대 (연령대)
    if counter == "번" and following.lstrip().startswith(BEON_SINO_NEXT):
        return sino(n) + " 번"
    if counter in NATIVE_COUNTERS and counter not in SINO_COUNTERS and 1 <= n <= 99:
        return native(n) + " " + counter
    if counter in ("만", "억", "조"):
        return sino(n) + counter  # 3만 → 삼만
    if counter == "월":
        return {6: "유", 10: "시"}.get(n, sino(n)) + "월"
    return sino(n) + " " + counter


def normalize(text: str, lexicon: dict[str, str] | None = None, spell_acronyms: bool = False) -> str:
    """TTS 입력용으로 한국어 문장을 정규화한다. 자막에는 원문을 쓰고, 이 결과는 모델에만 넣는다."""
    t = unicodedata.normalize("NFC", text)
    t = _URL.sub(" 링크 ", t)
    t = _EMAIL.sub(" 이메일 주소 ", t)
    t = _EMOJI.sub("", t)
    t = _apply_lexicon(t, lexicon or {})

    # 전화번호
    t = re.sub(r"(?<!\d)(0\d{1,2})-(\d{3,4})-(\d{4})(?!\d)",
               lambda m: " ".join(spell_digits(g, zero="공") for g in m.groups()), t)
    # 날짜 2026.12.10 / 2026-12-10 / 2026/12/10
    t = re.sub(r"(?<!\d)(\d{4})[./-](\d{1,2})[./-](\d{1,2})\.?(?!\d)",
               lambda m: f"{m.group(1)}년 {int(m.group(2))}월 {int(m.group(3))}일", t)
    # 시각 14:30(:15)
    def _clock(m: re.Match) -> str:
        h, mi, s = int(m.group(1)), int(m.group(2)), m.group(3)
        out = (native(h) if 1 <= h <= 12 else sino(h)) + " 시"
        if mi:
            out += " " + sino(mi) + " 분"
        if s and int(s):
            out += " " + sino(int(s)) + " 초"
        return out
    t = re.sub(r"(?<!\d)(\d{1,2}):(\d{2})(?::(\d{2}))?(?!\d)", _clock, t)
    # 통화 기호 ₩15,000 / $9.99
    t = re.sub(r"([₩$€¥£])\s?(" + _NUM + ")",
               lambda m: _number_word(m.group(2)) + " " + CURRENCY_PREFIX[m.group(1)], t)
    # 퍼센트
    t = re.sub(r"(" + _NUM + r")\s?%", lambda m: _number_word(m.group(1)) + " 퍼센트", t)
    # 영문 단위 (숫자 바로 뒤에 올 때만)
    units = sorted(UNIT_WORDS, key=len, reverse=True)
    t = re.sub(r"(" + _NUM + r")\s?(" + "|".join(map(re.escape, units)) + r")(?![A-Za-z])",
               lambda m: _number_word(m.group(1)) + " " + UNIT_WORDS[m.group(2)], t)
    # 천 단위 쉼표 제거
    while re.search(r"\d,\d{3}", t):
        t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    # 범위 3~5개 → 세 개에서 다섯 개 / 3~5 → 삼에서 오
    def _range(m: re.Match) -> str:
        a, b, counter = int(m.group(1)), int(m.group(2)), m.group(3)
        if counter:
            return _counter_word(a, counter, "") + "에서 " + _counter_word(b, counter, "")
        return sino(a) + "에서 " + sino(b)
    t = re.sub(r"(?<![\d.])(\d+)\s?~\s?(\d+)\s?(" + "|".join(map(re.escape, _ALL_COUNTERS)) + r")?", _range, t)
    # 음수 -5도 → 마이너스 오 도
    t = re.sub(r"(?<![\w\d])-(?=\d)", "마이너스 ", t)
    # 분수 1/2 → 이 분의 일
    t = re.sub(r"(?<![\d/])(\d{1,3})/(\d{1,3})(?![\d/])", lambda m: f"{sino(int(m.group(2)))} 분의 {sino(int(m.group(1)))}", t)
    # 스코어 3:2 → 삼 대 이 (시각 처리 뒤에 남은 것만)
    t = re.sub(r"(?<!\d)(\d{1,3}):(\d{1,3})(?!\d)", lambda m: f"{sino(int(m.group(1)))} 대 {sino(int(m.group(2)))}", t)
    # 서수 1번째 → 첫 번째
    t = re.sub(r"(?<![\d.])(\d+)\s?번째",
               lambda m: ("첫" if m.group(1) == "1" else native(int(m.group(1)))) + " 번째", t)
    # 단위가 붙은 숫자
    t = _COUNTER_RE.sub(lambda m: _counter_word(int(m.group(1)), m.group(2), t[m.end():m.end() + 6]), t)
    # 남은 숫자 (소수 포함)
    t = re.sub(r"\d+(?:\.\d+)?", lambda m: _number_word(m.group(0)), t)

    if spell_acronyms:
        t = re.sub(r"\b[A-Z]{2,5}\b", lambda m: "".join(LETTER_NAMES[c] for c in m.group(0)), t)

    # 기호
    t = t.replace("&", " 앤드 ")
    t = re.sub(r"(?<=\w)\s?\+\s?(?=\w)", " 플러스 ", t)
    t = re.sub(r"\.{3,}|…", "…", t)
    t = re.sub(r"[“”\"‘’'`*_#|<>\[\]{}^\\=]", "", t)
    t = re.sub(r"[()（）]", ", ", t)
    t = t.replace("·", ", ").replace("/", " ")
    t = re.sub(r"(?<=[가-힣])~+", "", t)
    t = t.replace("~", " ")
    t = re.sub(r"\s*,\s*(,\s*)+", ", ", t)
    t = re.sub(r"\s+([,.!?…])", r"\1", t)
    t = re.sub(r"^[\s,]+|[\s,]+$", "", t)
    t = re.sub(r"\s{2,}", " ", t)
    return t.strip()


if __name__ == "__main__":  # 빠른 확인용: python textnorm_ko.py "2026년 6월 10일 3개"
    import sys
    print(normalize(" ".join(sys.argv[1:]) or "오늘은 2026년 6월 10일, 사과 3개를 15,000원에 샀다."))
