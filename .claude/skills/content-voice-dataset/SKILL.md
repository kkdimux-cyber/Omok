---
name: content-voice-dataset
description: "[콘텐츠] 광포 보이스(나만 쓰는 내 목소리 TTS)용 녹음 정리. 녹음 방법과 녹음 대본을 안내하고, 녹음 파일(wav/mp3/m4a/webm/영상)을 2~12초 조각으로 자르고, 음량을 맞추고, 받아쓰고(faster-whisper, CPU 가능), 녹음 대본으로 교정하고, 클리핑·잡음을 표시하고, 참조 음성(ref.wav)을 골라 학습 파일로 내보낸다. '내 목소리 녹음하려는데', '녹음 정리해줘', '목소리 샘플 골라줘', '보이스 클론용 데이터', 'voice dataset', 'record my voice' 같은 요청이면 사용자가 스킬 이름을 말하지 않아도 바로 이 스킬을 쓴다. 사이트 코드는 건드리지 않는다."
---

# 광포 보이스 · 녹음 → 데이터셋 (콘텐츠용)

**분류: 콘텐츠용.** 녹음을 정리해 데이터셋 파일을 만든다. 사이트 코드 수정, 커밋·푸시·배포는 하지 않는다.

파이프라인: **이 스킬(녹음 정리)** → `content-voice-model`(voice.json) → `content-tts-longform`(대본 → 음성) → `web-tts-server` → `web-voice-studio`

목소리 모델의 품질은 대부분 녹음 품질에서 정해진다. 모델은 방 울림·잡음·마이크 거리 변화까지 그대로 복제하기 때문이다.
그래서 이 스킬은 (1) 녹음을 잘 받는 법을 먼저 안내하고, (2) 받은 녹음을 기계적으로 다듬고, (3) 사람이 확인할 곳만 골라 보여 준다.
흐름은 GPT-SoVITS WebUI 의 "자르기 → 받아쓰기 → 교정" 도구를 명령 하나로 합친 것이다.

## 1. 녹음 안내 (녹음 전이라면)

- `references/recording-guide.md` 를 바탕으로 장소·마이크·거리·음량·분량을 짧게 안내한다.
  핵심만: 울림 없는 곳, 같은 거리(15~25cm), 가장 큰 소리가 -12dB 근처, 문장 사이 1초 쉼, WAV 48kHz.
- 녹음 대본: `references/recording-script-ko.md` (60문장, 숫자·영어·질문·긴 문장·여러 톤 포함, 7~10분).
  다 읽은 뒤 **본인이 실제로 쓴 콘텐츠 대본 10~20분**을 평소 톤으로 읽어 추가하라고 권한다.
- 분량 기준: CPU PC는 제로샷 복제만 쓰므로 **1~2분**(대본 앞부분 10~20문장)이면 된다. 그중 가장 좋은 5~10초가 참조 음성이 된다.
  파인튜닝(클라우드 GPU를 빌릴 때)용으로는 10~30분 이상.
- 웹으로 녹음하고 싶으면 `web-voice-studio` 의 녹음 화면을 쓴다(문장마다 파일 + 같은 이름 `.txt` 로 저장 → 아래 스크립트가 그대로 사용).
- 본인 목소리 전용이다. 다른 사람 목소리는 그 사람의 명시적 허락이 있을 때만 다룬다.

## 2. 정리 실행

스킬 폴더를 `$SKILL` 이라고 하자. `content-tts-longform` 과 같은 가상환경을 써도 된다.

```bash
pip install numpy soundfile faster-whisper      # 선택: pip install silero-vad (더 정확한 자르기)
python "$SKILL/scripts/prepare_dataset.py" --in 녹음폴더/ --out dataset/ \
    --script "$SKILL/references/recording-script-ko.md"     # 녹음 대본을 읽었다면
```

