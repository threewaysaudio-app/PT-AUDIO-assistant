from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path


def separate_stems_subprocess(
    audio_path: str | Path,
    output_dir: str | Path,
    *,
    model_name: str = "htdemucs",
) -> dict:
    """
    Run Demucs in an isolated subprocess so 100% of GPU/RAM is reclaimed by the OS
    as soon as stem separation completes.
    """
    src = Path(audio_path)
    if not src.is_file():
        raise FileNotFoundError(f"Input audio file not found: {src}")

    if importlib.util.find_spec("demucs") is None:
        return {
            "ok": False,
            "stems": [],
            "message": 'Demucs is not installed in this Python environment. Install optional AI extras with: pip install -e ".[ai]"',
            "install_command": 'pip install -e ".[ai]"',
        }

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "demucs",
        "-n",
        model_name,
        "-o",
        str(out),
        str(src),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        return {
            "ok": False,
            "stems": [],
            "message": f"Demucs exited with code {proc.returncode}: {proc.stderr.strip()[:400]}",
        }

    stem_dir = out / model_name / src.stem
    stems = sorted(str(p) for p in stem_dir.glob("*.wav")) if stem_dir.is_dir() else []
    return {
        "ok": True,
        "stems": stems,
        "message": f"Separated {len(stems)} stems using {model_name}. Memory reclaimed.",
    }
