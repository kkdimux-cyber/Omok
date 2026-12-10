"""광포 보이스 · 파인튜닝 실행기 (Qwen3-TTS 단일 화자 SFT / VoxCPM2 LoRA).

  python finetune.py qwen3  --dataset dataset/ --repo work/Qwen3-TTS --out voices/gwangpo-ft [--dry-run]
  python finetune.py voxcpm --dataset dataset/ --repo work/VoxCPM --pretrained models/VoxCPM2 --out voices/gwangpo-lora [--dry-run]

공식 저장소의 학습 스크립트를 그대로 부르고, 끝나면 체크포인트마다 voice.json 을 만들어 bakeoff.py 로 비교할 수 있게 한다.
기본값은 공식 문서의 소량 데이터 예시를 따른다(Qwen3: batch 2, lr 2e-5, 3 epoch / VoxCPM: LoRA r=32, 1000 step).
--dry-run 은 실행할 명령과 만들 설정만 보여 준다. GPU 학습은 몇십 분~몇 시간 걸리니 사용자에게 먼저 알린다.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

REPOS = {"qwen3": "https://github.com/QwenLM/Qwen3-TTS.git", "voxcpm": "https://github.com/OpenBMB/VoxCPM.git"}


def run(cmd: list[str], cwd: Path | None, dry: bool) -> None:
    print(("[dry-run] " if dry else "$ ") + (f"(cd {cwd} && " if cwd else "") + " ".join(shlex.quote(c) for c in cmd) + (")" if cwd else ""), flush=True)
    if not dry:
        subprocess.run(cmd, cwd=cwd, check=True)


def ensure_repo(kind: str, repo: Path, dry: bool) -> None:
    if not (repo / ".git").exists() and not repo.exists():
        run(["git", "clone", "--depth", "1", REPOS[kind], str(repo)], None, dry)


def write_voice(path: Path, voice: dict, dry: bool) -> None:
    print(("[dry-run] " if dry else "") + f"voice.json → {path}")
    if not dry:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(voice, ensure_ascii=False, indent=1), encoding="utf-8")


def qwen3(a) -> None:
    ds, repo, out = Path(a.dataset).resolve(), Path(a.repo).resolve(), Path(a.out).resolve()
    raw = ds / "exports" / "qwen3_train_raw.jsonl"
    if not raw.exists() and not a.dry_run:
        sys.exit(f"{raw} 가 없습니다. content-voice-dataset 으로 먼저 데이터셋을 만드세요.")
    ensure_repo("qwen3", repo, a.dry_run)
    ft = repo / "finetuning"
    work = out / "train"
    if not a.dry_run:
        work.mkdir(parents=True, exist_ok=True)
    codes = work / "train_with_codes.jsonl"
    run([sys.executable, "prepare_data.py", "--device", a.device, "--tokenizer_model_path", "Qwen/Qwen3-TTS-Tokenizer-12Hz",
         "--input_jsonl", str(raw), "--output_jsonl", str(codes)], ft, a.dry_run)
    run([sys.executable, "sft_12hz.py", "--init_model_path", a.model, "--output_model_path", str(work / "ckpt"),
         "--train_jsonl", str(codes), "--batch_size", str(a.batch), "--lr", str(a.lr),
         "--num_epochs", str(a.epochs), "--speaker_name", a.speaker], ft, a.dry_run)
    ckpts = sorted((work / "ckpt").glob("checkpoint-epoch-*"), key=lambda p: int(re.sub(r"\D", "", p.name) or 0)) \
        if not a.dry_run else [work / "ckpt" / f"checkpoint-epoch-{i}" for i in range(a.epochs)]
    for c in ckpts:
        write_voice(out / c.name / "voice.json", {
            "id": out.name, "name": f"{out.name} {c.name}", "engine": "qwen3", "mode": "finetuned",
            "model": str(c), "speaker": a.speaker, "language": "Korean", "license": "Apache-2.0 (Qwen3-TTS)",
            "consent": "본인 목소리", "trained_from": str(raw)}, a.dry_run)
    print("\n다음: bakeoff.py 로 에폭별 voice.json 과 제로샷 목소리를 비교해 가장 나은 것을 고른다(뒤 에폭이 늘 낫지는 않다: 과적합).")


def voxcpm(a) -> None:
    ds, repo, out = Path(a.dataset).resolve(), Path(a.repo).resolve(), Path(a.out).resolve()
    manifest = ds / "exports" / "voxcpm_train.jsonl"
    if not manifest.exists() and not a.dry_run:
        sys.exit(f"{manifest} 가 없습니다. content-voice-dataset 으로 먼저 데이터셋을 만드세요.")
    if not a.pretrained:
        sys.exit("--pretrained 에 VoxCPM2 가중치를 받아 둔 로컬 폴더를 준다 "
                 "(예: huggingface-cli download openbmb/VoxCPM2 --local-dir models/VoxCPM2 — 명령은 huggingface_hub 문서로 확인).")
    ensure_repo("voxcpm", repo, a.dry_run)
    tpl = repo / "conf" / "voxcpm_v2" / "voxcpm_finetune_lora.yaml"
    save = out / "lora"
    cfg_text = tpl.read_text(encoding="utf-8") if tpl.exists() else (
        "pretrained_path: X\ntrain_manifest: X\nsave_path: X\ntensorboard: X\nnum_iters: 1000\nmax_steps: 1000\n")
    repl = {"pretrained_path": str(Path(a.pretrained).resolve()), "train_manifest": str(manifest),
            "save_path": str(save), "tensorboard": str(out / "logs"),
            "num_iters": str(a.iters), "max_steps": str(a.iters)}
    for k, v in repl.items():
        cfg_text = re.sub(rf"^{k}:.*$", f"{k}: {v}", cfg_text, flags=re.M)
    cfg = out / "voxcpm_finetune_lora.yaml"
    print(("[dry-run] " if a.dry_run else "") + f"설정 → {cfg}")
    if a.dry_run:
        print("\n".join("    " + ln for ln in cfg_text.splitlines() if ln.split(":")[0] in repl))
    else:
        out.mkdir(parents=True, exist_ok=True)
        cfg.write_text(cfg_text, encoding="utf-8")
    run([sys.executable, "scripts/train_voxcpm_finetune.py", "--config_path", str(cfg)], repo, a.dry_run)
    ref = ds / "ref.wav"
    ref_text = (ds / "ref.txt").read_text(encoding="utf-8").strip() if (ds / "ref.txt").exists() else None
    voice = {"id": out.name, "name": f"{out.name} LoRA", "engine": "voxcpm", "model": str(Path(a.pretrained).resolve()),
             "lora_path": str(save), "ref_audio": str(ref), "params": {"cfg_value": 2.0, "inference_timesteps": 10},
             "license": "Apache-2.0 (VoxCPM2)", "consent": "본인 목소리", "trained_from": str(manifest)}
    if ref_text:
        voice["ref_text"] = ref_text
    write_voice(out / "voice.json", voice, a.dry_run)
    print("\n다음: save_path 안에 단계별 체크포인트가 여러 개면 lora_path 를 바꿔 가며 bakeoff.py 로 비교한다.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="광포 보이스 파인튜닝")
    sub = ap.add_subparsers(dest="kind", required=True)
    q = sub.add_parser("qwen3", help="Qwen3-TTS 단일 화자 SFT")
    q.add_argument("--model", default="Qwen/Qwen3-TTS-12Hz-1.7B-Base", help="0.6B-Base 는 GPU 메모리가 적을 때")
    q.add_argument("--speaker", default="gwangpo")
    q.add_argument("--epochs", type=int, default=3)
    q.add_argument("--lr", type=float, default=2e-5)
    q.add_argument("--batch", type=int, default=2)
    v = sub.add_parser("voxcpm", help="VoxCPM2 LoRA")
    v.add_argument("--pretrained", help="VoxCPM2 가중치 로컬 폴더")
    v.add_argument("--iters", type=int, default=1000)
    for p in (q, v):
        p.add_argument("--dataset", required=True)
        p.add_argument("--repo", required=True, help="공식 저장소를 둘(또는 이미 있는) 폴더")
        p.add_argument("--out", required=True, help="결과 목소리 폴더 (voices/<id>)")
        p.add_argument("--device", default="cuda:0")
        p.add_argument("--dry-run", dest="dry_run", action="store_true")
    a = ap.parse_args(argv)
    {"qwen3": qwen3, "voxcpm": voxcpm}[a.kind](a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
