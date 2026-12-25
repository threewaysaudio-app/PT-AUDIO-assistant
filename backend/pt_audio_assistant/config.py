from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PT_ASSISTANT_",
        env_file=".env",
        extra="ignore",
    )

    ptsl_host: str = "127.0.0.1"
    ptsl_port: int = 31416
    ptsl_mode: Literal["auto", "live", "mock"] = "auto"
    ptsl_company_name: str = "Three Ways Audio"
    ptsl_app_name: str = "PT Audio Assistant"

    server_host: str = "0.0.0.0"
    server_port: int = 8765

    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"

    data_dir: Path = REPO_ROOT / ".pt_assistant_data"
    frontend_dist_dir: Path = REPO_ROOT / "frontend" / "dist"

    target_rms_dbfs: float = -18.0
    target_peak_dbfs: float = -12.0

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "demo_multitracks").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "prepped_stems").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "deliverables").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "separated").mkdir(parents=True, exist_ok=True)


settings = Settings()
