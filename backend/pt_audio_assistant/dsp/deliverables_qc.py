from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

import numpy as np

from pt_audio_assistant.dsp.ingest_audit import measure_integrated_lufs, measure_true_peak_dbtp
from pt_audio_assistant.dsp.wav_io import convert_to_mp3, db_from_linear, load_audio
from pt_audio_assistant.models import NullTestResult, NullTestWindow, QCFileReport
from pt_audio_assistant.ptsl.adapter import format_seconds_to_minsec

_GENERATED_REPORTS: set[Path] = set()


def is_registered_report(path: Path) -> bool:
    return path.resolve() in _GENERATED_REPORTS


def _measure_head_tail_silence(samples: np.ndarray, sr: int, threshold_db: float = -60.0) -> tuple[float, float]:
    if samples.size == 0:
        return 0.0, 0.0
    thr_lin = 10.0 ** (threshold_db / 20.0)
    env = np.max(np.abs(samples), axis=1)
    active = np.flatnonzero(env > thr_lin)
    if active.size == 0:
        dur = len(env) / float(sr)
        return round(dur, 3), round(dur, 3)
    head = active[0] / float(sr)
    tail = (len(env) - 1 - active[-1]) / float(sr)
    return round(float(head), 3), round(float(tail), 3)


def analyze_qc_file(
    file_path: str | Path,
    *,
    label: str = "",
    generate_mp3: bool = False,
) -> QCFileReport:
    p = Path(file_path)
    samples, sr, bit_depth = load_audio(p)
    dur = samples.shape[0] / float(sr) if sr else 0.0
    peak_lin = float(np.max(np.abs(samples))) if samples.size else 0.0
    rms_lin = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
    sample_peak_db = db_from_linear(peak_lin)
    rms_db = db_from_linear(rms_lin)
    true_peak_db = measure_true_peak_dbtp(samples)
    lufs = measure_integrated_lufs(samples, sr)
    crest_db = sample_peak_db - rms_db if rms_lin > 1e-10 else 0.0
    clip_count = int(np.sum(np.abs(samples) >= 0.999))
    head_s, tail_s = _measure_head_tail_silence(samples, sr)

    warnings: list[str] = []
    headroom_ok = true_peak_db <= -1.0 and clip_count == 0
    if clip_count > 0:
        warnings.append(f"Detected {clip_count} clipped samples (>= 0 dBFS).")
    if true_peak_db > -1.0:
        warnings.append(
            f"True Peak ({true_peak_db:.2f} dBTP) exceeds -1.0 dBTP mastering headroom target."
        )
    if lufs > -8.5:
        warnings.append(f"Integrated loudness is very hot ({lufs:.1f} LUFS).")
    if head_s > 1.5:
        warnings.append(f"Long leading silence ({head_s:.2f}s).")
    if tail_s > 2.5:
        warnings.append(f"Long trailing silence ({tail_s:.2f}s).")

    mp3_path: Optional[str] = None
    if generate_mp3:
        ok, out_mp3, note = convert_to_mp3(p, p.with_suffix(".mp3"))
        if ok:
            mp3_path = out_mp3
        else:
            warnings.append(note)

    return QCFileReport(
        label=label or p.stem,
        filename=p.name,
        path=str(p),
        sample_rate=sr,
        bit_depth=bit_depth,
        channels=samples.shape[1],
        duration_sec=round(dur, 3),
        integrated_lufs=round(lufs, 2),
        true_peak_dbtp=round(true_peak_db, 2),
        sample_peak_dbfs=round(sample_peak_db, 2),
        rms_dbfs=round(rms_db, 2),
        crest_factor_db=round(crest_db, 2),
        clip_count=clip_count,
        head_silence_sec=head_s,
        tail_silence_sec=tail_s,
        headroom_ok=headroom_ok,
        warnings=warnings,
        mp3_preview_path=mp3_path,
    )