| 옵션 | 기본 | 설명 |
|---|---|---|
| `--asr` | `auto` | faster-whisper 모델. auto 는 CPU면 `medium`(int8), GPU면 `large-v3`. 더 빠르게 `small`, 받아쓰기 없이 `none` |
| `--script` | 없음 | 녹음 때 읽은 대본. 받아쓴 문장을 대본의 가장 비슷한 문장으로 바로잡는다 |
| `--min` / `--max` | 2 / 12 | 조각 길이(초). 무음 한가운데에서 목표 길이에 가까운 곳을 자른다 |
| `--denoise` | `none` | `afftdn` 가벼운 잡음 제거. 음악이 깔린 녹음은 먼저 UVR/demucs 로 목소리만 분리 |
| `--speaker` | `gwangpo` | 학습 파일에 들어갈 화자 이름 |

ffmpeg 이 있어야 mp3/m4a/webm/영상 파일을 읽는다. 처리 시간은 대부분 받아쓰기다. CPU에서는 꽤 걸리므로(녹음 길이와 비슷하거나 더 걸릴 수 있다)
**CPU PC에서는 웹 녹음 화면(문장마다 `.txt` 가 함께 저장됨)으로 녹음하는 것을 권한다.** 그러면 받아쓰기 없이 바로 정리된다.
제로샷 복제만 할 거면 녹음 1~2분이면 충분하다(참조 음성 후보를 고르는 용도).

## 3. 사람이 확인

결과 폴더의 `report.md` 를 사용자에게 요약해 준다: 남긴 분량, 확인 필요 조각 수, 참조 음성 문장, 다음 단계 권장.
`review.tsv`(탭 구분, 엑셀·구글 시트로 열림)에서 고칠 것만 고치게 한다.

- `flags` 가 있는 줄만 보면 된다: `받아쓰기 낮은 확신`, `문장 없음`, `길이`, `클리핑`, `잡음`.
- 문장이 틀렸으면 `text` 를 고치고, 말을 더듬었거나 잡음이 크면 `keep` 을 `0` 으로.
- Claude는 소리를 직접 들을 수 없다. 의심 조각의 파일 이름과 받아쓴 문장을 보여 주고, 사용자가 들어 보고 판단하게 한다.

고친 뒤 내보내기만 다시:
```bash
python "$SKILL/scripts/prepare_dataset.py" --apply-review dataset/
```

## 결과물 (`dataset/`)

| 파일 | 내용 |
|---|---|
| `wavs/*.wav` | 48kHz 모노 16비트, -20 dBFS 로 맞춘 조각 |
| `review.tsv` | 사람이 고치는 표 (keep, file, seconds, text, asr_conf, snr_db, flags, source) |
| `ref.wav` / `ref.txt` | 참조 음성 1순위(5~10초, 또렷하고 문장이 끝나는 것)와 그 문장. 제로샷 복제에 쓴다 |
| `ref/candidate1~3.*` | 참조 음성 후보. 들어 보고 더 나은 걸 ref 로 바꿔도 된다 |
| `exports/gptsovits.list` | `경로|화자|ko|문장` (GPT-SoVITS 학습 목록 형식) |
| `exports/qwen3_train_raw.jsonl` | `{"audio","text","ref_audio"}` (Qwen3-TTS finetuning 입력 형식) |
| `exports/voxcpm_train.jsonl` | `{"audio","text","duration"}` (VoxCPM 학습 manifest 형식) |
| `exports/ljspeech_metadata.csv` | 범용 `파일명|문장|문장` |
| `summary.json`, `report.md` | 요약·다음 단계 |

녹음과 데이터셋은 개인 생체 정보에 가깝다. 공개 저장소(이 Omok 저장소 포함)에 커밋하지 않는다.

## 검증 상태

`scripts/tests/test_prepare.py`: 가짜 녹음(삐- 소리·쉼·잡음, wav와 mp3)으로 자르기 길이, 사이드카 문장, 검토 반영, 내보내기 형식, 대본 맞추기를 확인했다.
받아쓰기(faster-whisper)와 silero-vad 경로는 이 클라우드 환경에 모델이 없어 실제로 돌려 보지 못했다. 사용자 PC에서 첫 실행 때 `report.md` 의 받아쓰기 결과를 몇 개 들어 보며 확인한다.

```bash
cd "$SKILL/scripts" && python -m pytest -q tests     # content-tts-longform 스킬이 옆에 있어야 한다(가짜 엔진 사용)
```
