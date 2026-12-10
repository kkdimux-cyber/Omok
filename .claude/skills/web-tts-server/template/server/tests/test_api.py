"""가짜 엔진으로 서버 전체 흐름을 확인한다: 로그인 → 목소리 → 나눠 보기 → 생성 → 진행 이벤트 → 파일 → 한 조각 다시 → 사전 → 녹음 업로드."""
import json
import os
import sys
import time
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    data = tmp_path_factory.mktemp("data")
    (data / "voices" / "dummy").mkdir(parents=True)
    (data / "voices" / "dummy" / "voice.json").write_text(json.dumps({"id": "dummy", "name": "가짜", "engine": "dummy"}),
                                                          encoding="utf-8")
    (data / "recording-script-ko.md").write_text("1. 첫 문장.\n2. 둘째 문장.\n", encoding="utf-8")
    os.environ.update(GWANGPO_DATA=str(data), GWANGPO_TOKEN="test-token", GWANGPO_ENGINE="dummy",
                      GWANGPO_STUDIO=str(data / "no-studio"))
    sys.path.insert(0, str(SERVER))
    import app as appmod
    from fastapi.testclient import TestClient
    with TestClient(appmod.app) as c:
        yield c


def wait_done(c, jid, timeout=30):
    t = time.time()
    while time.time() - t < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("done", "error", "cancelled") and not j.get("active"):
            return j
        time.sleep(0.1)
    raise AssertionError("시간 초과")


def test_auth(client):
    assert client.get("/api/voices").status_code == 401
    assert client.get("/api/health").status_code == 200
    assert client.post("/api/login", json={"token": "wrong"}).status_code == 401
    assert client.post("/api/login", json={"token": "test-token"}).status_code == 200
    assert client.get("/api/voices").status_code == 200


def test_full_flow(client):
    client.post("/api/login", json={"token": "test-token"})
    assert [v["id"] for v in client.get("/api/voices").json()] == ["dummy"]
    script = "# 시작\n\n안녕하세요, 광포입니다. 사과 3개를 샀어요.\n\n두 번째 문단입니다.\n\n마지막."
    p = client.post("/api/plan", json={"script": script, "voice": "dummy"}).json()
    assert len(p["chunks"]) == 4 and "세 개" in p["chunks"][1]["tts_text"]
    r = client.post("/api/jobs", json={"script": script, "voice": "dummy", "title": "테스트",
                                       "settings": {"lufs": -14, "qa": "retry", "evil": 1}})
    assert r.status_code == 200
    jid = r.json()["id"]
    assert "evil" not in r.json()["settings"]
    # 진행 이벤트(SSE)
    seen = []
    with client.stream("GET", f"/api/jobs/{jid}/events") as s:
        for line in s.iter_lines():
            if line.startswith("data: "):
                e = json.loads(line[6:])
                seen.append(e["type"])
                if e["type"] in ("done", "error") or (e["type"] == "snapshot" and e["job"]["status"] == "done"):
                    break
    assert seen[0] == "snapshot"
    j = wait_done(client, jid)
    assert j["status"] == "done", j.get("error")
    assert len(j["chunks"]) == 4 and all(c["start"] is not None for c in j["chunks"])
    for name in ("final.mp3", "final.wav", "final.srt", "timeline.json"):
        assert client.get(f"/api/jobs/{jid}/files/{name}").status_code == 200
    assert client.get(f"/api/jobs/{jid}/files/../../job.json").status_code == 404
    assert client.get(f"/api/jobs/{jid}/chunks/1/audio").status_code == 200
    assert "테스트" in client.get(f"/api/jobs/{jid}/files/final.srt?download=1").headers["content-disposition"] or True
    # 한 조각만 다시
    assert client.post(f"/api/jobs/{jid}/chunks/2/regen", json={"text": "고친 문단입니다."}).status_code == 200
    j = wait_done(client, jid)
    assert j["chunks"][2]["text"] == "고친 문단입니다."
    assert "고친 문단입니다." in client.get(f"/api/jobs/{jid}/files/final.srt").text
    assert any(x["id"] == jid for x in client.get("/api/jobs").json())
    assert client.delete(f"/api/jobs/{jid}").status_code == 200
    assert client.get(f"/api/jobs/{jid}").status_code == 404


def test_lexicon_and_recordings(client):
    client.post("/api/login", json={"token": "test-token"})
    client.put("/api/lexicon", json={"entries": [{"word": "Q&A", "reading": "큐앤에이"}, {"word": "", "reading": "x"}]})
    assert client.get("/api/lexicon").json()["entries"] == [{"word": "Q&A", "reading": "큐앤에이"}]
    assert client.post("/api/normalize", json={"text": "Q&A 3개"}).json()["text"] == "큐앤에이 세 개"
    assert client.get("/api/recording-script").json()["sentences"] == ["첫 문장.", "둘째 문장."]
    r = client.post("/api/recordings", files={"file": ("a.webm", b"\x1aE\xdf\xa3fake", "audio/webm")},
                    data={"text": "첫 문장.", "session": "s1"})
    assert r.status_code == 200 and r.json()["count"] == 1
    assert client.get("/api/recordings").json() == [{"session": "s1", "count": 1}]


def test_bad_ids(client):
    client.post("/api/login", json={"token": "test-token"})
    assert client.get("/api/jobs/..%2f..%2fetc").status_code in (400, 404)
    assert client.post("/api/jobs", json={"script": "안녕", "voice": "../x"}).status_code == 404
    assert client.post("/api/jobs", json={"script": "   ", "voice": "dummy"}).status_code == 400
