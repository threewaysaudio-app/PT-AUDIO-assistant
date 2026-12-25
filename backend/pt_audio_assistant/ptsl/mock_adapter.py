from __future__ import annotations

import copy
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

from pt_audio_assistant.models import (
    MemoryLocationInfo,
    ProbeCheckItem,
    ProbeReport,
    SessionInfo,
    TrackInfo,
)
from pt_audio_assistant.ptsl.adapter import PTSLAdapter, PTSLError


def _default_tracks() -> list[TrackInfo]:
    specs = [
        ("DR_Kick_In", "AudioTrack", "Mono", False, False, True),
        ("DR_Snare_Top", "AudioTrack", "Mono", False, False, True),
        ("DR_Snare_Bot", "AudioTrack", "Mono", False, False, True),
        ("DR_OH", "AudioTrack", "Stereo", False, False, True),
        ("BS_808", "AudioTrack", "Mono", False, False, True),
        ("BS_DI", "AudioTrack", "Mono", False, False, True),
        ("GT_Ac_L", "AudioTrack", "Stereo", False, False, True),
        ("GT_Elec_R", "AudioTrack", "Stereo", False, False, True),
        ("KY_Rhodes", "AudioTrack", "Stereo", False, False, True),
        ("VX_Lead_Main", "AudioTrack", "Mono", False, False, True),
        ("VX_BGV_L", "AudioTrack", "Mono", False, False, True),
        ("VX_BGV_R", "AudioTrack", "Mono", False, False, True),
        ("FX_Riser", "AudioTrack", "Stereo", False, False, True),
        ("Audio_14", "AudioTrack", "Stereo", False, False, False),
        ("Muted_Scratch", "AudioTrack", "Mono", True, False, True),
        ("REF_RoughMix", "AudioTrack", "Stereo", True, False, True),
    ]
    return [
        TrackInfo(
            name=name,
            track_type=tt,
            track_format=tf,
            track_id=f"mock-trk-{i+1:03d}",
            index=i,
            is_muted=muted,
            is_soloed=soloed,
            contains_clips=has_clips,
        )
        for i, (name, tt, tf, muted, soloed, has_clips) in enumerate(specs)
    ]


def _default_markers() -> list[MemoryLocationInfo]:
    return [
        MemoryLocationInfo(number=1, name="START", start_time="0:00.000", color_index=21),
        MemoryLocationInfo(number=2, name="Intro", start_time="0:00.000", end_time="0:02.000", color_index=11),
        MemoryLocationInfo(number=3, name="Verse 1", start_time="0:02.000", end_time="0:04.000", color_index=13),
        MemoryLocationInfo(number=4, name="Chorus 1", start_time="0:04.000", end_time="0:06.500", color_index=5),
        MemoryLocationInfo(number=5, name="Bridge", start_time="0:06.500", end_time="0:08.500", color_index=8),
        MemoryLocationInfo(number=6, name="Chorus 2", start_time="0:08.500", end_time="0:10.500", color_index=5),
        MemoryLocationInfo(number=7, name="END", start_time="0:12.000", color_index=21),
    ]


