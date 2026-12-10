# 엔진 비교 (2026-12-10 GitHub 조사)

별 수는 GitHub 검색 결과 기준(2026-12-10). 라이선스는 각 저장소 README·모델 카드 기준이며, 바뀔 수 있으니 상업적으로 쓰기 전에 다시 확인한다.
"상업 OK"는 수익 창출 영상(유튜브 광고 수익 등)에 써도 되는지를 뜻한다.
**광포 보이스의 기본 환경은 GPU 없는 CPU 전용 PC다.** 그래서 CPU 엔진을 먼저 둔다.

## CPU 전용 PC (기본)

| 엔진 (`engine`) | ★ | 라이선스 | 한국어 | 복제 | CPU 속도 (공식 자료) | 주의 |
|---|---|---|---|---|---|---|
| **MOSS-TTS-Nano** (`mossnano`, 기본) | 4.8k | 저장소 Apache-2.0 (가중치는 모델 카드에서 한 번 더 확인) | 공식 20개 언어에 포함 | 참조 음성만으로 제로샷 복제 | 0.1B. "4코어 CPU에서 스트리밍", ONNX판은 "MacBook Air M4 단일 코어에서 원활" | 48kHz 스테레오 출력(광포 보이스가 모노로 합친다). 한국어 품질 수치는 공개되지 않았다 → 들어 보고 판단 |
| **qwentts.cpp** (`qwen3cpp`) | 0.2k | MIT (+ Qwen3-TTS 가중치 Apache-2.0) | Qwen3-TTS 의 한국어 그대로 | 참조 음성 + 문장으로 제로샷 복제 | 공식 수치 없음. 0.6B·1.7B, Q8_0/Q4_K_M 양자화로 CPU 실행 | C++ 빌드 필요(Linux·macOS 스크립트, Windows 는 WSL2 또는 CPU Docker 이미지). MOSS 보다 느릴 가능성이 크지만 품질 후보 |
| GPT-SoVITS (`gptsovits`) | 64.5k | MIT | 지원 | 제로샷 + 파인튜닝 | CPU 실행은 되지만 공식 속도 수치 없음 | 파인튜닝은 CPU로는 매우 오래 걸린다 |
| dummy | – | – | – | – | 즉시 | 진짜 목소리가 아님(시험용) |

CPU 속도는 PC마다 크게 다르다. 반드시 `make_voice.py --test` 로 **내 PC의 RTF**(생성 시간 ÷ 음성 길이)를 재서 정한다.
RTF 1 이면 10분 대본에 10분, RTF 3 이면 30분. 광포 보이스는 조각마다 저장하고 이어서 하므로, 긴 대본은 자기 전에 걸어 두면 된다.

### 조사했지만 뺀 CPU 후보

| 엔진 | ★ | 이유 |
|---|---|---|
| M5-TTS (ASLP-lab) | 0.1k | 50M, 한국어 포함 6개 언어, 제로샷 복제, 4코어 Xeon RTF 0.653(공식). 좋은 후보지만 체크포인트 라이선스가 "각 릴리스 조건을 따르라"로만 되어 있어 상업 사용 확인 전 보류. 어댑터 추가는 쉽다 |
| Supertonic 3 (Supertone) | – | 한국어 포함 31개 언어, ONNX 로 매우 빠름. 하지만 **저장소가 보관(개발 종료)** 상태이고, 내 목소리 복제는 유료 API 에서만 된다 |
| Pocket TTS (kyutai) | 10.6k | MIT, CPU 6배속·복제 지원. **한국어 미지원**(영·불·독·포·이·스·네) |
| OmniVoice GGUF | – | CPU 실행 가능, 600+ 언어. 가중치 라이선스가 출처마다 다름(CC-BY-NC 언급) → 상업용 보류 |

## GPU 가 있을 때 (나중에 GPU를 쓰거나 클라우드 GPU를 빌릴 때)

| 엔진 | ★ | 라이선스 | 한국어 | 복제 방식 | 장점 | 주의 |
|---|---|---|---|---|---|---|
| Qwen3-TTS (`qwen3`) | 15.0k | Apache-2.0 / Apache-2.0 | 공식 10개 언어에 포함 | 3초 참조 복제, 단일 화자 SFT | 한국어 기본 품질, 공식 파인튜닝 | 1.7B는 GPU 6~8GB 이상이 흔히 언급됨(공식 수치 아님). CPU면 위의 qwen3cpp 를 쓴다 |
| VoxCPM2 (`voxcpm`) | 43.9k | Apache-2.0 / Apache-2.0 | 30개 언어에 포함 | 참조 복제, LoRA(5~10분부터) | 48kHz, 말투 지시 | GPU 약 8GB(README 표) |

