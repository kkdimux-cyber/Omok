---
name: content-tts-longform
description: "[콘텐츠] 광포 보이스 대본 → 내 목소리 음성. 길이 제한 없는 대본(한 줄~몇 시간)을 끝까지 읽어 MP3·WAV·자막(SRT/VTT)·유튜브 챕터로 만든다. GPU 없는 CPU PC에서 동작하고, 조각마다 저장해 끊기면 이어서 하고, 받아쓰기로 말 반복·누락을 잡아 다시 만들고, 이어 붙여 음량을 맞추고, 한국어 숫자 읽기(3개→세 개, 6월→유월)와 발음 사전을 처리한다. '이 대본 내 목소리로 읽어줘', '나레이션/내레이션 만들어줘', '쇼츠 음성', '오디오북', '이 문장만 다시 만들어줘', '자막도 같이', '끊긴 거 이어서', 'TTS', 'text to speech' 같은 요청이면 사용자가 스킬 이름을 말하지 않아도 바로 이 스킬을 쓴다. 사이트 코드는 건드리지 않는다."
---

# 광포 보이스 · 대본 → 음성 (콘텐츠용)

**분류: 콘텐츠용.** 음성·자막 파일을 만든다. 사이트 코드 수정, 커밋·푸시·배포는 하지 않는다.
웹 화면·서버에서 이 엔진을 쓰는 일은 `web-tts-server` · `web-voice-studio` 스킬이 한다.

광포 보이스 파이프라인에서의 위치:
`content-voice-dataset`(녹음 정리) → `content-voice-model`(voice.json) → **이 스킬(대본 → 음성)** → `web-tts-server` → `web-voice-studio`

## 왜 이렇게 만드나

긴 대본을 TTS 모델에 통째로 넣으면 중간에 말이 꼬이거나, 메모리가 터지거나, 한 군데 틀려도 전체를 다시 만들어야 한다.
그래서 대본을 문장 단위 조각으로 나눠 하나씩 만들고, 조각마다 검사하고, 디스크에 이어 쓴다.
이 방식이면 대본 길이가 늘어도 메모리 사용량은 그대로고, 실패한 조각만 다시 만들면 된다.
(Chatterbox-TTS-Server·ebook2audiobook 같은 GitHub 상위 장문 TTS 도구들의 공통 구조를 따랐다.)

| 단계 | 하는 일 | 파일 |
|---|---|---|
| 정규화 | 숫자·날짜·단위·기호를 읽는 그대로 한글로, 발음 사전 적용 | `gwangpo_tts/textnorm_ko.py` |
| 조각 나누기 | 문단·장면 경계 유지, 짧은 문장은 묶고 긴 문장은 쉼표·접속어에서 자름 | `gwangpo_tts/chunker.py` |
| 생성 | 엔진 어댑터(CPU: mossnano / qwen3cpp / gptsovits, GPU: qwen3 / voxcpm, 시험: dummy), 고정 시드 | `gwangpo_tts/engines.py` |
| 검사·재시도 | 길이 이상·받아쓰기 불일치면 시드 바꿔 재생성, 가장 나은 것 채택 | `gwangpo_tts/qa.py` |
| 캐시 | 문장+목소리+시드가 같으면 다시 만들지 않음 → 한 줄 고치면 그 줄만 새로 | `gwangpo_tts/pipeline.py` |
| 잇기 | 무음 정리, 조각별 음량 맞춤, 쉼 삽입, ffmpeg loudnorm, 자막·챕터 | `gwangpo_tts/assemble.py` |

## 준비

스킬 폴더(이 파일이 있는 곳)를 `$SKILL` 이라고 하자. 엔진을 설치한 가상환경에서 실행한다.
**사용자 PC는 GPU가 없는 CPU 전용이다.** 엔진은 `content-voice-model` 이 만든 voice.json 이 정한다(기본 `mossnano`).

```bash
pip install -r "$SKILL/scripts/requirements.txt"   # numpy, soundfile, faster-whisper
ffmpeg -version                                     # 없으면 설치 (음량 보정·MP3에 필요)
```

