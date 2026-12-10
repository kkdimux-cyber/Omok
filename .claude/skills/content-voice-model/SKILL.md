---
name: content-voice-model
description: "[콘텐츠] 광포 보이스의 내 목소리 모델(voice.json) 만들기. GPU 없는 CPU 전용 PC 기준: MOSS-TTS-Nano(기본)·qwentts.cpp·GPT-SoVITS 중 고르고 설치하고, 참조 음성 몇 초로 제로샷 복제하고, 내 PC의 생성 속도(RTF)를 재고, 여러 목소리를 블라인드로 비교해 고른다. 상업 사용이 가능한 라이선스만 추천하고, GPU가 생기면 Qwen3-TTS·VoxCPM2와 파인튜닝도 안내한다. '내 목소리 복제', '보이스 클론', '목소리 모델 만들어줘', 'TTS 엔진 뭐 쓰지', '엔진 설치가 안 돼', 'voice clone', 'which TTS model' 같은 요청이면 사용자가 스킬 이름을 말하지 않아도 바로 이 스킬을 쓴다. 사이트 코드는 건드리지 않는다."
---

# 광포 보이스 · 목소리 모델 (콘텐츠용)

**분류: 콘텐츠용.** 목소리 설정 파일(voice.json)을 만든다. 사이트 코드 수정, 커밋·푸시·배포는 하지 않는다.

파이프라인: `content-voice-dataset`(녹음 정리) → **이 스킬(voice.json)** → `content-tts-longform`(대본 → 음성) → `web-tts-server` → `web-voice-studio`

**사용자 PC에는 GPU가 없다. CPU로 돌리는 것이 기본이다.**
"무제한"은 오픈소스 모델을 내 PC에서 돌려서 얻는다(글자 수 과금·사용량 한도 없음). CPU라 느릴 뿐, 조각마다 저장하고 이어서 하므로 길이 제한은 없다.
대신 엔진 라이선스가 수익 창출 콘텐츠를 허락하는지가 중요하다. 그래서 기본 후보는 상업 사용이 허용된 엔진만 둔다.

## 엔진 고르기

자세한 비교·출처·설치는 `references/engines.md`. 요약:

| 상황 | 엔진 (`--engine`) | 라이선스 |
|---|---|---|
| **CPU 기본** — 가볍고 빠름(0.1B, ONNX) | **MOSS-TTS-Nano** (`mossnano`) | Apache-2.0 |
| CPU에서 품질을 더 원할 때 (느림, C++ 빌드 필요) | **qwentts.cpp** (`qwen3cpp`, Qwen3-TTS CPU판) | MIT + Apache-2.0 |
| 이미 GPT-SoVITS 를 쓰고 있을 때 | GPT-SoVITS (`gptsovits`) | MIT |
| 나중에 GPU 가 생기면 | Qwen3-TTS (`qwen3`), VoxCPM2 (`voxcpm`) | Apache-2.0 |

처음에는 `mossnano` 로 시작한다. 닮은 정도가 아쉬우면 `qwen3cpp` 를 하나 더 만들어 "비교 듣기"로 정한다.
비상업 가중치(F5-TTS, XTTS-v2 등)나 유지보수가 끝난 엔진(Chatterbox, Supertonic)은 뺐다. 사용자가 원하면 이유를 설명하고 따른다.

## 첫 실행 점검 (사용자 PC, 처음 한 번)

이 스킬의 엔진 어댑터는 클라우드 개발 환경에서 실제 모델로 돌려 보지 못했다(모델 다운로드가 막혀 있어, 공식 코드의 함수 모양을 흉내 낸 가짜로만 시험했다).
그래서 처음엔 이 순서로 확인한다.

1. 파이썬 버전 확인(MOSS-TTS-Nano 는 3.12 권장). 엔진 가상환경을 만들고 `references/engines.md` 의 CPU 설치를 따른다.
2. 엔진 자체 예제가 도는지: MOSS 는 `python infer_onnx.py --prompt-audio-path ref.wav --text "안녕하세요"` (첫 실행 때 모델을 받는다).
3. 같은 환경에 `content-tts-longform/scripts/requirements.txt` 설치 후, 그 스킬의 pytest(가짜 엔진)로 파이프라인 확인.
4. 아래 1번으로 voice.json 을 만들고 `--test` 로 시험 생성. 에러가 나면 엔진 README 의 예제와 `gwangpo_tts/engines.py` 의 해당 어댑터를 대조해 인자 이름을 맞춘다(엔진 업데이트로 바뀌었을 수 있다).
5. 출력된 **RTF** 를 사용자에게 알린다. RTF 2 면 10분 대본에 약 20분. 긴 대본은 걸어 두고 다른 일을 하거나 자기 전에 돌리라고 안내한다.
   다른 작업과 같이 쓰려면 voice.json `"threads": 4` 처럼 코어를 덜 쓰게 한다.

## 1. 제로샷 목소리 (녹음 5~10초면 된다)

