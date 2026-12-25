from __future__ import annotations

import gc
import importlib.util
import shutil
import sys
from typing import Any

import httpx

from pt_audio_assistant.config import settings
from pt_audio_assistant.models import LocalAIEngineStatus


class LocalAIManager:
    """Probes optional local AI runtimes without loading heavy ML weights into RAM at startup."""

    def __init__(self) -> None:
        self._loaded_handles: dict[str, Any] = {}

    def register_loaded(self, name: str, obj: Any) -> None:
        self._loaded_handles[name] = obj

    def unload_all(self) -> list[str]:
        released = list(self._loaded_handles.keys())
        self._loaded_handles.clear()
        gc.collect()
        if "torch" in sys.modules:
            try:
                torch = sys.modules["torch"]
                if hasattr(torch, "cuda") and torch.cuda.is_available():
                    torch.cuda.empty_cache()
                if hasattr(torch, "mps") and hasattr(torch.mps, "empty_cache"):
                    torch.mps.empty_cache()
            except Exception:
                pass
        return released

    def probe_ollama(self) -> LocalAIEngineStatus:
        running = False
        models: list[str] = []
        detail = f"Endpoint: {settings.ollama_url}"
        try:
            with httpx.Client(timeout=1.2) as client:
                resp = client.get(f"{settings.ollama_url}/api/tags")
                if resp.status_code == 200:
                    running = True
                    models = [m.get("name", "") for m in resp.json().get("models", [])]
                    detail = (
                        f"Models: {', '.join(models[:4])}"
                        if models
                        else "Running (no models pulled yet)"
                    )
        except Exception:
            detail = "Ollama offline (optional — rule/DSP engines still work fully offline)"
        installed = running or shutil.which("ollama") is not None
        return LocalAIEngineStatus(
            name="Ollama Local LLM",
            installed=installed,
            running=running,
            loaded=running,
            detail=detail,
            install_hint="Install Ollama from https://ollama.com and run `ollama pull qwen2.5:3b`",
        )

    def probe_all(self) -> list[LocalAIEngineStatus]:
        whisper_ok = importlib.util.find_spec("faster_whisper") is not None
        demucs_ok = importlib.util.find_spec("demucs") is not None
        allin1_ok = importlib.util.find_spec("allin1") is not None
        ffmpeg_ok = shutil.which("ffmpeg") is not None

        return [
            self.probe_ollama(),
            LocalAIEngineStatus(
                name="Faster-Whisper",
                installed=whisper_ok,
                running=whisper_ok,
                loaded="faster_whisper" in self._loaded_handles,
                detail="Word-level lyric transcription & search" if whisper_ok else "Not installed (timed SRT/LRC/JSON import works without it)",
                install_hint='pip install -e ".[ai]"',
            ),
            LocalAIEngineStatus(
                name="Demucs Stem Separator",
                installed=demucs_ok,
                running=demucs_ok,
                loaded=False,
                detail="Runs in isolated subprocess (RAM freed automatically)" if demucs_ok else "Not installed (optional add-on)",
                install_hint='pip install -e ".[ai]"',
            ),
            LocalAIEngineStatus(
                name="AllIn1 Song Structure",
                installed=allin1_ok,
                running=allin1_ok,
                loaded="allin1" in self._loaded_handles,
                detail="Neural section labeling active" if allin1_ok else "Using fast native DSP novelty segmentation",
                install_hint="pip install allin1",
            ),
            LocalAIEngineStatus(
                name="FFmpeg",
                installed=ffmpeg_ok,
                running=ffmpeg_ok,
                loaded=False,
                detail="MP3 320k preview export ready" if ffmpeg_ok else "Not installed (WAV exports & QC work natively)",
                install_hint="macOS: brew install ffmpeg | Windows: winget install Gyan.FFmpeg",
            ),
        ]


ai_manager = LocalAIManager()
