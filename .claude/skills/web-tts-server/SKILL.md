---
name: web-tts-server
description: "[웹] 광포 보이스 서버(FastAPI) 만들기·실행·고치기. 나만 쓰는 TTS 웹의 백엔드: 길이 제한 없는 대본을 작업 큐로 받아 CPU로 차례로 생성하고, 진행률을 실시간(SSE)으로 보내고, 끊기면 이어서 하고, 한 조각만 다시 만들고, MP3·WAV·자막을 내려주고, 발음 사전·녹음 업로드를 받는다. 토큰 로그인으로 나만 쓰게 잠그고, 밖에서는 Tailscale·Cloudflare Access 뒤에서만 연다. '광포 보이스 웹 만들어줘', 'TTS 서버', '폰에서도 쓰고 싶어', '서버 실행이 안 돼', '원격 접속', 'TTS API' 같은 요청이면 사용자가 스킬 이름을 말하지 않아도 바로 이 스킬을 쓴다."
---

# 광포 보이스 · 서버 (웹 제작용)

**분류: 웹 제작용.** 사이트(서버) 코드를 만들고 고친다. 목소리 모델·음성 같은 콘텐츠 원본은 만들지 않는다(그건 `content-` 스킬).

파이프라인: `content-voice-dataset` → `content-voice-model` → `content-tts-longform`(엔진) → **이 스킬(서버)** → `web-voice-studio`(화면)

## 구조와 이유

| 결정 | 이유 |
|---|---|
| 서버가 `content-tts-longform` 의 `gwangpo_tts` 를 **복사해서**(vendored) 쓴다 | 서버 프로젝트가 스킬 폴더 위치에 묶이지 않는다. 엔진을 고치면 스킬에서 고치고 `--update` 로 다시 복사 |
| 작업 큐 하나 + 일꾼 스레드 하나 | 사용자 PC는 CPU 전용이다. 동시에 돌리면 코어를 나눠 쓰느라 둘 다 느려진다. 모델은 한 번 불러 두고 계속 쓴다 |
| 상태를 파일(job.json)에 둔다 | DB가 필요 없고, 서버가 꺼졌다 켜지면 끝나지 않은 작업을 다시 큐에 넣는다. 만든 조각은 캐시에 있으니 이어서 한다 |
| 진행률은 SSE | 몇 시간짜리 작업도 화면이 조각 단위로 바로 갱신된다. 폴링보다 단순하다 |
| 토큰 하나 + HttpOnly 쿠키 | 사용자는 한 명. `<audio>` 와 SSE 는 헤더를 못 붙이니 쿠키로 인증한다. SameSite=Strict |
| 기본 주소 127.0.0.1 | 내 PC 밖에서는 열리지 않는다. 밖에서는 `references/remote-access.md` 대로 Tailscale 또는 Cloudflare Access 뒤에서만 |

(GitHub 상위 프로젝트 VoiceStudio 의 "로컬 API + API 키 + 작업 큐" 구조와 Chatterbox-TTS-Server 의 장문 분할 서버 구조를 참고했다.)

## 어디에 만드나 — 먼저 확인

이 Omok 저장소는 `main` 에 들어가면 Cloudflare Pages·GitHub Pages 로 **공개 배포**된다. 광포 보이스는 여기에 넣지 않는다.
사용자에게 프로젝트 위치를 묻는다. 권장: 사용자 PC의 별도 폴더(예: `~/gwangpo-voice`), 버전 관리가 필요하면 **비공개** 저장소.
새 GitHub 저장소는 사용자가 원할 때만 만든다. 어떤 경우에도 `data/`(목소리·녹음·생성물·토큰)는 커밋하지 않는다(`.gitignore` 에 들어 있다).

## 만들기

스킬 폴더를 `$SKILL` 이라고 하자.

```bash
python "$SKILL/scripts/scaffold.py" --dest ~/gwangpo-voice          # server/, data/, run.sh, run.ps1, .gitignore, README.md
python <web-voice-studio>/scripts/install_studio.py --dest ~/gwangpo-voice   # 화면
```

- 목소리: `content-voice-model` 이 만든 `voices/<id>/` 를 `data/voices/` 로 옮기거나, 실행할 때 `GWANGPO_VOICES=<voices 폴더>`.
- 엔진·서버 의존성은 엔진 가상환경 하나에: `pip install -r server/requirements.txt`.
- 실행: `./run.sh` (Windows `.\run.ps1`). 처음 실행 때 `data/.token` 에 토큰을 만든다. 주소 http://127.0.0.1:7788.
- 엔진 없이 화면·서버만 시험: `GWANGPO_ENGINE=dummy ./run.sh` (모든 목소리가 가짜 엔진으로 동작).
- CPU PC: 기본 엔진은 MOSS-TTS-Nano(`mossnano`). 서버를 MOSS 를 설치한 가상환경에서 실행하고, voice.json 의 `repo_dir` 또는 `MOSS_TTS_NANO_DIR` 를 맞춘다.
  qwen3cpp 를 쓰면 qwentts.cpp 의 `tts-server` 를 먼저 띄워 둔다. 긴 작업 중 PC가 잠자기로 들어가지 않게 전원 설정을 안내한다.
- 엔진 코드 갱신(데이터는 그대로): `python "$SKILL/scripts/scaffold.py" --dest ~/gwangpo-voice --update`.