스킬 폴더를 `$SKILL` 이라고 하자.

```bash
python "$SKILL/scripts/make_voice.py" --id gwangpo --name 광포 --engine mossnano \
    --dataset dataset/ --voices voices/ --set repo_dir=C:/tools/MOSS-TTS-Nano --test
```

- `dataset/` 은 `content-voice-dataset` 결과(ref.wav + ref.txt). 없으면 `--ref 파일 [--ref-text "그 파일에서 실제로 한 말"]`.
- 참조 음성은 3~10초, 잡음 없이 또렷하고 문장이 끝나는 것. 결과 톤이 참조 음성 톤을 따라가니, 원하는 콘텐츠 톤으로 말한 조각을 고른다.
  참조 음성을 바꿔 가며 목소리를 여러 개 만들어 비교하는 것이 CPU 환경에서 품질을 올리는 가장 싼 방법이다.
- `qwen3cpp` 는 참조 문장(ref_text)이 정확해야 닮는다. 받아쓰기가 틀렸으면 고쳐서 넣는다.
  `qwen-codec` 으로 만든 `ref.spk`/`ref.rvq` 를 `--set spk=ref.spk --set rvq=ref.rvq` 로, 서버 주소는 `--set api_url=http://127.0.0.1:8080`.
- 이미 있는 id 면 이전 설정을 `voice.v<번호>.json` 으로 남기고 version 을 올린다.

voice.json 필드(어댑터가 읽는 것): `engine`, `ref_audio`, `ref_text`, `threads`, `params`(엔진 생성 옵션), `target_chars`·`max_chars`(조각 길이),
mossnano: `repo_dir`, `model_dir`, `preset_voice` / qwen3cpp: `api_url`, `voice_name`, `spk`, `rvq`, `language` /
gptsovits: `api_url`, `gpt_weights`, `sovits_weights` / qwen3·voxcpm: `model`, `mode`, `speaker`, `load_kwargs`, `lora_path` / 공통: `version`, `consent`.

## 2. 비교 듣기 (블라인드)

```bash
python "$SKILL/scripts/bakeoff.py" --voices voices/gwangpo/voice.json voices/gwangpo-qcpp/voice.json \
    voices/gwangpo-ref2/voice.json --ref dataset/ref.wav --out bakeoff/ --asr small
```

`bakeoff/listen.html` 을 브라우저로 열어 문장마다 나은 것을 고르고 "결과 보기"를 누르게 한다. 이름은 문장마다 섞여 있다.
`results.json` 에는 받아쓰기 오류율(CER, faster-whisper 있을 때)과 속도(RTF)가 있다. CPU에서는 속도 차이도 중요한 기준이다.
Claude는 소리를 들을 수 없으니 숫자 지표와 사용자가 고른 결과를 함께 보고 기본 목소리를 정한 뒤, 그 voice.json 경로를 알려 준다.

## 3. 파인튜닝 (선택 — GPU 필요)

CPU로는 현실적이지 않으므로 기본 흐름에서 뺐다. 제로샷이 끝내 부족하고 사용자가 원할 때만:
클라우드 GPU(Google Colab 등)를 잠깐 빌려 학습하고 결과를 CPU에서 쓴다. `scripts/finetune.py`(Qwen3 SFT, VoxCPM LoRA)는 GPU 환경에서 쓰는 도구다.
MOSS-TTS-Nano 는 공식 finetuning 문서와 ONNX 내보내기가 있어 "GPU 학습 → CPU 실행"이 가능하다(광포 보이스에서는 아직 미시험, 공식 문서를 따라 단계마다 확인).
학습은 시간이 오래 걸리니 먼저 `--dry-run` 으로 명령을 보여 주고 동의를 받는다.

## 목소리 폴더 관리

- `voices/<id>/` : voice.json, 참조 음성, samples/. 분위기별로 id를 나눈다(`gwangpo-calm`, `gwangpo-hype`).
- 목소리 데이터는 생체 정보에 가깝다. **공개 저장소에 커밋하지 않는다**(Omok 저장소 포함). 백업은 개인 저장소·외장 디스크에.
- 본인 목소리 전용이다. 다른 사람 목소리는 그 사람의 명시적 허락 없이 만들지 않는다. voice.json `consent` 에 누구 목소리인지 남긴다.
- 영상을 올릴 때 플랫폼의 AI 생성 콘텐츠 표시 정책은 업로드 시점에 사용자가 확인하도록 한 번 짚어 준다.

## 검증 상태

`scripts/tests/test_voice_model.py`: voice.json 생성·버전 관리·시험 생성(가짜 엔진), 블라인드 비교 페이지, 파인튜닝 명령(dry-run).
CPU 엔진 어댑터(mossnano, qwen3cpp)는 `content-tts-longform/scripts/tests/test_cpu_engines.py` 에서 공식 API 모양의 가짜로 시험했다.
실제 모델 속도·품질은 사용자 PC에서 "첫 실행 점검"으로 확인한다.
