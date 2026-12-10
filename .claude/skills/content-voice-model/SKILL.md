---
name: content-voice-model
description: "[콘텐츠] 광포 보이스의 내 목소리 모델 만들기. 오픈소스 TTS 엔진(Qwen3-TTS, VoxCPM2, GPT-SoVITS)을 고르고 설치하고, 참조 음성으로 제로샷 복제 voice.json을 만들고, 녹음이 충분하면 파인튜닝(Qwen3 SFT, VoxCPM LoRA, GPT-SoVITS)하고, 여러 목소리·체크포인트를 블라인드로 비교해 고른다. 유료 API 없이 무제한으로 쓰는 개인 TTS, 보이스 클론, 목소리 복제, TTS 모델 학습·파인튜닝, 엔진 선택·라이선스(상업 사용) 확인, GPU 첫 실행 점검, voice.json이 필요하면 반드시 이 스킬을 쓴다. 사이트 코드는 건드리지 않는다."
---

# 광포 보이스 · 목소리 모델 (콘텐츠용)

**분류: 콘텐츠용.** 목소리 설정 파일(voice.json)과 모델 체크포인트를 만든다. 사이트 코드 수정, 커밋·푸시·배포는 하지 않는다.

파이프라인: `content-voice-dataset`(녹음 정리) → **이 스킬(voice.json)** → `content-tts-longform`(대본 → 음성) → `web-tts-server` → `web-voice-studio`

"무제한"은 오픈소스 모델을 **사용자 PC의 GPU**에서 돌려서 얻는다. 글자 수 과금도, 사용량 한도도 없다.
대신 엔진 라이선스가 수익 창출 콘텐츠를 허락하는지가 중요하다. 그래서 기본 후보는 상업 사용이 허용된 엔진만 둔다.

## 엔진 고르기

자세한 비교·출처·설치는 `references/engines.md`. 요약:

| 상황 | 엔진 | 라이선스 |
|---|---|---|
| 기본 (한국어 품질 + 공식 파인튜닝) | **Qwen3-TTS** 1.7B Base (GPU 적으면 0.6B) | Apache-2.0 |
| 48kHz 음질, "(차분하게)" 같은 말투 지시 | **VoxCPM2** | Apache-2.0 |
| GPU 6GB 이하, Windows에서 가장 쉽게, 1분 녹음으로 학습 | **GPT-SoVITS** | MIT |

비상업 가중치(F5-TTS, XTTS-v2 등)나 유지보수가 끝난 엔진(Chatterbox)은 기본 추천에서 뺐다. 사용자가 원하면 이유를 설명하고 따른다.
어느 쪽이 나을지 모르겠으면 두세 개로 만들어 아래 "비교 듣기"로 정한다.

## 첫 실행 점검 (사용자 PC, 엔진을 처음 설치했을 때)

이 스킬의 GPU 코드는 클라우드 개발 환경에서 실제 모델로 돌려 보지 못했다. 그래서 처음엔 반드시 이 순서로 확인한다.

1. `nvidia-smi` 로 GPU와 드라이버 확인. `python -c "import torch; print(torch.cuda.is_available())"` 가 True.
2. 엔진 README 대로 설치(엔진마다 가상환경 따로). 그 환경에 `content-tts-longform/scripts/requirements.txt` 도 설치.
3. 가짜 엔진으로 파이프라인 확인: `content-tts-longform` 의 pytest.
4. 제로샷 voice.json 을 만들고 `--test` 로 시험 생성. 에러가 나면 엔진 README 의 예제 코드와 `gwangpo_tts/engines.py` 의 해당 어댑터를 대조해 인자 이름을 맞춘다(엔진 업데이트로 바뀌었을 수 있다).
5. RTF(생성 시간 ÷ 음성 길이)와 GPU 최대 메모리를 사용자에게 알린다. RTF 0.5면 1시간 대본에 약 30분.

## 1. 제로샷 목소리 (녹음 5~10초면 된다)

스킬 폴더를 `$SKILL` 이라고 하자.

```bash
python "$SKILL/scripts/make_voice.py" --id gwangpo --name 광포 --engine qwen3 \
    --dataset dataset/ --voices voices/ --test
```

