from __future__ import annotations

import re
from pathlib import Path

from pt_audio_assistant.dsp.deliverables_qc import (
    analyze_qc_file,
    render_qc_html_report,
    run_stems_null_test,
)
from pt_audio_assistant.models import (
    DeliverablesRunRequest,
    DeliverablesRunResponse,
    QCFileReport,
    TrackInfo,
)
from pt_audio_assistant.ptsl.adapter import PTSLAdapter


def _safe_filename(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', "_", text).strip(" _")


def _match_patterns(tracks: list[TrackInfo], patterns: list[str]) -> list[str]:
    low_pats = [p.lower() for p in patterns if p.strip()]
    return [
        t.name
        for t in tracks
        if t.track_type == "AudioTrack"
        and not t.is_inactive
        and any(p in t.name.lower() for p in low_pats)
    ]


def _is_reference_track(t: TrackInfo) -> bool:
    low = t.name.lower()
    return any(k in low for k in ("rough", "ref_", "reference"))


def run_deliverables_batch(
    adapter: PTSLAdapter,
    req: DeliverablesRunRequest,
    default_output_dir: Path,
) -> DeliverablesRunResponse:
    """
    Execute batch deliverables matrix export via PTSL:
      1. Select START-END range from session markers
      2. Snapshot original mute/solo states
      3. For each enabled deliverable, configure mute/solo & call export_mix
      4. Restore original mute/solo states
      5. Run Pre-Mastering QC + Automated Stems Null Test + HTML report
    """
    out_dir = Path(req.output_dir) if req.output_dir else default_output_dir / _safe_filename(
        f"{req.artist}_{req.song_title}_{req.version_tag}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    warnings: list[str] = []
    markers = {m.name.lower(): m for m in adapter.get_memory_locations()}
    start_m = markers.get(req.start_marker.lower())
    end_m = markers.get(req.end_marker.lower())
    if start_m and end_m:
        adapter.set_timeline_selection(start_m.start_time, end_m.start_time)
    else:
        warnings.append(
            f"Markers '{req.start_marker}'/'{req.end_marker}' not both found; using current timeline selection."
        )

    orig_tracks = adapter.get_track_list()
    audio_tracks = [t for t in orig_tracks if t.track_type == "AudioTrack" and not t.is_inactive]
    mix_tracks = [t for t in audio_tracks if not _is_reference_track(t)]
    ref_names = [t.name for t in audio_tracks if _is_reference_track(t)]
    all_audio_names = [t.name for t in audio_tracks]

    orig_muted = [t.name for t in audio_tracks if t.is_muted]
    orig_unmuted = [t.name for t in audio_tracks if not t.is_muted]
    orig_soloed = [t.name for t in audio_tracks if t.is_soloed]

    qc_reports: list[QCFileReport] = []
    full_mix_path: str | None = None
    stem_paths: list[str] = []

    try:
        for spec in req.deliverables:
            if not spec.enabled:
                continue

            # Reset solo & mute refs before each pass
            adapter.set_track_solo(all_audio_names, False)
            if ref_names:
                adapter.set_track_mute(ref_names, True)

            if spec.mode == "full":
                adapter.set_track_mute([t.name for t in mix_tracks], False)
            elif spec.mode == "mute_patterns":
                to_mute = _match_patterns(mix_tracks, spec.patterns)
                to_unmute = [t.name for t in mix_tracks if t.name not in to_mute]
                adapter.set_track_mute(to_unmute, False)
                if to_mute:
                    adapter.set_track_mute(to_mute, True)
            elif spec.mode == "solo_patterns":
                matched = _match_patterns(mix_tracks, spec.patterns)
                if not matched:
                    warnings.append(f"Skipped '{spec.label}': no active tracks matched patterns {spec.patterns}.")
                    continue
                adapter.set_track_mute([t.name for t in mix_tracks if t.name not in matched], True)
                adapter.set_track_mute(matched, False)

            base_name = _safe_filename(
                f"{req.artist} - {req.song_title} ({spec.suffix}) {req.sample_rate // 1000}k{req.bit_depth}b_{req.version_tag}"
            )
            exported_path = adapter.export_mix(
                base_name=base_name,
                output_dir=str(out_dir),
                sample_rate=req.sample_rate,
                bit_depth=req.bit_depth,
                source_stems_dir=req.source_stems_dir,
            )

            qc = analyze_qc_file(
                exported_path,
                label=spec.label,
                generate_mp3=(req.generate_mp3_preview and not spec.is_stem),
            )
            qc_reports.append(qc)

            if spec.mode == "full" and full_mix_path is None:
                full_mix_path = exported_path
            if spec.is_stem:
                stem_paths.append(exported_path)
    finally:
        # Always restore original session mute/solo state
        adapter.set_track_solo(all_audio_names, False)
        if orig_muted:
            adapter.set_track_mute(orig_muted, True)
        if orig_unmuted:
            adapter.set_track_mute(orig_unmuted, False)
        if orig_soloed:
            adapter.set_track_solo(orig_soloed, True)

    null_test = None
    if req.run_null_test and full_mix_path and stem_paths:
        try:
            null_test = run_stems_null_test(full_mix_path, stem_paths)
        except Exception as exc:
            warnings.append(f"Stems Null Test skipped: {exc}")

    report_path = render_qc_html_report(
        qc_reports,
        null_test,
        out_dir / "QC_Report.html",
        title=f"{req.artist} — {req.song_title} ({req.version_tag}) QC Report",
    )

    return DeliverablesRunResponse(
        output_dir=str(out_dir),
        exported_files=qc_reports,
        null_test=null_test,
        html_report_path=str(report_path),
        warnings=warnings,
    )
