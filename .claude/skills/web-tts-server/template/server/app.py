"""광포 보이스 서버 — 나만 쓰는 TTS API + 스튜디오 화면.

실행:  GWANGPO_TOKEN=<비밀값> python -m uvicorn app:app --host 127.0.0.1 --port 7788
       (run.sh / run.ps1 이 토큰을 만들어 주고 실행한다)

설계
- 사용자 PC 는 CPU 전용이라 작업은 큐 하나로 차례대로 돌린다(동시에 돌리면 둘 다 느려진다). 모델은 한 번 불러 두고 계속 쓴다(gwangpo_tts.Runner).
- 작업 상태는 작업 폴더의 job.json 에 있다. 서버가 꺼졌다 켜지면 끝나지 않은 작업을 다시 큐에 넣고,
  이미 만든 조각은 캐시에서 가져오므로 이어서 만든다.
- 진행률은 SSE(/api/jobs/{id}/events)로 화면에 바로 보낸다.
- 인증: 토큰 하나. 화면은 /api/login 으로 토큰을 보내 HttpOnly 쿠키를 받는다(오디오 태그·SSE 도 쿠키로 인증).
  기본 주소는 127.0.0.1 이라 내 PC 에서만 열린다. 밖에서 쓰려면 Tailscale 이나 Cloudflare Tunnel+Access 를 쓴다.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import queue
import shutil
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # vendored gwangpo_tts (content-tts-longform 에서 복사)
from gwangpo_tts import Runner, create_job, edit_chunk, estimate_seconds, load_lexicon, plan_chunks  # noqa: E402
from gwangpo_tts.engines import CHUNK_DEFAULTS, load_voice  # noqa: E402

DATA = Path(os.environ.get("GWANGPO_DATA", HERE.parent / "data")).resolve()
TOKEN = os.environ.get("GWANGPO_TOKEN", "")
ENGINE_OVERRIDE = os.environ.get("GWANGPO_ENGINE") or None     # 개발용: dummy
MAX_CHARS = int(os.environ.get("GWANGPO_MAX_CHARS", "2000000"))  # 사실상 무제한, 실수로 거대한 파일을 붙여 넣는 것만 막는다
STUDIO = Path(os.environ.get("GWANGPO_STUDIO", HERE.parent / "studio")).resolve()
COOKIE = "gwangpo_session"
OUT_FILES = {"final.mp3", "final.wav", "final.srt", "final.vtt", "chapters.txt", "timeline.json", "report.json"}

JOBS, CACHE, RECS = DATA / "jobs", DATA / "cache", DATA / "recordings"
VOICES = Path(os.environ.get("GWANGPO_VOICES", DATA / "voices")).resolve()  # content-voice-model 의 voices/ 를 가리켜도 된다
LEXICON = DATA / "lexicon.tsv"
for d in (JOBS, CACHE, VOICES, RECS):
    d.mkdir(parents=True, exist_ok=True)



@asynccontextmanager
async def lifespan(_app):
    if not TOKEN:
        print("[광포 보이스] 경고: GWANGPO_TOKEN 이 없습니다. 127.0.0.1 접속만 허용하지만, 프록시(Tailscale·cloudflared) 뒤에서는 "
              "모든 요청이 127.0.0.1 로 보이므로 반드시 토큰을 켜세요. run.sh / run.ps1 은 자동으로 켭니다.", file=sys.stderr)
    worker.loop = asyncio.get_running_loop()
    # 서버가 꺼질 때 하던 작업을 다시 큐에 넣는다(캐시 덕분에 이어서 한다)
    for jf in sorted(JOBS.glob("*/job.json")):
        try:
            j = json.loads(jf.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if j.get("status") in ("queued", "loading", "running", "assembling"):
            worker.submit(j["id"])
    yield


app = FastAPI(title="광포 보이스", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


# ---------------------------------------------------------------- 인증

def _authorized(req: Request) -> bool:
    if not TOKEN:
        return req.client is not None and req.client.host in ("127.0.0.1", "::1", "testclient")
    got = req.cookies.get(COOKIE) or req.headers.get("authorization", "").removeprefix("Bearer ").strip()
    return bool(got) and hmac.compare_digest(got, TOKEN)


@app.middleware("http")
async def guard(req: Request, call_next):
    p = req.url.path
    if p.startswith("/api/") and p not in ("/api/login", "/api/health") and not _authorized(req):
        return JSONResponse({"error": "로그인이 필요합니다"}, status_code=401)
    resp = await call_next(req)
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.post("/api/login")
def login(body: dict = Body(...)):
    tok = str(body.get("token", ""))
    if not TOKEN or not hmac.compare_digest(tok, TOKEN):
        time.sleep(1.0)  # 무차별 대입 늦추기
        raise HTTPException(401, "토큰이 맞지 않습니다")
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, TOKEN, httponly=True, samesite="strict", secure=bool(os.environ.get("GWANGPO_HTTPS")),
                 max_age=60 * 60 * 24 * 30)
    return r


@app.post("/api/logout")
def logout():
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE)
    return r


# ---------------------------------------------------------------- 작업 큐 (일꾼 하나)

class Worker:
    def __init__(self):
        self.q: "queue.Queue[tuple[str, set[int] | None]]" = queue.Queue()
        self.runner = Runner(CACHE)
        self.current: str | None = None
        self.cancel: set[str] = set()
        self.listeners: dict[str, list[asyncio.Queue]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True, name="gwangpo-worker").start()

    def submit(self, jid: str, only: set[int] | None = None) -> None:
        self.cancel.discard(jid)
        self.q.put((jid, only))
        self.emit(jid, {"type": "status", "status": "queued", "position": self.q.qsize()})

    def emit(self, jid: str, event: dict) -> None:
        loop = self.loop
        if not loop:
            return
        with self.lock:
            qs = list(self.listeners.get(jid, []))
        for q in qs:
            loop.call_soon_threadsafe(q.put_nowait, event)

    def _loop(self) -> None:
        while True:
            jid, only = self.q.get()
            d = JOBS / jid
            if not d.exists() or jid in self.cancel:
                continue
            self.current = jid
            try:
                self.runner.run(d, progress=lambda e, j=jid: self.emit(j, e),
                                should_cancel=lambda j=jid: j in self.cancel, only=only)
            except Exception as e:  # 오류는 job.json 에 남는다
                print(f"[worker] {jid}: {e}", file=sys.stderr)
            finally:
                self.current = None


worker = Worker()


# ---------------------------------------------------------------- 도우미

def _job_dir(jid: str) -> Path:
    if not jid or "/" in jid or "\\" in jid or jid.startswith("."):
        raise HTTPException(400, "잘못된 작업 id")
    d = JOBS / jid
    if not (d / "job.json").exists():
        raise HTTPException(404, "작업이 없습니다")
    return d


def _read(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _voice_path(vid: str) -> Path:
    p = VOICES / vid / "voice.json"
    if "/" in vid or "\\" in vid or not p.exists():
        raise HTTPException(404, f"목소리가 없습니다: {vid}")
    return p


def _job_view(d: Path, with_chunks: bool = False) -> dict:
    j = _read(d / "job.json")
    if j["id"] == worker.current:
        j["active"] = True
    if with_chunks:
        plan = _read(d / "plan.json")
        rep = {}
        if (d / "out" / "report.json").exists():
            rep = {c["index"]: c for c in _read(d / "out" / "report.json")["chunks"]}
        tl = {}
        if (d / "out" / "timeline.json").exists():
            tl = {t["index"]: t for t in _read(d / "out" / "timeline.json")}
        j["chunks"] = [{"index": c["index"], "text": c["text"], "tts_text": c["tts_text"], "heading": c.get("heading", False),
                        "ok": rep.get(c["index"], {}).get("ok"), "problems": rep.get(c["index"], {}).get("problems", []),
                        "heard": rep.get(c["index"], {}).get("heard"), "key": rep.get(c["index"], {}).get("key"),
                        "start": tl.get(c["index"], {}).get("start"), "end": tl.get(c["index"], {}).get("end")}
                       for c in plan["chunks"]]
    return j


# ---------------------------------------------------------------- API

@app.get("/api/health")
def health():
    gpu = None
    try:
        import torch
        gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:
        pass
    from gwangpo_tts.engines import cpu_threads
    return {"ok": True, "engine_override": ENGINE_OVERRIDE, "gpu": gpu, "cpu_threads": cpu_threads(), "queue": worker.q.qsize(),
            "current": worker.current, "auth": bool(TOKEN)}


@app.get("/api/voices")
def voices():
    out = []
    for p in sorted(VOICES.glob("*/voice.json")):
        try:
            v = load_voice(p)
        except ValueError:
            continue
        out.append({"id": p.parent.name, "name": v.get("name", p.parent.name), "engine": ENGINE_OVERRIDE or v.get("engine"),
                    "version": v.get("version", 1), "has_ref": bool(v.get("ref_audio"))})
    return out


@app.post("/api/plan")
def plan(body: dict = Body(...)):
    script = str(body.get("script", ""))
    if len(script) > MAX_CHARS:
        raise HTTPException(413, "대본이 너무 깁니다")
    t, m = CHUNK_DEFAULTS.get(ENGINE_OVERRIDE or "qwen3", (120, 200))
    if body.get("voice"):
        v = load_voice(_voice_path(body["voice"]))
        t, m = CHUNK_DEFAULTS.get(ENGINE_OVERRIDE or v.get("engine"), (t, m))
        t, m = int(v.get("target_chars", t)), int(v.get("max_chars", m))
    s = body.get("settings") or {}
    chunks, lead = plan_chunks(script, target_chars=t, max_chars=m, pauses=s.get("pauses"),
                               lexicon=load_lexicon(LEXICON), spell_acronyms=bool(s.get("spell_acronyms")))
    return {"chunks": [c.to_dict() for c in chunks], "lead_ms": lead,
            "estimated_seconds": round(estimate_seconds(chunks, lead), 1), "chars": len(script)}


@app.post("/api/jobs")
def new_job(body: dict = Body(...)):
    script = str(body.get("script", ""))
    if not script.strip():
        raise HTTPException(400, "대본이 비어 있습니다")
    if len(script) > MAX_CHARS:
        raise HTTPException(413, "대본이 너무 깁니다")
    allowed = {"qa", "lufs", "formats", "pauses", "seed", "srt_max_chars", "spell_acronyms", "target_chars", "max_chars"}
    settings = {k: v for k, v in (body.get("settings") or {}).items() if k in allowed}
    try:
        d = create_job(JOBS, script, _voice_path(str(body.get("voice", ""))), settings=settings,
                       title=body.get("title"), lexicon_path=LEXICON, engine_override=ENGINE_OVERRIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    worker.submit(d.name)
    return _job_view(d)


@app.get("/api/jobs")
def list_jobs(limit: int = 100):
    items = []
    for jf in sorted(JOBS.glob("*/job.json"), reverse=True)[:limit]:
        try:
            j = json.loads(jf.read_text(encoding="utf-8"))
        except ValueError:
            continue
        items.append({k: j.get(k) for k in ("id", "title", "created", "status", "progress", "voice_id",
                                             "estimated_seconds", "chars", "error")} |
                     {"duration": (j.get("outputs") or {}).get("duration")})
    return items


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    return _job_view(_job_dir(jid), with_chunks=True)


@app.get("/api/jobs/{jid}/script")
def get_script(jid: str):
    return {"script": (_job_dir(jid) / "script.txt").read_text(encoding="utf-8")}


@app.get("/api/jobs/{jid}/events")
async def events(jid: str, request: Request):
    d = _job_dir(jid)
    q: asyncio.Queue = asyncio.Queue()
    with worker.lock:
        worker.listeners.setdefault(jid, []).append(q)

    async def gen():
        try:
            snap = _job_view(d)
            yield f"data: {json.dumps({'type': 'snapshot', 'job': snap}, ensure_ascii=False)}\n\n"
            if snap["status"] in ("done", "error", "cancelled") and not snap.get("active"):
                return
            while True:
                if await request.is_disconnected():
                    break
                try:
                    e = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n"
                    if e.get("type") in ("done", "error") or e.get("status") == "cancelled":
                        break
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            with worker.lock:
                worker.listeners.get(jid, []).remove(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/jobs/{jid}/cancel")
def cancel(jid: str):
    _job_dir(jid)
    worker.cancel.add(jid)
    return {"ok": True}


@app.post("/api/jobs/{jid}/resume")
def resume(jid: str):
    _job_dir(jid)
    worker.submit(jid)
    return {"ok": True}


@app.post("/api/jobs/{jid}/chunks/{index}/regen")
def regen(jid: str, index: int, body: dict = Body(default={})):
    d = _job_dir(jid)
    n = len(_read(d / "plan.json")["chunks"])
    if not 0 <= index < n:
        raise HTTPException(404, "조각이 없습니다")
    c = edit_chunk(d, index, text=body.get("text"), reroll=body.get("reroll", True))
    worker.submit(jid, only={index})
    return {"ok": True, "chunk": c}


@app.get("/api/jobs/{jid}/chunks/{index}/audio")
def chunk_audio(jid: str, index: int):
    d = _job_dir(jid)
    rep = d / "out" / "report.json"
    key = None
    if rep.exists():
        key = next((c["key"] for c in _read(rep)["chunks"] if c["index"] == index), None)
    if not key:
        raise HTTPException(404, "아직 만들어지지 않았습니다")
    f = CACHE / key[:2] / f"{key}.wav"
    if not f.exists():
        raise HTTPException(404, "캐시에 없습니다")
    return FileResponse(f, media_type="audio/wav")


@app.get("/api/cache/{key}.wav")
def cache_audio(key: str):
    """생성 중 진행 이벤트(chunk_done.key)로 받은 조각을 바로 들어 볼 때."""
    if not key.isalnum():
        raise HTTPException(400, "잘못된 키")
    f = CACHE / key[:2] / f"{key}.wav"
    if not f.exists():
        raise HTTPException(404, "없습니다")
    return FileResponse(f, media_type="audio/wav")


@app.get("/api/jobs/{jid}/files/{name}")
def job_file(jid: str, name: str, download: bool = False):
    if name not in OUT_FILES:
        raise HTTPException(404, "없는 파일")
    d = _job_dir(jid)
    f = d / "out" / name
    if not f.exists():
        raise HTTPException(404, "아직 없습니다")
    title = _read(d / "job.json").get("title") or jid
    safe = "".join(ch for ch in title if ch.isalnum() or ch in " -_")[:40].strip() or jid
    return FileResponse(f, filename=f"{safe}{f.suffix}" if download else None)


@app.delete("/api/jobs/{jid}")
def delete_job(jid: str):
    d = _job_dir(jid)
    if worker.current == jid:
        raise HTTPException(409, "생성 중인 작업은 먼저 취소하세요")
    shutil.rmtree(d)
    return {"ok": True}


@app.get("/api/lexicon")
def get_lexicon():
    return {"entries": [{"word": k, "reading": v} for k, v in load_lexicon(LEXICON).items()]}


@app.put("/api/lexicon")
def put_lexicon(body: dict = Body(...)):
    rows = [(str(e.get("word", "")).strip(), str(e.get("reading", "")).strip()) for e in body.get("entries", [])]
    rows = [(w, r) for w, r in rows if w and "\t" not in w and "\n" not in w and "\n" not in r]
    LEXICON.write_text("# 단어<TAB>읽기 (광포 보이스 화면에서 편집)\n" + "".join(f"{w}\t{r}\n" for w, r in rows), encoding="utf-8")
    return {"ok": True, "count": len(rows)}


@app.post("/api/normalize")
def normalize_preview(body: dict = Body(...)):
    from gwangpo_tts import normalize
    return {"text": normalize(str(body.get("text", ""))[:5000], load_lexicon(LEXICON))}


@app.get("/api/recording-script")
def recording_script():
    p = DATA / "recording-script-ko.md"
    if not p.exists():
        return {"sentences": []}
    import re
    sents = []
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*\d+[.)]\s+(.*)$", line)
        if m:
            sents.append(m.group(1).strip())
    return {"sentences": sents}


@app.post("/api/recordings")
async def upload_recording(file: UploadFile = File(...), text: str = Form(""), session: str = Form("web")):
    """녹음 화면에서 문장 하나씩 올린다. 같은 이름 .txt 에 문장을 남겨 content-voice-dataset 이 그대로 쓴다."""
    import re
    sess = re.sub(r"[^0-9A-Za-z_-]", "", session)[:40] or "web"
    d = RECS / sess
    d.mkdir(parents=True, exist_ok=True)
    ext = {"audio/webm": ".webm", "audio/ogg": ".ogg", "audio/wav": ".wav", "audio/mp4": ".m4a",
           "audio/x-wav": ".wav", "audio/mpeg": ".mp3"}.get((file.content_type or "").split(";")[0], ".webm")
    n = len(list(d.glob("rec_*"))) // 2 + 1
    while (d / f"rec_{n:04d}{ext}").exists():
        n += 1
    data = await file.read()
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(413, "파일이 너무 큽니다")
    (d / f"rec_{n:04d}{ext}").write_bytes(data)
    (d / f"rec_{n:04d}.txt").write_text(text.strip(), encoding="utf-8")
    return {"ok": True, "file": f"{sess}/rec_{n:04d}{ext}", "count": len(list(d.glob("rec_*.txt")))}


@app.get("/api/recordings")
def list_recordings():
    out = []
    for d in sorted(p for p in RECS.iterdir() if p.is_dir()):
        out.append({"session": d.name, "count": len(list(d.glob("rec_*.txt")))})
    return out


# ---------------------------------------------------------------- 화면

if STUDIO.exists():
    app.mount("/", StaticFiles(directory=str(STUDIO), html=True), name="studio")