- `dataset/` 은 `content-voice-dataset` 결과(ref.wav + ref.txt). 없으면 `--ref 파일 --ref-text "그 파일에서 실제로 한 말"`.
- **참조 문장(ref_text)을 정확히** 넣는 게 닮은 정도에 가장 큰 영향을 준다. 받아쓰기가 틀렸으면 고쳐서 넣는다.
- 참조 음성은 3~10초, 잡음 없이 또렷하고 문장이 끝나는 것. 결과 톤이 참조 음성 톤을 따라가니, 원하는 콘텐츠 톤으로 말한 조각을 고른다.
- 이미 있는 id 면 이전 설정을 `voice.v<번호>.json` 으로 남기고 version 을 올린다.
- 엔진별 값은 `--set key=value` 로 넣는다. 예: `--set model=Qwen/Qwen3-TTS-12Hz-0.6B-Base`, GPT-SoVITS 는 `--set gpt_weights=... --set sovits_weights=...`.

voice.json 필드(어댑터가 읽는 것): `engine`, `model`, `mode`(qwen3: clone/finetuned), `ref_audio`, `ref_text`, `speaker`, `language`, `params`(엔진 생성 옵션), `load_kwargs`, `lora_path`(voxcpm), `api_url`·`gpt_weights`·`sovits_weights`(gptsovits), `target_chars`·`max_chars`(조각 길이), `version`, `consent`.

## 2. 파인튜닝 (녹음 10분 이상, 제로샷이 덜 닮았을 때)

학습은 GPU로 몇십 분~몇 시간 걸린다. 시작 전에 예상 시간과 디스크 사용량을 사용자에게 알리고, 먼저 `--dry-run` 으로 명령을 보여 준다.

```bash
# Qwen3-TTS 단일 화자 SFT (공식 finetuning 스크립트 사용, 기본 batch 2 / lr 2e-5 / 3 epoch)
python "$SKILL/scripts/finetune.py" qwen3 --dataset dataset/ --repo work/Qwen3-TTS --out voices/gwangpo-ft --dry-run
# VoxCPM2 LoRA (가중치를 로컬 폴더에 받아 두고)
python "$SKILL/scripts/finetune.py" voxcpm --dataset dataset/ --repo work/VoxCPM --pretrained models/VoxCPM2 --out voices/gwangpo-lora --dry-run
```

- 끝나면 체크포인트마다 voice.json 이 생긴다(qwen3: `voices/gwangpo-ft/checkpoint-epoch-N/voice.json`).
- **마지막 체크포인트가 늘 최고는 아니다**(과적합하면 발음이 뭉개지거나 참조에 없던 버릇이 생긴다). 비교 듣기로 고른다.
- GPT-SoVITS 는 공식 WebUI(`python webui.py`)의 학습 탭이 가장 안정적이다. 학습 목록은 `dataset/exports/gptsovits.list` 를 쓰고, 끝나면
  `make_voice.py --engine gptsovits --set gpt_weights=... --set sovits_weights=...` 로 voice.json 을 만든다. 추론은 `api_v2.py` 를 띄운 상태에서.

## 3. 비교 듣기 (블라인드)

```bash
python "$SKILL/scripts/bakeoff.py" --voices voices/gwangpo/voice.json voices/gwangpo-ft/checkpoint-epoch-1/voice.json \
    voices/gwangpo-ft/checkpoint-epoch-2/voice.json --ref dataset/ref.wav --out bakeoff/
```

`bakeoff/listen.html` 을 브라우저로 열어 문장마다 나은 것을 고르고 "결과 보기"를 누르게 한다. 이름은 문장마다 섞여 있다.
`results.json` 에는 받아쓰기 오류율(CER, faster-whisper 있을 때)과 속도(RTF)가 있다. Claude는 소리를 들을 수 없으니
숫자 지표와 사용자가 고른 결과를 함께 보고 기본 목소리를 정한 뒤, 그 voice.json 경로를 사용자에게 알려 준다.

## 목소리 폴더 관리

- `voices/<id>/` : voice.json, 참조 음성, samples/, (파인튜닝이면) 체크포인트. 분위기별로 id를 나눈다(`gwangpo-calm`, `gwangpo-hype`).
- 목소리 데이터는 생체 정보에 가깝다. **공개 저장소에 커밋하지 않는다**(이 Omok 저장소 포함). 백업은 사용자 개인 저장소·외장 디스크에.
- 본인 목소리 전용이다. 다른 사람 목소리는 그 사람의 명시적 허락 없이 만들지 않는다. voice.json `consent` 에 누구 목소리인지 남긴다.
- 영상을 올릴 때 플랫폼의 AI 생성 콘텐츠 표시 정책은 업로드 시점에 사용자가 확인하도록 한 번 짚어 준다.

## 검증 상태

`scripts/tests/test_voice_model.py`: voice.json 생성·버전 관리·시험 생성(가짜 엔진), 블라인드 비교 페이지, 파인튜닝 명령(dry-run).
실제 엔진 설치·학습은 사용자 GPU PC에서 "첫 실행 점검"으로 확인한다.
