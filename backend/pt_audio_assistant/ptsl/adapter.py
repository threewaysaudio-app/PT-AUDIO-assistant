from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal, Optional

from pt_audio_assistant.models import (
    MemoryLocationInfo,
    ProbeReport,
    SessionInfo,
    TrackInfo,
)


def format_seconds_to_minsec(seconds: float) -> str:
    """Format seconds into Pro Tools Min:Secs string (MM:SS.mmm)."""
    sec = max(0.0, float(seconds))
    mins = int(sec // 60)
    rem = sec - mins * 60
    return f"{mins}:{rem:06.3f}"


def parse_time_to_seconds(value: str) -> float:
    """Parse Pro Tools Min:Secs (M:SS.mmm) or TimeCode (HH:MM:SS:FF) to seconds."""
    raw = (value or "").strip()
    if not raw:
        return 0.0
    parts = raw.split(":")
    try:
        if len(parts) == 4:
            hh, mm, ss, ff = int(parts[0]), int(parts[1]), int(parts[2]), float(parts[3])
            return hh * 3600 + mm * 60 + ss + ff / 30.0
        if len(parts) == 3:
            hh, mm, ss = int(parts[0]), int(parts[1]), float(parts[2])
            return hh * 3600 + mm * 60 + ss
        if len(parts) == 2:
            mm, ss = int(parts[0]), float(parts[1])
            return mm * 60 + ss
        return float(raw)
    except ValueError:
        return 0.0


class PTSLError(RuntimeError):
    """Normalized exception raised by live or mock PTSL adapters."""


class PTSLAdapter(ABC):
    backend_name: Literal["live", "mock"]
    host: str
    port: int

    @abstractmethod
    def is_connected(self) -> bool: ...

    @abstractmethod
    def get_ptsl_version(self) -> str: ...

    @abstractmethod
    def probe(self) -> ProbeReport: ...

    @abstractmethod
    def get_session_info(self) -> SessionInfo: ...

    @abstractmethod
    def get_track_list(self) -> list[TrackInfo]: ...

    @abstractmethod
    def get_memory_locations(self) -> list[MemoryLocationInfo]: ...

    @abstractmethod
    def create_session(
        self, name: str, path: str, sample_rate: int = 48000, bit_depth: int = 24
    ) -> None: ...

    @abstractmethod
    def save_session(self) -> None: ...

    @abstractmethod
    def save_session_as(self, path: str, name: str) -> None: ...

    @abstractmethod
    def import_audio(
        self, file_paths: list[str], timecode: str = "00:00:00:00"
    ) -> None: ...

    @abstractmethod
    def import_session_data(self, template_ptx_path: str) -> None: ...

    @abstractmethod
    def rename_track(self, old_name: str, new_name: str) -> None: ...

    @abstractmethod
    def set_track_mute(self, track_names: list[str], muted: bool) -> None: ...

    @abstractmethod
    def set_track_solo(self, track_names: list[str], soloed: bool) -> None: ...

    @abstractmethod
    def set_track_hidden(self, track_names: list[str], hidden: bool) -> None: ...

    @abstractmethod
    def set_track_inactive(self, track_names: list[str], inactive: bool) -> None: ...

    @abstractmethod
    def create_memory_location(
        self,
        name: str,
        start_time: str,
        *,
        end_time: str = "",
        number: Optional[int] = None,
        comments: str = "",
        color_index: Optional[int] = None,
    ) -> MemoryLocationInfo: ...

    @abstractmethod
    def select_memory_location(self, number: int) -> None: ...

    @abstractmethod
    def set_timeline_selection(self, in_time: str, out_time: Optional[str] = None) -> None: ...

    @abstractmethod
    def get_timeline_selection(self) -> tuple[str, str]: ...

    @abstractmethod
    def toggle_play(self) -> str: ...

    @abstractmethod
    def undo(self, depth: int = 1) -> dict: ...

    @abstractmethod
    def redo(self, depth: int = 1) -> dict: ...

    @abstractmethod
    def export_session_text(self) -> str: ...

    @abstractmethod
    def export_mix(
        self,
        base_name: str,
        output_dir: str,
        *,
        sample_rate: int = 48000,
        bit_depth: int = 24,
        source_stems_dir: Optional[str] = None,
        mute_track_names: Optional[list[str]] = None,
    ) -> str: ...

    @abstractmethod
    def close(self) -> None: ...
