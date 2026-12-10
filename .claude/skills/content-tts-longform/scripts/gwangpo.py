"""어느 폴더에서든 실행하는 진입점: python <이 스킬>/scripts/gwangpo.py synth --script ... --voice ...
(PYTHONPATH 를 따로 잡지 않아도 된다. Windows PowerShell 에서도 같다.)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gwangpo_tts.cli import main  # noqa: E402

raise SystemExit(main())
