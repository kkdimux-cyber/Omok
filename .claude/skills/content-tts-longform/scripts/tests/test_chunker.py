from gwangpo_tts.chunker import plan_chunks


def test_paragraph_section_heading_comment_pause():
    script = "# 제목\n\n첫 문장입니다. 둘째 문장이에요.\n\n// 메모\n셋째 문장. [쉼 2] 넷째 문장.\n---\n끝."
    chunks, lead = plan_chunks(script, target_chars=120)
    texts = [c.text for c in chunks]
    assert texts[0] == "제목" and chunks[0].heading
    assert "메모" not in " ".join(texts)
    assert texts[1] == "첫 문장입니다. 둘째 문장이에요."
    assert chunks[1].pause_after_ms == 700           # 문단
    assert texts[2] == "셋째 문장." and chunks[2].pause_after_ms == 2000  # [쉼 2]
    assert chunks[3].pause_after_ms == 1500          # --- 장면
    assert chunks[-1].pause_after_ms == 0
    assert lead == 0


def test_long_sentence_is_split_under_max():
    s = "이 문장은 아주 길어서, " * 30 + "끝납니다."
    chunks, _ = plan_chunks(s, target_chars=50, max_chars=80)
    assert len(chunks) > 3
    assert all(len(c.text) <= 80 for c in chunks)
    assert "".join(c.text.replace(" ", "") for c in chunks) == s.replace(" ", "")


def test_no_split_inside_decimal():
    chunks, _ = plan_chunks("원주율은 3.14입니다. 맞아요.", target_chars=5)
    assert chunks[0].text == "원주율은 3.14입니다."


def test_unlimited_length_plan_is_linear():
    para = "광포 보이스는 길이에 상관없이 대본을 끝까지 읽어 줍니다. " * 5
    script = "\n\n".join([para] * 2000)   # 약 30만 자
    chunks, _ = plan_chunks(script)
    assert len(chunks) >= 2000
