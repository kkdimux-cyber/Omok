"""광포 보이스 · 목소리 설정(voice.json) 만들기 + 시험 생성.

  python make_voice.py --id gwangpo --engine qwen3 --dataset dataset/ --voices voices/ --test
  python make_voice.py --id gwangpo-vox --engine voxcpm --ref dataset/ref.wav --ref-text "..." --test
  python make_voice.py --id gwangpo-sovits --engine gptsovits --dataset dataset/ \
        --set gpt_weights=GPT_weights_v2ProPlus/gwangpo-e15.ckpt --set sovits_weights=SoVITS_weights_v2ProPlus/gwangpo_e8.pth

voices/<id>/ 에 참조 음성 사본과 voice.json 을 만든다. 이미 있으면 이전 voice.json 을 voice.v<번호>.json 으로 남기고
version 을 올린다. --test 면 시험 문장을 실제 엔진으로 만들어 samples/ 에 두고 속도(RTF)·GPU 메모리를 알려 준다.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from datetime import date
from pathlib import Path

import soundfile as sf



def find_skill_path(skill: str, rel: str) -> Path:
    """다른 광포 보이스 스킬의 파일을 찾는다. 스킬이 저장소(.claude/skills), 전역(~/.claude/skills),
    계정 동기화 폴더(~/.claude/skills/synced/<id>/) 어디에 있든 찾도록 여러 곳을 본다.
    환경 변수 GWANGPO_SKILLS 에 스킬들이 든 폴더를 주면 그곳을 먼저 본다."""
    import os
    roots = []
    if os.environ.get("GWANGPO_SKILLS"):
        roots.append(Path(os.environ["GWANGPO_SKILLS"]))
    roots.append(Path(__file__).resolve().parents[2])           # 같은 폴더에 나란히 설치된 경우
    home = Path.home() / ".claude" / "skills"
    roots += [home, *sorted(home.glob("*")), *sorted(home.glob("*/*"))]
    roots += [d / ".claude" / "skills" for d in (Path.cwd(), *Path.cwd().parents)]
    for r in roots:
        p = r / skill / rel
        if p.exists():
            return p
    sys.exit(f"{skill} 스킬을 찾을 수 없습니다({rel}). 광포 보이스 스킬 5개를 같은 곳에 설치하거나 GWANGPO_SKILLS 를 지정하세요.")


sys.path.insert(0, str(find_skill_path("content-tts-longform", "scripts")))

PRESETS = {
    "mossnano": {"params": {}, "license": "Apache-2.0 (MOSS-TTS-Nano 저장소)",
                 "notes": "CPU 기본 엔진. repo_dir 를 --set repo_dir=<MOSS-TTS-Nano 폴더> 또는 MOSS_TTS_NANO_DIR 로 알려 준다"},
    "qwen3cpp": {"api_url": "http://127.0.0.1:8080", "language": "Korean", "license": "MIT (qwentts.cpp) + Apache-2.0 (Qwen3-TTS 가중치)",
                 "notes": "qwen-codec 으로 만든 ref.spk / ref.rvq 를 --set spk=... --set rvq=... 로 넣고 tts-server 를 먼저 띄운다"},
    "qwen3": {"model": "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "mode": "clone", "language": "Korean",
              "license": "Apache-2.0 (Qwen3-TTS 코드·가중치)"},
    "voxcpm": {"model": "openbmb/VoxCPM2", "params": {"cfg_value": 2.0, "inference_timesteps": 10},
               "license": "Apache-2.0 (VoxCPM2 코드·가중치)"},
    "gptsovits": {"api_url": "http://127.0.0.1:9880", "language": "ko",
                  "license": "MIT (GPT-SoVITS)"},
    "dummy": {"license": "테스트용"},
}

TEST_SENTENCES = [
    "안녕하세요, 광포입니다. 오늘도 영상 찾아 주셔서 감사합니다.",
    "가격은 3만 9천 원이고, 오후 3시 30분에 라이브를 시작할게요.",
    "이번 영상은 AI 툴 리뷰인데요, 생각보다 훨씬 쓸 만했습니다!",
    "처음 채널을 시작했을 때는 장비도 없고 편집도 서툴렀지만, 매주 한 편씩 꾸준히 올리다 보니 여기까지 왔습니다.",
]


def check_ref(path: Path) -> list[str]:
    info = sf.info(str(path))
    warn = []
    if info.duration < 3:
        warn.append(f"참조 음성이 {info.duration:.1f}초로 짧다(3~10초 권장).")
    if info.duration > 15:
        warn.append(f"참조 음성이 {info.duration:.1f}초로 길다(길면 느려지고 오히려 덜 닮을 수 있다. 3~10초 권장).")
    if info.channels != 1:
        warn.append("스테레오다. 모노가 안전하다.")
    return warn


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="voice.json 만들기")
    ap.add_argument("--id", required=True, help="목소리 이름(폴더 이름). 예: gwangpo, gwangpo-calm")
    ap.add_argument("--name", help="화면에 보일 이름")
    ap.add_argument("--engine", default="mossnano", choices=list(PRESETS),
                    help="CPU 전용 PC면 mossnano(기본) 또는 qwen3cpp. GPU가 있으면 qwen3·voxcpm")
    ap.add_argument("--voices", default="voices", help="목소리 폴더 루트")
    ap.add_argument("--dataset", help="content-voice-dataset 결과 폴더(ref.wav/ref.txt 를 가져온다)")
    ap.add_argument("--ref", help="참조 음성 파일(데이터셋 대신)")
    ap.add_argument("--ref-text", dest="ref_text", help="참조 음성에서 실제로 말한 문장")
    ap.add_argument("--model", help="엔진 모델 id 또는 체크포인트 폴더")
    ap.add_argument("--set", action="append", default=[], help="voice.json 에 넣을 값 key=value (JSON 값 가능)")
    ap.add_argument("--consent", default="본인 목소리", help="누구의 목소리이고 사용 허락이 있는지")
    ap.add_argument("--test", action="store_true", help="시험 문장을 실제로 만들어 본다")
    ap.add_argument("--engine-override", dest="engine_override", help="시험만 다른 엔진으로(예: dummy)")
    a = ap.parse_args(argv)

    vdir = Path(a.voices) / a.id
    vdir.mkdir(parents=True, exist_ok=True)
    vpath = vdir / "voice.json"
    version = 1
    if vpath.exists():
        old = json.loads(vpath.read_text(encoding="utf-8"))
        version = int(old.get("version", 1)) + 1
        shutil.copy(vpath, vdir / f"voice.v{old.get('version', 1)}.json")

    ref, ref_text = a.ref, a.ref_text
    if a.dataset:
        ds = Path(a.dataset)
        ref = ref or str(ds / "ref.wav")
        if not ref_text and (ds / "ref.txt").exists():
            ref_text = (ds / "ref.txt").read_text(encoding="utf-8").strip()
    voice = {"id": a.id, "name": a.name or a.id, "engine": a.engine, **json.loads(json.dumps(PRESETS[a.engine]))}
    warnings = []
    if ref:
        src = Path(ref)
        if not src.exists():
            sys.exit(f"참조 음성이 없습니다: {src}")
        dst = vdir / f"ref{src.suffix.lower()}"
        if src.resolve() != dst.resolve():
            shutil.copy(src, dst)
        voice["ref_audio"] = dst.name
        warnings += check_ref(dst)
    elif a.engine in ("mossnano", "qwen3", "gptsovits") and voice.get("mode", "clone") == "clone":
        sys.exit("이 엔진의 복제 모드에는 참조 음성(--dataset 또는 --ref)이 필요합니다.")
    if ref_text:
        voice["ref_text"] = ref_text
    elif ref and a.engine not in ("mossnano", "dummy"):
        warnings.append("참조 음성의 문장(--ref-text)이 없다. 문장을 주면 훨씬 닮게 복제된다.")
    if a.model:
        voice["model"] = a.model
    for kv in a.set:
        k, _, v = kv.partition("=")
        try:
            voice[k] = json.loads(v)
        except json.JSONDecodeError:
            voice[k] = v
    voice.update(version=version, created=date.today().isoformat(), consent=a.consent)
    vpath.write_text(json.dumps(voice, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"만듦: {vpath} (version {version})")
    for w in warnings:
        print("  ! " + w)

    if a.test:
        from gwangpo_tts.engines import load_voice, make_engine
        from gwangpo_tts.textnorm_ko import normalize
        sdir = vdir / "samples"
        sdir.mkdir(exist_ok=True)
        t0 = time.time()
        eng = make_engine(load_voice(vpath), a.engine_override)
        print(f"엔진 불러오기 {time.time() - t0:.1f}s")
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.reset_peak_memory_stats()
        except ImportError:
            torch = None
        total_audio = total_time = 0.0
        for i, s in enumerate(TEST_SENTENCES, 1):
            t = time.time()
            audio, sr = eng.synth(normalize(s), 1234)
            dt = time.time() - t
            sf.write(str(sdir / f"test{i}.wav"), audio, sr)
            total_audio += len(audio) / sr
            total_time += dt
            print(f"  test{i}.wav  {len(audio) / sr:5.2f}s 음성 / {dt:5.2f}s 걸림")
        rtf = total_time / max(total_audio, 1e-6)
        print(f"RTF {rtf:.2f} (1보다 작으면 실시간보다 빠름). 10분 대본 ≈ {rtf * 10:.0f}분, 1시간 대본 ≈ {rtf * 60:.0f}분")
        if torch is not None and torch.cuda.is_available():
            print(f"GPU 최대 메모리 {torch.cuda.max_memory_allocated() / 2**30:.1f} GB")
        print(f"들어 보기: {sdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