- 목소리 설정 `voice.json` 이 있어야 한다. 없으면 먼저 `content-voice-model` 스킬로 만든다.
- 엔진 없이 화면·서버·자막만 시험할 때는 `--engine dummy` (삐- 소리 가짜 엔진)로 전 과정을 돌릴 수 있다.

### CPU에서 쓰는 요령

- 생성 시간 ≈ 음성 길이 × RTF(`content-voice-model` 의 `--test` 가 알려 준다). 생성 전에 `plan` 의 예상 길이와 RTF로 걸리는 시간을 사용자에게 먼저 알린다.
- 긴 대본은 걸어 두고 다른 일을 하거나 밤에 돌린다. 절전 모드로 들어가면 멈추니 전원 설정에서 잠자기를 끄게 한다. 멈춰도 `resume` 로 이어서 한다.
- 스레드는 기본으로 모든 논리 코어를 쓴다. PC로 다른 일을 같이 하려면 `GWANGPO_THREADS=4` 처럼 줄인다.
- 받아쓰기 검사는 CPU에서 `small` 모델(int8)을 쓴다. 더 빠르게: `--asr-model base`. 받아쓰기 없이 길이 검사만 하려면 faster-whisper 를 설치하지 않고 `--qa auto` 로 둔다. 검사를 모두 끄려면 `--qa off`.
- 대본을 고쳐 다시 만들면 바뀐 문장만 새로 만든다. CPU에서는 이 캐시가 가장 큰 시간 절약이다.

## 작업 순서

1. **나눠 보기(생성 전 확인).** 모델 없이 바로 끝난다. 숫자·영어가 어떻게 읽히는지 사용자에게 보여 준다.
   ```bash
   python "$SKILL/scripts/gwangpo.py" plan --script 대본.txt --lexicon lexicon.tsv
   ```
   이상하게 읽히는 단어는 발음 사전(`lexicon.tsv`, `단어<TAB>읽기`)에 넣는다. 예시: `scripts/examples/lexicon.tsv`.
   영어 단어는 모델이 대부분 잘 읽으므로 틀린 것만 사전에 넣는다.

2. **생성.**
   ```bash
   python "$SKILL/scripts/gwangpo.py" synth --script 대본.txt --voice voices/gwangpo/voice.json \
       --out work --lexicon lexicon.tsv --lufs -14      # 유튜브 -14, 내레이션·팟캐스트 -16(기본)
   ```
   진행률이 조각 단위로 찍힌다. 끊기면 `resume --job work/jobs/<id>` 로 이어서 한다(만든 조각은 캐시에 남아 있다).

3. **검사 결과 확인.** `work/jobs/<id>/out/report.json` 의 `flagged` 에 든 조각은 재시도 후에도 의심스러운 것이다.
   해당 조각의 `heard`(받아쓴 내용)와 원문을 사용자에게 보여 주고, 필요하면 다시 만든다:
   ```bash
   python "$SKILL/scripts/gwangpo.py" regen --job work/jobs/<id> --chunk 12                 # 다른 버전으로
   python "$SKILL/scripts/gwangpo.py" regen --job work/jobs/<id> --chunk 12 --text "고친 문장"  # 문장 수정
   ```
   regen 은 그 조각만 새로 만들고 전체를 다시 잇는다(나머지는 캐시).

4. **결과물 전달.** `out/` 폴더 경로와 길이, 음량 보정 여부, 의심 조각 수를 알린다. 사이트에 넣는 일은 하지 않는다.

## 대본 문법

| 쓰는 법 | 뜻 |
|---|---|
| 빈 줄 | 문단 구분 (0.7초 쉼) |
| `---` / `***` | 장면 구분 (1.5초 쉼) |
| `# 제목` | 읽고 1.5초 쉼, `chapters.txt` 에 유튜브 챕터로 기록 |
| `// 메모` | 읽지 않음 |
| `[쉼 2]` `[쉼 1.5초]` `[pause 2]` | 그 자리에 그만큼 쉼 |
| 줄바꿈 | 문장 경계 |

자막에는 원문(숫자 그대로)이 들어가고, 모델에는 정규화한 문장이 들어간다.

## 설정 (synth 옵션 · 서버에서는 settings)