def run_stems_null_test(
    full_mix_path: str | Path,
    stem_paths: list[str | Path],
) -> NullTestResult:
    """
    Sum all bounced stems and phase-invert against the Full Mix to verify nothing
    (no track, FX return, or send) was accidentally dropped during export.
    """
    if not stem_paths:
        raise ValueError("At least one stem file is required for the Stems Null Test.")

    mix, mix_sr, _ = load_audio(full_mix_path)
    if mix.shape[1] == 1:
        mix = np.repeat(mix, 2, axis=1)

    loaded_stems: list[np.ndarray] = []
    max_len = mix.shape[0]
    for sp in stem_paths:
        st, st_sr, _ = load_audio(sp)
        if st_sr != mix_sr:
            raise ValueError(f"Sample rate mismatch: {sp} is {st_sr} Hz, Full Mix is {mix_sr} Hz.")
        if st.shape[1] == 1:
            st = np.repeat(st, 2, axis=1)
        elif st.shape[1] > 2:
            st = st[:, :2]
        loaded_stems.append(st)
        max_len = max(max_len, st.shape[0])

    aligned_mix = np.zeros((max_len, 2), dtype=np.float64)
    aligned_mix[: mix.shape[0], :] = mix[:, :2]

    stem_sum = np.zeros((max_len, 2), dtype=np.float64)
    for st in loaded_stems:
        stem_sum[: st.shape[0], :] += st

    residual = aligned_mix - stem_sum
    res_peak_db = db_from_linear(float(np.max(np.abs(residual))))
    res_rms_db = db_from_linear(float(np.sqrt(np.mean(residual ** 2))))

    # Sliding 0.5-second window scan to pinpoint where mismatches occur
    win_len = max(1, int(0.5 * mix_sr))
    windows: list[NullTestWindow] = []
    for start in range(0, max_len, win_len):
        end = min(max_len, start + win_len)
        seg = residual[start:end]
        wp = db_from_linear(float(np.max(np.abs(seg))))
        wr = db_from_linear(float(np.sqrt(np.mean(seg ** 2))))
        windows.append(
            NullTestWindow(
                start_sec=round(start / mix_sr, 3),
                end_sec=round(end / mix_sr, 3),
                timestamp=format_seconds_to_minsec(start / mix_sr),
                residual_peak_db=round(wp, 2),
                residual_rms_db=round(wr, 2),
            )
        )

    hotspots = sorted(windows, key=lambda w: w.residual_rms_db, reverse=True)[:5]
    worst = hotspots[0] if hotspots else NullTestWindow(
        start_sec=0.0,
        end_sec=0.0,
        timestamp="0:00.000",
        residual_peak_db=res_peak_db,
        residual_rms_db=res_rms_db,
    )

    if res_peak_db <= -45.0 and res_rms_db <= -55.0:
        verdict = "PASS"
        explanation = (
            f"Stems sum nulls cleanly to {res_rms_db:.1f} dB RMS ({res_peak_db:.1f} dB peak). "
            "All tracks and FX returns match the Full Mix."
        )
    elif res_peak_db <= -25.0:
        verdict = "WARN"
        explanation = (
            f"Residual delta {res_rms_db:.1f} dB RMS (peak {res_peak_db:.1f} dB at {worst.timestamp}). "
            "Likely minor bus compressor / saturation nonlinearity or dither difference."
        )
    else:
        verdict = "FAIL"
        explanation = (
            f"Significant mismatch of {res_rms_db:.1f} dB RMS (peak {res_peak_db:.1f} dB around {worst.timestamp}). "
            "A track, FX return, or automation pass may be missing from the bounced stems."
        )

    return NullTestResult(
        full_mix_path=str(full_mix_path),
        stem_paths=[str(s) for s in stem_paths],
        verdict=verdict,
        residual_peak_db=round(res_peak_db, 2),
        residual_rms_db=round(res_rms_db, 2),
        worst_timestamp=worst.timestamp,
        worst_window_peak_db=round(worst.residual_peak_db, 2),
        hotspots=hotspots,
        explanation=explanation,
    )


def render_qc_html_report(
    qc_results: list[QCFileReport],
    null_test: Optional[NullTestResult],
    output_path: str | Path,
    title: str = "Pre-Mastering QC & Deliverables Report",
) -> Path:
    rows = "\n".join(
        f"""
        <tr>
          <td>{html.escape(r.label)}</td>
          <td><code>{html.escape(r.filename)}</code></td>
          <td class="num">{r.sample_rate / 1000:.1f} kHz / {html.escape(r.bit_depth)}</td>
          <td class="num">{r.integrated_lufs:.2f} LUFS</td>
          <td class="num">{r.true_peak_dbtp:.2f} dBTP</td>
          <td class="num">{r.crest_factor_db:.2f} dB</td>
          <td class="num">{r.head_silence_sec:.2f}s / {r.tail_silence_sec:.2f}s</td>
          <td>{"<span class='ok'>OK</span>" if r.headroom_ok else "<span class='warn'>CHECK</span>"}</td>
        </tr>
        """
        for r in qc_results
    )

    null_html = ""
    if null_test:
        v_cls = "ok" if null_test.verdict == "PASS" else ("warn" if null_test.verdict == "WARN" else "fail")
        null_html = f"""
        <section class="panel">
          <h2>Automated Stems Null Test: <span class="{v_cls}">{null_test.verdict}</span></h2>
          <p>{html.escape(null_test.explanation)}</p>
          <p class="meta">Residual RMS: <strong>{null_test.residual_rms_db:.2f} dB</strong> |
             Residual Peak: <strong>{null_test.residual_peak_db:.2f} dB</strong> |
             Worst Timestamp: <strong>{html.escape(null_test.worst_timestamp)}</strong></p>
        </section>
        """

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{html.escape(title)}</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background:#111214; color:#edeff2; margin:0; padding:32px; }}
    h1 {{ font-size:22px; margin:0 0 18px; letter-spacing:-0.02em; }}
    h2 {{ font-size:16px; margin:0 0 8px; }}
    .panel {{ background:#181a1f; border:1px solid #2b2f38; border-radius:8px; padding:18px; margin-bottom:20px; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th, td {{ text-align:left; padding:10px 8px; border-bottom:1px solid #262a32; }}
    th {{ color:#9aa1ae; font-weight:600; text-transform:uppercase; font-size:11px; letter-spacing:0.06em; }}
    .num {{ font-family: ui-monospace, monospace; font-variant-numeric: tabular-nums; }}
    .ok {{ color:#34c77b; font-weight:700; }}
    .warn {{ color:#e5a039; font-weight:700; }}
    .fail {{ color:#e54d4d; font-weight:700; }}
    .meta {{ color:#9aa1ae; font-size:13px; }}
  </style>
</head>
<body>
  <h1>{html.escape(title)}</h1>
  {null_html}
  <section class="panel">
    <h2>Exported Deliverables Loudness &amp; Headroom</h2>
    <table>
      <thead>
        <tr>
          <th>Deliverable</th><th>Filename</th><th>Format</th>
          <th>LUFS</th><th>True Peak</th><th>Crest</th>
          <th>Head/Tail Silence</th><th>Status</th>
        </tr>
      </thead>
      <tbody>{rows}</tbody>
    </table>
  </section>
</body>
</html>"""
    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    _GENERATED_REPORTS.add(out)
    return out
