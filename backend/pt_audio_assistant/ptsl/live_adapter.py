from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from pt_audio_assistant.models import (
    MemoryLocationInfo,
    ProbeCheckItem,
    ProbeReport,
    SessionInfo,
    TrackInfo,
)
from pt_audio_assistant.ptsl.adapter import PTSLAdapter, PTSLError


def _enum_name(enum_cls: Any, value: Any) -> str:
    try:
        return enum_cls.Name(value)
    except Exception:
        return str(value)


def _attr_bool(track_attrs: Any, field: str, default: bool = False) -> bool:
    """Decode PTSL TrackAttributeState enum to bool cleanly."""
    if track_attrs is None:
        return default
    raw = getattr(track_attrs, field, None)
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    # TrackAttributeState: 0 Unknown, 1 None, 2 SetExplicitly, 3 SetImplicitly, 4 Both
    return int(raw) in (2, 3, 4)


def _proto_to_dict(obj: Any) -> dict:
    """Convert protobuf responses (e.g. Undo/Redo) into JSON-serializable dicts."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    try:
        from google.protobuf.json_format import MessageToDict

        return MessageToDict(obj, preserving_proto_field_name=True)
    except Exception:
        return {"raw": str(obj)}


def _detect_timeline_location_type(time_str: str, pb2: Any) -> int:
    """Infer PTSL TimelineLocationType from a formatted location string."""
    s = (time_str or "").strip()
    if s.isdigit():
        return pb2.TLType_Samples
    if "|" in s:
        return pb2.TLType_BarsBeats
    if len(s.split(":")) == 4:
        return pb2.TLType_TimeCode
    return pb2.TLType_MinSecs


def _query_export_mix_sources(engine: Any, source_type: int) -> list[str]:
    """Query valid ExportMix source names for the given EM_SourceType."""
    try:
        from ptsl.ops import Operation

        class CId_GetExportMixSourceList(Operation):
            pass

        op = CId_GetExportMixSourceList(type=source_type)
        engine.client.run(op)
        return list(getattr(op.response, "source_list", []) or [])
    except Exception:
        return []


def _resolve_export_mix_source(engine: Any, pb2: Any) -> Any:
    """Resolve the active ExportMix source matching Pro Tools 2026.11's source list."""
    try:
        monitor_path = (engine.get_monitor_output_path() or "").strip()
    except Exception:
        monitor_path = ""

    outputs = _query_export_mix_sources(engine, pb2.EMSType_Output)
    phys_outs = _query_export_mix_sources(engine, pb2.EMSType_PhysicalOut)
    buses = _query_export_mix_sources(engine, pb2.EMSType_Bus)

    if monitor_path and monitor_path in outputs:
        return pb2.EM_SourceInfo(source_type=pb2.EMSType_Output, name=monitor_path)
    if outputs:
        return pb2.EM_SourceInfo(source_type=pb2.EMSType_Output, name=outputs[0])
    if monitor_path and monitor_path in phys_outs:
        return pb2.EM_SourceInfo(source_type=pb2.EMSType_PhysicalOut, name=monitor_path)
    if phys_outs:
        return pb2.EM_SourceInfo(source_type=pb2.EMSType_PhysicalOut, name=phys_outs[0])
    if buses:
        return pb2.EM_SourceInfo(source_type=pb2.EMSType_Bus, name=buses[0])
    return pb2.EM_SourceInfo(
        source_type=pb2.EMSType_Output,
        name=monitor_path or "Main Out 1-2",
    )


