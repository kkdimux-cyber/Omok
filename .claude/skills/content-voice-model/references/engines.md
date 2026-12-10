# 엔진 비교 (2026-12-10 GitHub 조사)

별 수는 GitHub 검색 결과 기준(2026-12-10). 라이선스는 각 저장소 README·모델 카드 기준이며, 바뀔 수 있으니 상업적으로 쓰기 전에 다시 확인한다.
"상업 OK"는 수익 창출 영상(유튜브 광고 수익 등)에 써도 되는지를 뜻한다.

## 광포 보이스 어댑터가 있는 엔진 (바로 쓸 수 있음)

| 엔진 | ★ | 라이선스 (코드 / 가중치) | 한국어 | 복제 방식 | 장점 | 주의 |
|---|---|---|---|---|---|---|
| **Qwen3-TTS** (QwenLM/Qwen3-TTS) | 15.0k | Apache-2.0 / Apache-2.0 | 공식 10개 언어에 포함 | 3초 참조 복제, 단일 화자 SFT(공식 스크립트) | 한국어 기본 품질이 좋고, 파인튜닝 경로가 공식으로 있다. 0.6B·1.7B 선택 | 1.7B는 GPU 6~8GB 이상이 흔히 언급됨(공식 수치 아님) |
| **VoxCPM2** (OpenBMB/VoxCPM) | 43.9k | Apache-2.0 / Apache-2.0 (모델 카드: 상업 사용 가능) | 30개 언어에 포함 | 참조 복제(+참조 문장 주면 더 닮음), LoRA·전체 파인튜닝(5~10분부터) | 48kHz 출력, 말투 지시 "(차분하게)…", RTX 4090 RTF 약 0.3 | GPU 약 8GB(README 표) |
| **GPT-SoVITS** (bilibili/GPT-SoVITS) | 64.5k | MIT | 지원(v2부터) | 1분 데이터로 파인튜닝, 제로샷도 가능 | 가장 큰 커뮤니티, 녹음 정리 WebUI 내장, GPU 요구가 낮은 편, Windows 통합 패키지 | 별도 서버(api_v2.py)로 띄워서 HTTP로 부른다. 사전학습 가중치 조건은 저장소 안내 확인 |
| dummy | – | – | – | – | GPU 없이 전 과정 시험 | 진짜 목소리가 아님 |

## 조사했지만 기본 추천에서 뺀 것

| 엔진 | ★ | 이유 |
|---|---|---|
| CosyVoice (Fun-CosyVoice3) | 24.7k | Apache-2.0, 한국어 포함 9개 언어. 좋은 후보지만 설치가 무겁다(vLLM 등). 필요하면 engines.py 에 어댑터를 추가한다 |
| Chatterbox Multilingual (resemble-ai) | 28.6k | MIT, 한국어 포함 23개 언어지만 **2026년 8월부터 유지보수 중단(보관)** |
| OmniVoice (k2-fsa) | 18.0k | 코드 Apache-2.0. 가중치 라이선스가 출처마다 다르다(공식 메타데이터 Apache-2.0 vs 여러 파생·VoiceStudio 안내 CC-BY-NC). 상업용이면 확인 전까지 보류 |
| Fish Speech / OpenAudio | 34.1k | Fish Audio Community License, S2-Pro 는 Research License. 상업 조건 제한 |
| IndexTTS2 | 25.5k | bilibili Model Use License(자체 라이선스). 상업 조건 확인 필요 |
| F5-TTS | 15.7k | 코드 MIT, **사전학습 가중치 CC-BY-NC**(비상업) |
| XTTS-v2 (coqui) | – | Coqui Public Model License, **비상업** |
| VibeVoice-TTS (microsoft) | 57.8k | 오용 사례로 TTS 코드 삭제·모델 비활성화(2025-09) |
| RVC / Applio | 39.6k / 4.1k | MIT. TTS가 아니라 음성→음성 변환. 다른 TTS 결과를 내 음색으로 바꾸는 후처리로는 쓸 수 있다 |

## 고르는 법

1. **기본**: Qwen3-TTS 1.7B Base 로 제로샷 → 닮은 정도가 부족하면 10분 이상 녹음으로 SFT.
2. **음질(48kHz)·말투 지시가 중요**: VoxCPM2 제로샷 → LoRA.
3. **GPU 메모리가 6GB 이하이거나 Windows에서 가장 쉽게**: GPT-SoVITS (통합 패키지 + WebUI 학습).
4. 결정이 어려우면 두세 개를 다 만들어 `bakeoff.py` 로 블라인드 비교한다. 한국어 품질은 모델 카드 수치보다 귀로 들어 보는 게 정확하다.

## 설치 (엔진마다 가상환경을 따로)

엔진끼리 PyTorch·transformers 버전 요구가 달라 한 환경에 다 넣으면 깨지기 쉽다. 설치 명령은 바뀌니 각 README 를 열어 확인하고 따른다.

```bash
# 공통: NVIDIA 드라이버 확인 → PyTorch(CUDA판)는 pytorch.org 의 선택기로 맞춰 설치
nvidia-smi
# Qwen3-TTS
python -m venv .venv-qwen3 && . .venv-qwen3/bin/activate
pip install -U qwen-tts            # 선택: pip install -U flash-attn --no-build-isolation (Linux. 없으면 sdpa 로 동작)
# VoxCPM2
python -m venv .venv-voxcpm && . .venv-voxcpm/bin/activate
pip install voxcpm
# GPT-SoVITS: 저장소 README 의 설치 방법(Windows 통합 패키지 또는 install 스크립트) → API 서버
python api_v2.py -a 127.0.0.1 -p 9880 -c GPT_SoVITS/configs/tts_infer.yaml
# 그다음 같은 환경에 광포 보이스 공통 패키지
pip install -r <content-tts-longform>/scripts/requirements.txt
```

Windows 에서 flash-attn 설치가 어려우면 건너뛴다(어댑터가 자동으로 sdpa 를 쓴다). 학습(파인튜닝)은 WSL2 Ubuntu 가 가장 문제가 적다.

## 출처

- https://github.com/QwenLM/Qwen3-TTS (README, finetuning/README.md)
- https://github.com/OpenBMB/VoxCPM (README, conf/voxcpm_v2/voxcpm_finetune_lora.yaml, src/voxcpm/core.py, src/voxcpm/training/data.py)
- https://github.com/bilibili/GPT-SoVITS (README, api_v2.py)
- https://github.com/debpalash/VoiceStudio (README: 모델별 라이선스 안내, OmniVoice 가중치 CC-BY-NC 언급)
- https://github.com/DrewThomasson/ebook2audiobook (환각 검사 도구 설명)
