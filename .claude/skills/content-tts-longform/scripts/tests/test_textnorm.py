import pytest

from gwangpo_tts.textnorm_ko import native, normalize, sino

CASES = [
    ("사과 3개", "사과 세 개"),
    ("20살", "스무 살"),
    ("21명", "스물한 명"),
    ("150명", "백오십 명"),
    ("6월 10일", "유월 십 일"),
    ("10월", "시월"),
    ("오후 3시 30분", "오후 세 시 삼십 분"),
    ("15시", "십오 시"),
    ("2시간", "두 시간"),
    ("3개월", "삼 개월"),
    ("1번째", "첫 번째"),
    ("3번 출구", "삼 번 출구"),
    ("3번 했다", "세 번 했다"),
    ("30대", "삼십 대"),
    ("차 3대", "차 세 대"),
    ("15,000원", "만 오천 원"),
    ("3만 원", "삼만 원"),
    ("₩9,900", "구천구백 원"),
    ("50%", "오십 퍼센트"),
    ("3.14", "삼 점 일사"),
    ("-5도", "마이너스 오 도"),
    ("12km", "십이 킬로미터"),
    ("010-1234-5678", "공일공 일이삼사 오육칠팔"),
    ("2026.12.10", "이천이십육 년 십이월 십 일"),
    ("14:05", "십사 시 오 분"),
    ("3:2로", "삼 대 이로"),
    ("1/2", "이 분의 일"),
    ("3~5개", "세 개에서 다섯 개"),
    ("007", "공공칠"),
    ("안녕~ 😀", "안녕"),
]


@pytest.mark.parametrize("src,want", CASES)
def test_normalize(src, want):
    assert normalize(src) == want


def test_sino_big():
    assert sino(10000) == "만"
    assert sino(100000000) == "일억"
    assert sino(1234567) == "백이십삼만 사천오백육십칠"
    assert sino(0) == "영"


def test_native():
    assert native(1) == "한" and native(4) == "네" and native(99) == "아흔아홉"
    assert native(2, attributive=False) == "둘"


def test_lexicon_runs_before_numbers():
    assert normalize("3D 영상과 Q&A", {"3D": "쓰리디", "Q&A": "큐앤에이"}) == "쓰리디 영상과 큐앤에이"
