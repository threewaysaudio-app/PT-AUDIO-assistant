from __future__ import annotations

import json
from typing import Any, Optional

import httpx

from pt_audio_assistant.config import settings


def generate_json(
    prompt: str,
    *,
    system: str = "",
    timeout: float = 12.0,
) -> Optional[dict[str, Any]]:
    """Call local Ollama API expecting JSON output. Returns None if offline or invalid."""
    try:
        payload: dict[str, Any] = {
            "model": settings.ollama_model,
            "prompt": prompt,
            "format": "json",
            "stream": False,
        }
        if system:
            payload["system"] = system
        with httpx.Client(timeout=httpx.Timeout(timeout, connect=1.5)) as client:
            resp = client.post(f"{settings.ollama_url}/api/generate", json=payload)
        if resp.status_code != 200:
            return None
        raw = resp.json().get("response", "{}")
        return json.loads(raw)
    except Exception:
        return None


def generate_text(
    prompt: str,
    *,
    system: str = "",
    timeout: float = 12.0,
) -> Optional[str]:
    try:
        payload: dict[str, Any] = {
            "model": settings.ollama_model,
            "prompt": prompt,
            "stream": False,
        }
        if system:
            payload["system"] = system
        with httpx.Client(timeout=httpx.Timeout(timeout, connect=1.5)) as client:
            resp = client.post(f"{settings.ollama_url}/api/generate", json=payload)
        if resp.status_code != 200:
            return None
        return str(resp.json().get("response", "")).strip() or None
    except Exception:
        return None