## 환경 변수

| 이름 | 기본 | 뜻 |
|---|---|---|
| `GWANGPO_TOKEN` | run 스크립트가 `data/.token` 에서 읽음 | 로그인 토큰. 비우면 127.0.0.1 접속만 허용 — 프록시(Tailscale·cloudflared) 뒤에서는 모두 127.0.0.1 로 보이니 **반드시 켠다** |
| `GWANGPO_DATA` | `<프로젝트>/data` | jobs/, cache/, recordings/, lexicon.tsv |
| `GWANGPO_VOICES` | `$GWANGPO_DATA/voices` | `<id>/voice.json` 폴더들 |
| `GWANGPO_STUDIO` | `<프로젝트>/studio` | 화면 정적 파일 |
| `GWANGPO_ENGINE` | 없음 | `dummy` 면 가짜 엔진으로 강제 |
| `GWANGPO_HOST` / `GWANGPO_PORT` | 127.0.0.1 / 7788 | 0.0.0.0 으로 바꾸지 않는다(밖에서 쓰려면 remote-access.md) |
| `GWANGPO_HTTPS` | 없음 | HTTPS 뒤에서 돌 때 1 → 쿠키에 Secure |
| `GWANGPO_MAX_CHARS` | 2,000,000 | 실수로 거대한 파일을 붙여 넣는 것만 막는 상한 |
| `GWANGPO_THREADS` | 논리 코어 수 | 엔진·받아쓰기가 쓰는 CPU 스레드. PC로 다른 일을 같이 하면 줄인다 |
| `MOSS_TTS_NANO_DIR` | 없음 | MOSS-TTS-Nano 저장소 폴더(voice.json `repo_dir` 가 없을 때) |

## API (모두 `/api/login` 후 쿠키, 또는 `Authorization: Bearer <토큰>`)

| 메서드 · 경로 | 하는 일 |
|---|---|
| `POST /api/login` `{token}` · `POST /api/logout` | 로그인 쿠키 |
| `GET /api/health` | 장치(GPU 이름 또는 CPU 스레드 수), 큐 길이, 지금 작업 (로그인 불필요) |
| `GET /api/voices` | 목소리 목록 |
| `POST /api/plan` `{script, voice, settings}` | 생성 없이 조각·읽는 법·예상 길이 |
| `POST /api/jobs` `{script, voice, title, settings}` | 작업 만들기 → 큐 |
| `GET /api/jobs` · `GET /api/jobs/{id}` · `GET /api/jobs/{id}/script` | 기록, 상세(조각별 상태·시간), 원본 대본 |
| `GET /api/jobs/{id}/events` | SSE: snapshot, status, chunk_start, chunk_done{key}, warning, done, error |
| `POST /api/jobs/{id}/cancel` · `/resume` | 취소(만든 조각은 남음) · 이어서 |
| `POST /api/jobs/{id}/chunks/{i}/regen` `{text?, reroll?}` | 한 조각만 다시 만들고 다시 잇기 |
| `GET /api/jobs/{id}/chunks/{i}/audio` · `GET /api/cache/{key}.wav` | 조각 듣기 |
| `GET /api/jobs/{id}/files/{final.mp3·final.wav·final.srt·final.vtt·chapters.txt·timeline.json·report.json}` | 결과물 (`?download=1` 이면 제목으로 내려받기) |
| `DELETE /api/jobs/{id}` | 작업 삭제 |
| `GET·PUT /api/lexicon` · `POST /api/normalize` | 발음 사전, 읽는 법 시험 |
| `GET /api/recording-script` · `POST·GET /api/recordings` | 녹음 대본, 문장별 녹음 업로드(`rec_0001.webm` + `.txt`) |

settings 로 받는 키는 화이트리스트(`qa, lufs, formats, pauses, seed, srt_max_chars, spell_acronyms, target_chars, max_chars`)뿐이다.

## 고칠 때 지킬 것

- 일꾼은 하나. uvicorn `--workers 1` 을 유지한다(여러 프로세스면 큐가 나뉘고 모델을 여러 번 불러 메모리를 낭비한다).
- 경로에 들어가는 id·파일 이름은 검사한다(`..`, `/` 거부, 결과 파일은 화이트리스트). 새 엔드포인트도 같은 방식으로.
- 생성 로직(정규화·조각·검사·잇기)은 서버에서 고치지 말고 `content-tts-longform` 에서 고친 뒤 `--update`.
- 바꾼 뒤에는 `cd server && python -m pytest -q tests` (가짜 엔진, 로그인·생성·SSE·재생성·사전·녹음·경로 공격 확인),
  화면까지 바뀌었으면 `web-voice-studio` 의 smoke_test.mjs.

## 배포·공유

이 서버는 사용자 PC에서 돈다. Cloudflare Pages·GitHub Pages 에 올리는 대상이 아니다.
이 저장소에서 코드를 고쳤다면 저장소 규칙(CLAUDE.md)대로 작업 브랜치 커밋·푸시와 PR 초안까지만 하고, `main` 합치기는 사용자가 "배포해"라고 할 때만.

## 검증 상태

`template/server/tests/test_api.py` 4개 통과(가짜 엔진). 실제 엔진(CPU: mossnano)과 함께 돌리는 것은 사용자 PC에서
`content-voice-model` 의 "첫 실행 점검" 후 `./run.sh` 로 확인한다.