class MockPTSLAdapter(PTSLAdapter):
    """Stateful in-memory Pro Tools 2026.11 simulator with real WAV mix rendering."""

    backend_name = "mock"

    def __init__(self, host: str = "127.0.0.1", port: int = 31416):
        self.host = host
        self.port = port
        self._lock = threading.RLock()
        self._session_name = "ThreeWays_DemoMix_v1"
        self._session_path = "/Sessions/ThreeWays_DemoMix_v1/ThreeWays_DemoMix_v1.ptx"
        self._sample_rate = 48000
        self._bit_depth = "24-bit"
        self._transport_state = "TS_TransportStopped"
        self._timeline_in = "0:00.000"
        self._timeline_out = "0:12.000"
        self._tracks: list[TrackInfo] = _default_tracks()
        self._markers: list[MemoryLocationInfo] = _default_markers()
        self._undo_stack: list[tuple[list[TrackInfo], list[MemoryLocationInfo]]] = []
        self._redo_stack: list[tuple[list[TrackInfo], list[MemoryLocationInfo]]] = []
        self._track_wav_map: dict[str, str] = {}

    def _push_undo(self) -> None:
        self._undo_stack.append((copy.deepcopy(self._tracks), copy.deepcopy(self._markers)))
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def is_connected(self) -> bool:
        return True

    def get_ptsl_version(self) -> str:
        return "2026.11.0 (mock)"

    def probe(self) -> ProbeReport:
        checks: list[ProbeCheckItem] = []
        items = [
            ("HostReadyCheck", lambda: "ready (simulator)"),
            ("GetPTSLVersion", self.get_ptsl_version),
            ("GetSessionName", lambda: self._session_name),
            ("GetSessionSampleRate", lambda: self._sample_rate),
            ("GetTransportState", lambda: self._transport_state),
            ("GetTrackList", lambda: len(self._tracks)),
            ("GetMemoryLocations", lambda: len(self._markers)),
            ("GetTimelineSelection", lambda: [self._timeline_in, self._timeline_out]),
        ]
        for cmd, fn in items:
            t0 = time.perf_counter()
            val = fn()
            latency = round((time.perf_counter() - t0) * 1000.0, 2)
            checks.append(ProbeCheckItem(command=cmd, ok=True, latency_ms=latency, value=val))
        return ProbeReport(
            backend="mock",
            host=self.host,
            port=self.port,
            ptsl_version=self.get_ptsl_version(),
            passed=len(checks),
            failed=0,
            checks=checks,
        )

    def get_session_info(self) -> SessionInfo:
        with self._lock:
            return SessionInfo(
                name=self._session_name,
                path=self._session_path,
                sample_rate=self._sample_rate,
                bit_depth=self._bit_depth,
                audio_format="WAVE",
                length="0:12.000",
                start_time="0:00.000",
                transport_state=self._transport_state,
                timeline_in=self._timeline_in,
                timeline_out=self._timeline_out,
                main_counter_format="TLType_MinSecs",
                monitor_output_path="Main Out 1-2",
                track_count=len(self._tracks),
                marker_count=len(self._markers),
            )

    def get_track_list(self) -> list[TrackInfo]:
        with self._lock:
            return copy.deepcopy(self._tracks)

    def get_memory_locations(self) -> list[MemoryLocationInfo]:
        with self._lock:
            return copy.deepcopy(self._markers)

    def create_session(
        self, name: str, path: str, sample_rate: int = 48000, bit_depth: int = 24
    ) -> None:
        with self._lock:
            self._push_undo()
            self._session_name = name
            self._session_path = str(Path(path) / name / f"{name}.ptx")
            self._sample_rate = sample_rate
            self._bit_depth = f"{bit_depth}-bit"
            self._tracks = []
            self._markers = [
                MemoryLocationInfo(number=1, name="START", start_time="0:00.000", color_index=21)
            ]

    def save_session(self) -> None:
        return None

    def save_session_as(self, path: str, name: str) -> None:
        with self._lock:
            self._session_name = name
            self._session_path = str(Path(path) / f"{name}.ptx")

    def import_audio(
        self, file_paths: list[str], timecode: str = "00:00:00:00"
    ) -> None:
        with self._lock:
            self._push_undo()
            for fp in file_paths:
                stem_name = Path(fp).stem
                existing = {t.name for t in self._tracks}
                final_name = stem_name
                suffix = 1
                while final_name in existing:
                    suffix += 1
                    final_name = f"{stem_name}_{suffix}"
                self._tracks.append(
                    TrackInfo(
                        name=final_name,
                        track_type="AudioTrack",
                        track_format="Stereo" if "stereo" in stem_name.lower() or "oh" in stem_name.lower() else "Mono",
                        track_id=f"mock-trk-{len(self._tracks)+1:03d}",
                        index=len(self._tracks),
                        contains_clips=True,
                    )
                )
                self._track_wav_map[final_name] = fp

    def import_session_data(self, template_ptx_path: str) -> None:
        with self._lock:
            self._push_undo()
            for bus_name in ("BUS_Drums", "BUS_Bass", "BUS_Music", "BUS_Vocals", "FX_Plate", "MASTER_Mix"):
                if not any(t.name == bus_name for t in self._tracks):
                    self._tracks.append(
                        TrackInfo(
                            name=bus_name,
                            track_type="MasterFader" if "MASTER" in bus_name else "Aux",
                            track_format="Stereo",
                            track_id=f"mock-aux-{len(self._tracks)+1:03d}",
                            index=len(self._tracks),
                            contains_clips=False,
                        )
                    )

    def rename_track(self, old_name: str, new_name: str) -> None:
        with self._lock:
            for t in self._tracks:
                if t.name == old_name:
                    self._push_undo()
                    t.name = new_name
                    if old_name in self._track_wav_map:
                        self._track_wav_map[new_name] = self._track_wav_map.pop(old_name)
                    return
            raise PTSLError(f"Track not found: {old_name}")

    def set_track_mute(self, track_names: list[str], muted: bool) -> None:
        with self._lock:
            self._push_undo()
            targets = set(track_names)
            for t in self._tracks:
                if t.name in targets:
                    t.is_muted = muted

    def set_track_solo(self, track_names: list[str], soloed: bool) -> None:
        with self._lock:
            self._push_undo()
            targets = set(track_names)
            for t in self._tracks:
                if t.name in targets:
                    t.is_soloed = soloed

    def set_track_hidden(self, track_names: list[str], hidden: bool) -> None:
        with self._lock:
            self._push_undo()
            targets = set(track_names)
            for t in self._tracks:
                if t.name in targets:
                    t.is_hidden = hidden

    def set_track_inactive(self, track_names: list[str], inactive: bool) -> None:
        with self._lock:
            self._push_undo()
            targets = set(track_names)
            for t in self._tracks:
                if t.name in targets:
                    t.is_inactive = inactive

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
        with self._lock:
            self._push_undo()
            used = {m.number for m in self._markers}
            num = number if number is not None else max(used, default=0) + 1
            loc = MemoryLocationInfo(
                number=num,
                name=name,
                start_time=start_time,
                end_time=end_time,
                time_properties="Selection" if end_time else "Marker",
                comments=comments,
                color_index=color_index,
            )
            self._markers = [m for m in self._markers if m.number != num]
            self._markers.append(loc)
            self._markers.sort(key=lambda m: m.number)
            return loc

    def select_memory_location(self, number: int) -> None:
        with self._lock:
            for m in self._markers:
                if m.number == number:
                    self._timeline_in = m.start_time
                    self._timeline_out = m.end_time or m.start_time
                    return
            raise PTSLError(f"Memory location #{number} not found")

    def set_timeline_selection(self, in_time: str, out_time: Optional[str] = None) -> None:
        with self._lock:
            self._timeline_in = in_time
            self._timeline_out = out_time or in_time

    def get_timeline_selection(self) -> tuple[str, str]:
        with self._lock:
            return self._timeline_in, self._timeline_out

    def toggle_play(self) -> str:
        with self._lock:
            if self._transport_state == "TS_TransportPlaying":
                self._transport_state = "TS_TransportStopped"
            else:
                self._transport_state = "TS_TransportPlaying"
            return self._transport_state

    def undo(self, depth: int = 1) -> dict:
        with self._lock:
            undone = 0
            for _ in range(max(1, depth)):
                if not self._undo_stack:
                    break
                self._redo_stack.append((copy.deepcopy(self._tracks), copy.deepcopy(self._markers)))
                self._tracks, self._markers = self._undo_stack.pop()
                undone += 1
            return {"undone": undone}

    def redo(self, depth: int = 1) -> dict:
        with self._lock:
            redone = 0
            for _ in range(max(1, depth)):
                if not self._redo_stack:
                    break
                self._undo_stack.append((copy.deepcopy(self._tracks), copy.deepcopy(self._markers)))
                self._tracks, self._markers = self._redo_stack.pop()
                redone += 1
            return {"redone": redone}

    def export_session_text(self) -> str:
        with self._lock:
            lines = [
                f"SESSION NAME:\t{self._session_name}",
                f"SAMPLE RATE:\t{self._sample_rate:.6f}",
                f"BIT DEPTH:\t{self._bit_depth}",
                "",
                "T R A C K  L I S T I N G",
            ]
            for t in self._tracks:
                lines.append(
                    f"TRACK NAME:\t{t.name}\tTYPE:\t{t.track_type}\tMUTED:\t{t.is_muted}\tCLIPS:\t{t.contains_clips}"
                )
            lines.append("")
            lines.append("M A R K E R S  L I S T I N G")
            for m in self._markers:
                lines.append(f"{m.number}\t{m.start_time}\t{m.name}\t{m.comments}")
            return "\n".join(lines)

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
        """Render a real WAV file from active mock tracks (using source stems if supplied)."""
        from pt_audio_assistant.dsp.wav_io import load_audio, save_wav

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{base_name}.wav"

        with self._lock:
            any_solo = any(t.is_soloed for t in self._tracks)
            muted_override = set(mute_track_names or [])
            active_names = [
                t.name
                for t in self._tracks
                if t.track_type == "AudioTrack"
                and not t.is_inactive
                and not t.is_muted
                and t.name not in muted_override
                and (not any_solo or t.is_soloed)
            ]

            wav_sources: list[Path] = []
            if source_stems_dir and Path(source_stems_dir).is_dir():
                folder_wavs = sorted(Path(source_stems_dir).glob("*.wav"))
                for tname in active_names:
                    t_low = tname.lower()
                    for wf in folder_wavs:
                        w_low = wf.stem.lower()
                        if w_low == t_low or t_low in w_low or w_low in t_low:
                            if wf not in wav_sources:
                                wav_sources.append(wf)
                            break
                # Match track names to WAV stems via strict stem-name tokens (kick, snare, bass, vox, bgv, gtr, etc.)
                if not wav_sources:
                    instrument_keys = ("kick", "snare", "hat", "oh", "bass", "808", "guitar", "gtr", "lead_vox", "vox", "bgv", "pad", "rhodes", "fx", "audio_01")
                    for wf in folder_wavs:
                        w_low = wf.stem.lower()
                        if "rough" in w_low or "reference" in w_low or "empty" in w_low:
                            continue
                        for tname in active_names:
                            t_low = tname.lower()
                            matched_tok = any(k in t_low and k in w_low for k in instrument_keys)
                            if matched_tok and wf not in wav_sources:
                                wav_sources.append(wf)
                                break
            else:
                for tname in active_names:
                    mapped = self._track_wav_map.get(tname)
                    if mapped and Path(mapped).is_file():
                        wav_sources.append(Path(mapped))

        if wav_sources:
            max_len = 0
            loaded: list[tuple[np.ndarray, int]] = []
            for wp in wav_sources:
                data, sr, _ = load_audio(wp)
                if data.shape[1] == 1:
                    data = np.repeat(data, 2, axis=1)
                elif data.shape[1] > 2:
                    data = data[:, :2]
                loaded.append((data, sr))
                max_len = max(max_len, data.shape[0])
            mix = np.zeros((max_len, 2), dtype=np.float64)
            for data, _ in loaded:
                mix[: data.shape[0], :] += data
            peak = float(np.max(np.abs(mix)))
            # Keep deterministic unity sum unless truly empty; only warn/clip guard handled by QC
            if peak == 0.0:
                mix[:] = 0.0
            save_wav(out_path, mix, sample_rate=sample_rate, bit_depth=bit_depth)
        else:
            # Generate short deterministic low-level stereo tone matching active track count
            n = int(sample_rate * 4.0)
            t = np.arange(n, dtype=np.float64) / sample_rate
            mix = np.zeros((n, 2), dtype=np.float64)
            for i, name in enumerate(active_names):
                freq = 110.0 * (1.25 ** (i % 6))
                pan = 0.3 + 0.4 * ((i % 5) / 4.0)
                tone = 0.04 * np.sin(2.0 * np.pi * freq * t) * np.exp(-0.15 * (t % 2.0))
                mix[:, 0] += tone * np.cos(pan * np.pi / 2.0)
                mix[:, 1] += tone * np.sin(pan * np.pi / 2.0)
            save_wav(out_path, mix, sample_rate=sample_rate, bit_depth=bit_depth)

        return str(out_path)

    def close(self) -> None:
        return None