## 상업용으로 쓰지 않는 것

| 엔진 | 이유 |
|---|---|
| F5-TTS | 코드 MIT, **사전학습 가중치 CC-BY-NC**(비상업) |
| XTTS-v2 (coqui) | Coqui Public Model License, **비상업** |
| Fish Speech / OpenAudio | Fish Audio Community License, S2-Pro 는 Research License |
| IndexTTS2 | bilibili Model Use License(자체 라이선스) |
| Chatterbox | MIT 지만 2026년 8월부터 유지보수 중단 |
| VibeVoice-TTS | 오용 사례로 TTS 코드 삭제·모델 비활성화(2025-09) |

## 설치 (CPU)

엔진마다 가상환경을 따로 만든다. 설치 명령은 바뀔 수 있으니 각 README 를 열어 확인하고 따른다.

```bash
# MOSS-TTS-Nano (권장: Python 3.12)
git clone https://github.com/OpenMOSS/MOSS-TTS-Nano.git
cd MOSS-TTS-Nano
python -m venv .venv && . .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu   # CPU판 PyTorch (런타임이 불러온다)
pip install -r requirements.txt && pip install -e .
python infer_onnx.py --prompt-audio-path <내 ref.wav> --text "안녕하세요, 광포입니다."   # 첫 실행 때 ONNX 모델을 받는다
# 그다음 같은 환경에 광포 보이스 공통 패키지
pip install -r <content-tts-longform>/scripts/requirements.txt
```

- `WeTextProcessing`/`pynini` 설치가 실패하면(특히 Windows) requirements.txt 에서 그 줄을 빼고 다시 설치한다.
  광포 보이스는 한국어 정규화를 직접 하고 MOSS 의 WeTextProcessing(중·영 전용)은 끄고 부른다. 첫 실행 점검에서 문제없이 도는지 확인한다.
- qwentts.cpp: `git clone --recurse-submodules https://github.com/ServeurpersoCom/qwentts.cpp.git && ./buildcpu.sh`,
  GGUF 는 README 의 Hugging Face 링크에서. 참조 음성은 `build/qwen-codec --model <tokenizer.gguf> --talker <talker.gguf> -i ref.wav` 로
  `ref.spk`/`ref.rvq` 를 만들고, `build/tts-server --model <talker.gguf> --codec <tokenizer.gguf> --port 8080` 을 띄워 둔다.
- 스레드: 기본은 논리 코어 수. 다른 작업을 같이 하려면 voice.json `"threads": 4` 또는 환경 변수 `GWANGPO_THREADS`.

## 파인튜닝은?

CPU로 파인튜닝은 현실적이지 않다(며칠 걸리거나 메모리가 부족하다). 광포 보이스는 **제로샷 복제**(참조 음성 몇 초)를 기본으로 한다.
더 닮게 하고 싶어지면: 클라우드 GPU(Google Colab 등)를 잠깐 빌려 학습 → CPU에서 실행.
MOSS-TTS-Nano 는 공식 `finetuning/README.md` 와 ONNX 내보내기(`onnx/export_hf_to_tts_onnx.py`)가 있어 "GPU에서 학습 → ONNX로 CPU 실행" 경로가 있다.
이 경로는 아직 광포 보이스에서 시험하지 않았다. 할 때는 공식 문서를 따라 한 단계씩 확인한다.

## 출처

- https://github.com/OpenMOSS/MOSS-TTS-Nano (README, infer_onnx.py, onnx_tts_runtime.py)
- https://github.com/ServeurpersoCom/qwentts.cpp (README)
- https://github.com/ASLP-lab/M5-TTS · https://github.com/supertone-inc/supertonic · https://github.com/kyutai-labs/pocket-tts
- https://github.com/QwenLM/Qwen3-TTS · https://github.com/OpenBMB/VoxCPM · https://github.com/bilibili/GPT-SoVITS
- https://github.com/debpalash/VoiceStudio (모델별 라이선스 안내) · https://github.com/DrewThomasson/ebook2audiobook (환각 검사)