| 옵션 | 기본 | 설명 |
|---|---|---|
| `--qa` | `auto` | `off` 검사 안 함 / `check` 표시만 / `retry` 재시도 / `auto` 받아쓰기 있으면 받아쓰기+길이, 없으면 길이만 보고 재시도 |
| `cer_threshold` | 0.2 | 받아쓰기 글자 오류율이 이보다 크면 재시도 |
| `max_retries` | 2 | 조각당 추가 시도 횟수 |
| `--lufs` | -16 | 최종 음량. 유튜브 -14, 내레이션 -16 |
| `--formats` | `mp3,wav` | 결과 형식 |
| `--target-chars` / `--max-chars` | 엔진별 | 조각을 묶는 목표 길이 / 한 조각 최대 길이. 말이 꼬이면 줄인다 |
| `--seed` | 1234 | 같은 시드면 같은 결과(캐시 키에 들어감) |
| `--srt-max-chars` | 40 | 자막 한 줄 최대 글자. 쇼츠는 16~20 |

## 결과물 (`work/jobs/<id>/out/`)

`final.mp3`, `final.wav`(48kHz), `final.srt`, `final.vtt`, `chapters.txt`(제목이 있을 때), `timeline.json`(조각별 시작·끝 시간: 화면에서 문장 클릭 재생에 쓴다), `report.json`(조각별 시도 횟수·받아쓰기·문제).

## 다른 코드에서 쓰기

```python
import sys; sys.path.insert(0, f"{SKILL}/scripts")
from gwangpo_tts import create_job, Runner, edit_chunk
job_dir = create_job("work/jobs", script, "voices/gwangpo/voice.json", settings={"lufs": -14})
Runner("work/cache").run(job_dir, progress=print)   # progress 이벤트: status / chunk_start / chunk_done / done / error
```
`Runner` 는 엔진과 받아쓰기 모델을 한 번 불러 두고 계속 쓴다. 서버는 Runner 하나를 작업 큐 하나로 돌린다.

## 문제 해결

- **말을 반복하거나 끝에 웅얼거림**: `--qa retry` 확인, `--target-chars 80 --max-chars 120` 으로 조각을 줄인다.
- **특정 단어를 계속 틀림**: 발음 사전에 넣는다. 영어 약어 전체를 한글로 읽히려면 settings `spell_acronyms: true`.
- **조각 사이 쉼이 어색**: settings `pauses` (`sentence` 250 / `paragraph` 700 / `section` 1500 ms)를 조절하거나 `[쉼 N]`.
- **너무 느림(CPU)**: 엔진을 `mossnano` 로, 받아쓰기는 `--asr-model base` 또는 `--qa off`, 다른 무거운 프로그램을 끈다. qwen3cpp 는 0.6B·Q4_K_M 모델이 더 빠르다.
- **메모리 부족**: 다른 프로그램을 끄거나 더 작은 모델(qwen3cpp 0.6B)로 바꾼다. 광포 보이스 자체는 대본 길이와 상관없이 메모리를 거의 쓰지 않는다.
- **받아쓰기 검사가 꺼져 있음**: `faster-whisper` 가 없을 때다. `pip install faster-whisper` 후 다시 돌린다.
- **ffmpeg 없음**: WAV만 나오고 음량 보정을 건너뛴다(`loudness_normalized: false`). ffmpeg 을 설치한다.

## 검증 상태

`scripts/tests/` (pytest 44개): 숫자 읽기 30가지, 조각 나누기, 30만 자 대본 나누기, 가짜 엔진으로 생성·캐시·한 조각 재생성·재시도·취소,
CPU 엔진 어댑터(mossnano·qwen3cpp)를 공식 함수·API 모양의 가짜 모듈/서버로 연결해 끝까지 생성.
약 2시간 분량 대본을 가짜 엔진으로 끝까지 생성해 확인했다. 실제 모델은 이 클라우드 환경에서 받을 수 없어 돌려 보지 못했으니,
사용자 PC에서 처음 쓸 때 `content-voice-model` 의 "첫 실행 점검"을 먼저 한다.

```bash
cd "$SKILL/scripts" && python -m pytest -q tests
```
