from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pt_audio_assistant.config import settings


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from pt_audio_assistant.ptsl.factory import ptsl_manager

    settings.server_host = args.host
    settings.server_port = args.port
    ptsl_manager.configure(args.mode, args.ptsl_host, args.ptsl_port)
    uvicorn.run(
        "pt_audio_assistant.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    from pt_audio_assistant.ptsl.factory import ptsl_manager

    ptsl_manager.configure(args.mode, args.ptsl_host, args.ptsl_port)
    report = ptsl_manager.get_adapter().probe()
    print(f"PTSL Probe ({report.backend}) -> {report.host}:{report.port} | version={report.ptsl_version or 'n/a'}")
    print("-" * 78)
    for c in report.checks:
        status = "PASS" if c.ok else "FAIL"
        detail = f"value={c.value}" if c.ok else f"error={c.error} | {c.diagnosis}"
        print(f"  [{status}] {c.command:<22} {c.latency_ms:6.2f} ms  {detail}")
    print("-" * 78)
    print(f"Summary: {report.passed} passed, {report.failed} failed")
    return 0 if report.failed == 0 else 1


def _cmd_audit(args: argparse.Namespace) -> int:
    from pt_audio_assistant.dsp.ingest_audit import audit_folder

    res = audit_folder(args.folder)
    print(f"Forensic Audit: {res.folder_path} ({res.file_count} files, dominant {res.dominant_sample_rate} Hz / {res.dominant_duration_sec:.1f}s)")
    print(f"Flags summary: dual-mono={res.dual_mono_count}, clipping={res.clipping_count}, silent={res.silent_count}")
    print("-" * 92)
    for f in res.files:
        fl = ",".join(f.flags) if f.flags else "OK"
        print(
            f"  {f.filename:<26} {f.channels}ch {f.sample_rate/1000:4.1f}k  "
            f"PK {f.peak_dbfs:6.1f}  RMS {f.rms_dbfs:6.1f}  "
            f"{f.category:<11} [{f.classification_tier:<8}]  {fl}"
        )
    if res.phase_pairs:
        print("\nPhase Pairs:")
        for p in res.phase_pairs:
            print(f"  [{p.status}] {p.pair_label}: {p.file_a} vs {p.file_b} r={p.correlation:+.3f} — {p.recommendation}")
    return 0


def _cmd_nulltest(args: argparse.Namespace) -> int:
    from pt_audio_assistant.dsp.deliverables_qc import run_stems_null_test
    from pt_audio_assistant.dsp.wav_io import list_audio_files

    stems = [str(p) for p in list_audio_files(args.stems_dir)]
    res = run_stems_null_test(args.full_mix, stems)
    print(f"Stems Null Test: [{res.verdict}]")
    print(f"  Residual RMS  : {res.residual_rms_db:.2f} dB")
    print(f"  Residual Peak : {res.residual_peak_db:.2f} dB")
    print(f"  Worst Window  : {res.worst_timestamp} ({res.worst_window_peak_db:.2f} dB)")
    print(f"  Note          : {res.explanation}")
    return 0 if res.verdict == "PASS" else 1


def _cmd_demo_pack(args: argparse.Namespace) -> int:
    from pt_audio_assistant.dsp.wav_io import generate_demo_multitrack_pack

    out = Path(args.output) if args.output else settings.data_dir / "demo_multitracks"
    files = generate_demo_multitrack_pack(out)
    print(f"Generated {len(files)} demo WAV files in {out}:")
    for name in files:
        print(f"  - {name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pt-audio-assistant", description="PT Audio Assistant — Music Mixing Edition")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the Local Web App + FastAPI backend")
    p_serve.add_argument("--host", default=settings.server_host)
    p_serve.add_argument("--port", type=int, default=settings.server_port)
    p_serve.add_argument("--mode", choices=["auto", "live", "mock"], default=settings.ptsl_mode)
    p_serve.add_argument("--ptsl-host", default=settings.ptsl_host)
    p_serve.add_argument("--ptsl-port", type=int, default=settings.ptsl_port)
    p_serve.add_argument("--reload", action="store_true")
    p_serve.set_defaults(func=_cmd_serve)

    p_probe = sub.add_parser("probe", help="Run read-only PTSL diagnostic probe against Pro Tools 2026.11")
    p_probe.add_argument("--mode", choices=["auto", "live", "mock"], default="live")
    p_probe.add_argument("--ptsl-host", default=settings.ptsl_host)
    p_probe.add_argument("--ptsl-port", type=int, default=settings.ptsl_port)
    p_probe.set_defaults(func=_cmd_probe)

    p_audit = sub.add_parser("audit", help="Forensic audit a multitrack folder of WAV stems")
    p_audit.add_argument("folder")
    p_audit.set_defaults(func=_cmd_audit)

    p_null = sub.add_parser("nulltest", help="Run Stems Null Test comparing summed stems to Full Mix")
    p_null.add_argument("full_mix")
    p_null.add_argument("stems_dir")
    p_null.set_defaults(func=_cmd_nulltest)

    p_demo = sub.add_parser("demo-pack", help="Generate realistic 48kHz/24-bit demo multitrack WAV pack")
    p_demo.add_argument("--output", default=None)
    p_demo.set_defaults(func=_cmd_demo_pack)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