def _diagnose_error(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if "connection refused" in low or "failed to connect" in low or "unavailable" in low:
        return (
            "PTSL gRPC server unreachable. Ensure Pro Tools 2026.11 is running "
            "and nothing blocks localhost:31416."
        )
    if "no session" in low or "pt_noopenedsession" in low:
        return "Pro Tools is running, but no session is currently open."
    if "version" in low or "mismatch" in low:
        return (
            "PTSL protocol mismatch between py-ptsl and Pro Tools 2026.11. "
            "Upgrade py-ptsl (`pip install -U py-ptsl`) or supply matching PTSL.proto."
        )
    if "register" in low or "unregistered" in low:
        return "Connection not registered with Pro Tools. Restart Pro Tools or reconnect."
    return "Inspect command error message and verify Pro Tools 2026.11 is idle (no modal dialog)."


class LivePTSLAdapter(PTSLAdapter):
    """Thread-safe wrapper around py-ptsl 602+ for Pro Tools 2026.11 on localhost:31416."""

    backend_name = "live"

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 31416,
        company_name: str = "Three Ways Audio",
        app_name: str = "PT Audio Assistant",
    ):
        self.host = host
        self.port = port
        self.company_name = company_name
        self.app_name = app_name
        self._lock = threading.RLock()
        self._engine: Any = None
        self._connected = False
        self._last_error: Optional[str] = None

    def _ensure_engine(self) -> Any:
        with self._lock:
            if self._engine is not None and self._connected:
                return self._engine
            try:
                import ptsl

                address = f"{self.host}:{self.port}"
                self._engine = ptsl.Engine(
                    company_name=self.company_name,
                    application_name=self.app_name,
                    address=address,
                )
                self._connected = True
                self._last_error = None
                return self._engine
            except Exception as exc:
                self._connected = False
                self._engine = None
                self._last_error = str(exc)
                raise PTSLError(f"Failed to connect to Pro Tools PTSL at {self.host}:{self.port}: {exc}") from exc

    def _call(self, fn: Callable[[Any], Any]) -> Any:
        with self._lock:
            engine = self._ensure_engine()
            try:
                return fn(engine)
            except PTSLError:
                raise
            except Exception as exc:
                msg = str(exc)
                if "unavailable" in msg.lower() or "connection" in msg.lower():
                    self._connected = False
                    self._engine = None
                self._last_error = msg
                raise PTSLError(msg) from exc

    def is_connected(self) -> bool:
        try:
            self._call(lambda e: e.host_ready_check())
            return True
        except Exception:
            return False

    def get_ptsl_version(self) -> str:
        def _run(engine: Any) -> str:
            from ptsl import ops

            op = ops.CId_GetPTSLVersion()
            engine.client.run(op)
            resp = op.response
            major = getattr(resp, "version", 0)
            minor = getattr(resp, "version_minor", 0)
            rev = getattr(resp, "version_revision", 0)
            if major >= 2025:
                return f"{major}.{minor}.{rev}"
            return str(major)

        return self._call(_run)

    def probe(self) -> ProbeReport:
        checks: list[ProbeCheckItem] = []

        def _run_check(name: str, fn: Callable[[], Any]) -> None:
            t0 = time.perf_counter()
            try:
                val = fn()
                latency = round((time.perf_counter() - t0) * 1000.0, 2)
                checks.append(ProbeCheckItem(command=name, ok=True, latency_ms=latency, value=val))
            except Exception as exc:
                latency = round((time.perf_counter() - t0) * 1000.0, 2)
                checks.append(
                    ProbeCheckItem(
                        command=name,
                        ok=False,
                        latency_ms=latency,
                        error=str(exc),
                        diagnosis=_diagnose_error(exc),
                    )
                )

        ptsl_ver = ""
        _run_check("HostReadyCheck", lambda: self._call(lambda e: e.host_ready_check() or "ready"))

        def _ver() -> str:
            nonlocal ptsl_ver
            ptsl_ver = self.get_ptsl_version()
            return ptsl_ver

        _run_check("GetPTSLVersion", _ver)
        _run_check("GetSessionName", lambda: self._call(lambda e: e.session_name()))
        _run_check("GetSessionSampleRate", lambda: self._call(lambda e: e.session_sample_rate()))
        _run_check("GetTransportState", lambda: self._call(lambda e: e.transport_state()))
        _run_check("GetTrackList", lambda: len(self.get_track_list()))
        _run_check("GetMemoryLocations", lambda: len(self.get_memory_locations()))
        _run_check("GetTimelineSelection", lambda: list(self.get_timeline_selection()))

        passed = sum(1 for c in checks if c.ok)
        return ProbeReport(
            backend="live",
            host=self.host,
            port=self.port,
            ptsl_version=ptsl_ver,
            passed=passed,
            failed=len(checks) - passed,
            checks=checks,
        )

    def get_session_info(self) -> SessionInfo:
        from ptsl import PTSL_pb2

        def _run(engine: Any) -> SessionInfo:
            name = engine.session_name()
            path = engine.session_path()
            sr = engine.session_sample_rate() or 48000
            try:
                audio_fmt = _enum_name(PTSL_pb2.SessionAudioFormat, engine.session_audio_format())
            except Exception:
                audio_fmt = "WAVE"
            try:
                length = engine.session_length()
            except Exception:
                length = "00:00:00:00"
            try:
                start_time = engine.session_start_time()
            except Exception:
                start_time = "00:00:00:00"
            try:
                transport = engine.transport_state()
            except Exception:
                transport = "TS_TransportStopped"
            try:
                tl_in, tl_out = engine.get_timeline_selection()
            except Exception:
                tl_in, tl_out = "00:00:00:00", "00:00:00:00"
            try:
                counter_info = engine.get_main_counter_format()
                main_counter = str(counter_info.get("current_setting", "TLType_MinSecs"))
            except Exception:
                main_counter = "TLType_MinSecs"
            try:
                monitor = engine.get_monitor_output_path()
            except Exception:
                monitor = "Main Out 1-2"
            tracks = self._normalize_tracks(engine.track_list() or [])
            try:
                markers = engine.get_memory_locations() or []
            except Exception:
                markers = []
            return SessionInfo(
                name=name,
                path=path,
                sample_rate=int(sr),
                bit_depth="24-bit",
                audio_format=audio_fmt,
                length=length,
                start_time=start_time,
                transport_state=transport,
                timeline_in=tl_in,
                timeline_out=tl_out,
                main_counter_format=main_counter,
                monitor_output_path=monitor,
                track_count=len(tracks),
                marker_count=len(markers),
            )

        return self._call(_run)

    @staticmethod
    def _normalize_tracks(raw_tracks: Any) -> list[TrackInfo]:
        from ptsl import PTSL_pb2

        # Handle known PTSL errata where empty track list can arrive as {}
        if not raw_tracks or isinstance(raw_tracks, dict):
            return []
        result: list[TrackInfo] = []
        for idx, t in enumerate(raw_tracks):
            attrs = getattr(t, "track_attributes", None)
            result.append(
                TrackInfo(
                    name=getattr(t, "name", f"Track {idx+1}"),
                    track_type=_enum_name(PTSL_pb2.TrackType, getattr(t, "type", 0)),
                    track_format=_enum_name(PTSL_pb2.TrackFormat, getattr(t, "format", 0)),
                    track_id=getattr(t, "id", ""),
                    index=getattr(t, "index", idx),
                    color=getattr(t, "color", ""),
                    parent_folder_name=getattr(t, "parent_folder_name", ""),
                    is_muted=_attr_bool(attrs, "is_muted"),
                    is_soloed=_attr_bool(attrs, "is_soloed"),
                    is_hidden=_attr_bool(attrs, "is_hidden"),
                    is_inactive=_attr_bool(attrs, "is_inactive"),
                    is_record_enabled=_attr_bool(attrs, "is_record_enabled"),
                    is_frozen=_attr_bool(attrs, "is_frozen"),
                    contains_clips=_attr_bool(attrs, "contains_clips", default=True),
                    contains_automation=_attr_bool(attrs, "contains_automation"),
                )
            )
        return result

    def get_track_list(self) -> list[TrackInfo]:
        return self._call(lambda e: self._normalize_tracks(e.track_list()))

    def get_memory_locations(self) -> list[MemoryLocationInfo]:
        from ptsl import PTSL_pb2

        def _run(engine: Any) -> list[MemoryLocationInfo]:
            raw = engine.get_memory_locations() or []
            if isinstance(raw, dict):
                return []
            items: list[MemoryLocationInfo] = []
            for m in raw:
                items.append(
                    MemoryLocationInfo(
                        number=int(getattr(m, "number", 0)),
                        name=getattr(m, "name", ""),
                        start_time=getattr(m, "start_time", ""),
                        end_time=getattr(m, "end_time", ""),
                        time_properties=_enum_name(
                            PTSL_pb2.TimeProperties, getattr(m, "time_properties", 1)
                        ),
                        comments=getattr(m, "comments", ""),
                        color_index=getattr(m, "color_index", None),
                        reference=_enum_name(
                            PTSL_pb2.MemoryLocationReference, getattr(m, "reference", 2)
                        ),
                    )
                )
            return items

        return self._call(_run)

    def create_session(
        self, name: str, path: str, sample_rate: int = 48000, bit_depth: int = 24
    ) -> None:
        def _run(engine: Any) -> None:
            builder = engine.create_session(name, str(Path(path)))
            builder.wave_format()
            builder.sample_rate(sample_rate)
            builder.bit_depth(bit_depth)
            builder.stereo_io_settings()
            builder.create()

        self._call(_run)

    def save_session(self) -> None:
        self._call(lambda e: e.save_session())

    def save_session_as(self, path: str, name: str) -> None:
        self._call(lambda e: e.save_session_as(str(Path(path)), name))

    def import_audio(
        self, file_paths: list[str], timecode: str = "00:00:00:00"
    ) -> None:
        from ptsl import PTSL_pb2

        norm_paths = [str(Path(p)) for p in file_paths]

        def _run(engine: Any) -> None:
            engine.import_audio(
                file_list=norm_paths,
                audio_operations=PTSL_pb2.AOperations_CopyAudio,
                audio_destination=PTSL_pb2.MD_NewTrack,
                audio_location=PTSL_pb2.ML_Spot,
                timecode=timecode,
                location_type=PTSL_pb2.SLType_Start,
                location_options=PTSL_pb2.TOOptions_MinSecs,
            )

        self._call(_run)

    def import_session_data(self, template_ptx_path: str) -> None:
        def _run(engine: Any) -> None:
            builder = engine.import_data(str(Path(template_ptx_path)))
            builder.import_as_new_tracks()
            builder.copy_from_source_audio()
            builder.import_data()

        self._call(_run)

    def rename_track(self, old_name: str, new_name: str) -> None:
        self._call(lambda e: e.rename_target_track(old_name, new_name))

    def set_track_mute(self, track_names: list[str], muted: bool) -> None:
        if not track_names:
            return
        self._call(lambda e: e.set_track_mute_state(track_names, muted))

    def set_track_solo(self, track_names: list[str], soloed: bool) -> None:
        if not track_names:
            return
        self._call(lambda e: e.set_track_solo_state(track_names, soloed))

    def set_track_hidden(self, track_names: list[str], hidden: bool) -> None:
        if not track_names:
            return
        self._call(lambda e: e.set_track_hidden_state(track_names, hidden))

    def set_track_inactive(self, track_names: list[str], inactive: bool) -> None:
        if not track_names:
            return
        self._call(lambda e: e.set_track_inactive_state(track_names, inactive))

    def create_memory_location(
        self,
        name: str,
        start_time: str,
        *,
        end_time: str = "",
        number: Optional[int] = None,
        comments: str = "",
        color_index: Optional[int] = None,
    ) -> MemoryLocationInfo:
        from ptsl import PTSL_pb2

        existing = self.get_memory_locations()
        if number is None:
            used = {m.number for m in existing}
            number = max(used, default=0) + 1

        def _run(engine: Any) -> None:
            tp = PTSL_pb2.TP_Selection if end_time else PTSL_pb2.TP_Marker
            engine.create_memory_location(
                start_time=start_time,
                end_time=end_time or None,
                memory_number=number,
                name=name,
                time_properties=tp,
                reference=PTSL_pb2.MLR_Absolute,
                comments=comments,
                color_index=color_index,
            )

        self._call(_run)
        return MemoryLocationInfo(
            number=number,
            name=name,
            start_time=start_time,
            end_time=end_time,
            time_properties="Selection" if end_time else "Marker",
            comments=comments,
            color_index=color_index,
        )

    def select_memory_location(self, number: int) -> None:
        self._call(lambda e: e.select_memory_location(int(number)))

    def set_timeline_selection(self, in_time: str, out_time: Optional[str] = None) -> None:
        from ptsl import PTSL_pb2

        loc_type = _detect_timeline_location_type(in_time, PTSL_pb2)
        self._call(
            lambda e: e.set_timeline_selection(
                in_time=in_time,
                out_time=out_time or in_time,
                location_type=loc_type,
            )
        )

    def get_timeline_selection(self) -> tuple[str, str]:
        return self._call(lambda e: tuple(e.get_timeline_selection()))

    def toggle_play(self) -> str:
        self._call(lambda e: e.toggle_play_state())
        return self._call(lambda e: e.transport_state())

    def undo(self, depth: int = 1) -> dict:
        return self._call(lambda e: _proto_to_dict(e.undo(depth=depth)))

    def redo(self, depth: int = 1) -> dict:
        return self._call(lambda e: _proto_to_dict(e.redo(depth=depth)))

    def export_session_text(self) -> str:
        # Always write to temp file instead of ESI_String due to known PTSL errata.
        fd, tmp_path = tempfile.mkstemp(prefix="pt_info_", suffix=".txt")
        os.close(fd)
        try:
            def _run(engine: Any) -> None:
                builder = engine.export_session_as_text()
                builder.include_clip_list()
                builder.include_file_list()
                builder.include_markers()
                builder.utf8_encoding()
                builder.export_file(tmp_path)

            self._call(_run)
            raw = Path(tmp_path).read_bytes()
            for enc in ("utf-8", "utf-16", "latin-1"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace")
        finally:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass

    def export_mix(
        self,
        base_name: str,
        output_dir: str,
        *,
        sample_rate: int = 48000,
        bit_depth: int = 24,
        source_stems_dir: Optional[str] = None,
        mute_track_names: Optional[list[str]] = None,
    ) -> str:
        from ptsl import PTSL_pb2

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        sr_map = {
            44100: PTSL_pb2.SR_44100,
            48000: PTSL_pb2.SR_48000,
            88200: PTSL_pb2.SR_88200,
            96000: PTSL_pb2.SR_96000,
        }
        bd_map = {
            16: PTSL_pb2.Bit16,
            24: PTSL_pb2.Bit24,
            32: PTSL_pb2.Bit32Float,
        }

        def _run(engine: Any) -> str:
            sources = [_resolve_export_mix_source(engine, PTSL_pb2)]
            audio_info = PTSL_pb2.EM_AudioInfo(
                export_format=PTSL_pb2.EF_Interleaved,
                bit_depth=bd_map.get(bit_depth, PTSL_pb2.Bit24),
                sample_rate=sr_map.get(sample_rate, PTSL_pb2.SR_48000),
                delivery_format=PTSL_pb2.EM_DF_SingleFile,
            )
            video_info = PTSL_pb2.EM_VideoInfo(
                include_video=PTSL_pb2.TB_False,
                export_option=PTSL_pb2.VE_None,
            )
            location_info = PTSL_pb2.EM_LocationInfo(
                import_after_bounce=PTSL_pb2.TB_False,
                file_destination=PTSL_pb2.EM_FD_Directory,
                directory=str(out_dir),
            )
            dolby_info = PTSL_pb2.EM_DolbyAtmosInfo(
                add_first_frame_of_action=PTSL_pb2.TB_False,
            )
            engine.export_mix(
                base_name=base_name,
                file_type=PTSL_pb2.EMFType_WAV,
                sources=sources,
                audio_info=audio_info,
                video_info=video_info,
                location_info=location_info,
                dolby_atmos_info=dolby_info,
                offline_bounce=PTSL_pb2.TB_True,
            )
            expected = out_dir / f"{base_name}.wav"
            if expected.exists():
                return str(expected)
            matches = sorted(
                out_dir.glob(f"{base_name}*.wav"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if matches:
                return str(matches[0])
            return str(expected)

        return self._call(_run)

    def close(self) -> None:
        with self._lock:
            if self._engine is not None:
                try:
                    self._engine.close()
                except Exception:
                    pass
            self._engine = None
            self._connected = False
