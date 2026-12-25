from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

import numpy as np
from scipy import signal

from pt_audio_assistant.dsp.wav_io import load_audio
from pt_audio_assistant.models import (
    CATEGORY_COLOR_INDEX,
    CATEGORY_ORDER,
    CustomAliasRule,
    StemAuditFile,
    TrackCategory,
)

# Tier 1: Deterministic regex dictionary (Western + Indonesian studio aliases)
TIER1_RULES: list[tuple[str, TrackCategory, str]] = [
    (r"\b(rough\s*mix|rough|demo\s*mix|ref_?rough)\b", "REFERENCE", "REF_"),
    (r"\b(reference|ref_?track|ref_?master|ref)\b", "REFERENCE", "REF_"),
    (r"\b(kick|kik|bd|bass\s*drum|kendang|gendang|ketipung)\b", "DRUMS", "DR_"),
    (r"\b(snare|snr|rim|clap)\b", "DRUMS", "DR_"),
    (r"\b(hi\s*-?hat|hh|hat|cymbal|crash|ride|oh|overhead|room|tom|perc|shaker|tamb|drum)\b", "DRUMS", "DR_"),
    (r"\b(808|sub\s*bass|bass|bs_|contrabass|upright)\b", "BASS", "BS_"),
    (r"\b(lead\s*vox|lead\s*vocal|lv|vx_lead|main\s*vox|vox\s*lead|vokal\s*utama|vocal\s*utama|vocal|vox)\b", "VOCALS_LEAD", "VX_"),
    (r"\b(bgv|backing\s*vox|backing\s*vocal|backing|harmony|harm|choir|double|dbl|adlib|ad-?lib|reff\s*vox)\b", "VOCALS_BGV", "VX_BGV_"),
    (r"\b(gtr|guitar|gitar|ac_?gtr|elec|strat|tele|les\s*paul|riff|strum|ukulele)\b", "GUITARS", "GT_"),
    (r"\b(keys|key|piano|pno|rhodes|wurli|organ|synth|pad|arp|lead\s*synth|brass|strings|string|suling|angklung|gamela[nm]|flute)\b", "KEYS_SYNTH", "KY_"),
    (r"\b(fx|sfx|riser|sweep|impact|downlifter|uplifter|whoosh|reverb|delay|noise|vinyl|foley|amb)\b", "FX", "FX_"),
]

# More specific BGV rule should beat generic "vocal/vox" when both appear
ORDERED_TIER1: list[tuple[re.Pattern[str], TrackCategory, str]] = [
    (re.compile(r"(rough\s*mix|rough|demo\s*mix|ref_?rough)", re.I), "REFERENCE", "REF_"),
    (re.compile(r"(reference|ref_?track|ref_?master|\bref\b)", re.I), "REFERENCE", "REF_"),
    (re.compile(r"(bgv|backing|harmony|harm|choir|ad-?lib|adlib|vox\s*double|double\s*vox)", re.I), "VOCALS_BGV", "VX_BGV_"),
    (re.compile(r"(lead\s*vox|lead\s*vocal|main\s*vox|vokal\s*utama|vocal\s*utama|\blv\b|vx_lead|vox|vocal|vokal)", re.I), "VOCALS_LEAD", "VX_"),
    (re.compile(r"(kick|kik|\bbd\b|kendang|gendang|ketipung|snare|snr|rim|clap|hi-?hat|\bhh\b|hat|cymbal|crash|ride|\boh\b|overhead|room|tom|perc|shaker|tamb|drum)", re.I), "DRUMS", "DR_"),
    (re.compile(r"(808|sub\s*bass|bass|\bbs\b)", re.I), "BASS", "BS_"),
    (re.compile(r"(gtr|guitar|gitar|acoustic|elec|strat|tele|riff|strum|ukulele)", re.I), "GUITARS", "GT_"),
    (re.compile(r"(keys|key|piano|pno|rhodes|wurli|organ|synth|pad|arp|strings|string|brass|suling|angklung|gamelan|flute|marimba)", re.I), "KEYS_SYNTH", "KY_"),
    (re.compile(r"(\bfx\b|fx_|sfx|riser|sweep|impact|whoosh|uplift|downlift|reverb|delay|noise|vinyl|foley)", re.I), "FX", "FX_"),
]

GENERIC_NAME_RE = re.compile(
    r"^(audio|track|bounce|bip|untitled|stem|rec|recording|export|file|inst|channel)[\s_-]*\d*$",
    re.I,
)


def _clean_base_label(stem: str) -> str:
    cleaned = re.sub(r"[\s]+", "_", stem.strip())
    cleaned = re.sub(r"_(stereo_)?dualmono$", "", cleaned, flags=re.I)
    cleaned = re.sub(r"_inverted$", "", cleaned, flags=re.I)
    cleaned = re.sub(r"_hot$", "", cleaned, flags=re.I)
    cleaned = re.sub(r"[^a-zA-Z0-9_\-]", "", cleaned)
    return cleaned.strip("_") or "Track"


def classify_tier1_name(
    filename: str, custom_rules: list[CustomAliasRule]
) -> Optional[tuple[TrackCategory, str, float, str]]:
    stem = Path(filename).stem
    normalized = stem.replace("_", " ").replace("-", " ")

    # User-defined studio / Indonesian aliases take top priority
    for rule in custom_rules:
        if rule.pattern.lower() in normalized.lower() or rule.pattern.lower() in stem.lower():
            prefix = rule.canonical_prefix
            base = _clean_base_label(stem)
            suggested = base if base.upper().startswith(prefix.upper()) else f"{prefix}{base}"
            return rule.category, suggested, 0.98, f"Custom alias '{rule.pattern}'"

    if GENERIC_NAME_RE.match(stem.strip()):
        return None

    for pattern, category, prefix in ORDERED_TIER1:
        m = pattern.search(normalized)
        if m:
            base = _clean_base_label(stem)
            suggested = base if base.upper().startswith(prefix.upper()) else f"{prefix}{base}"
            return category, suggested, 0.94, f"Matched studio keyword '{m.group(0)}'"
    return None


def classify_tier2_audio_features(audio_path: str | Path) -> tuple[TrackCategory, str, float, str]:
    """
    Lightweight local acoustic classifier using spectral band energy, crest factor,
    transient sharpness, zero-crossing rate, and stereo width (no GPU needed).
    """
    samples, sr, _ = load_audio(audio_path)
    mono = np.mean(samples, axis=1)
    if mono.size < 256 or float(np.max(np.abs(mono))) < 1e-4:
        return "FX", f"FX_{_clean_base_label(Path(audio_path).stem)}", 0.55, "Low/silent audio energy"

    # Analyze first up to 12 seconds for fast deterministic profiling
    mono = mono[: min(len(mono), sr * 12)]
    rms = float(np.sqrt(np.mean(mono ** 2))) + 1e-12
    peak = float(np.max(np.abs(mono)))
    crest_db = 20.0 * np.log10(peak / rms)

    freqs, psd = signal.welch(mono, fs=sr, nperseg=min(4096, len(mono)))
    total_e = float(np.sum(psd)) + 1e-18

    def band_ratio(lo: float, hi: float) -> float:
        mask = (freqs >= lo) & (freqs < hi)
        return float(np.sum(psd[mask]) / total_e)

    sub_r = band_ratio(20, 110)
    low_r = band_ratio(110, 260)
    mid_r = band_ratio(260, 2000)
    hi_mid_r = band_ratio(2000, 6000)
    air_r = band_ratio(6000, min(sr / 2 - 1, 18000))
    centroid = float(np.sum(freqs * psd) / total_e)

    # Onset/transient ratio via short frame energy variance
    hop = max(1, int(0.02 * sr))
    n_hops = len(mono) // hop
    if n_hops >= 4:
        frames = mono[: n_hops * hop].reshape(n_hops, hop)
        fe = np.sqrt(np.mean(frames ** 2, axis=1))
        energy_cv = float(np.std(fe) / (np.mean(fe) + 1e-12))
    else:
        energy_cv = 0.0

    # Heuristic acoustic decision tree
    if (sub_r + low_r) > 0.72 and crest_db < 13.0 and centroid < 240:
        cat: TrackCategory = "BASS"
        prefix = "BS_"
        conf = 0.80
        reason = f"Sub/low dominant ({(sub_r+low_r)*100:.0f}%), centroid {centroid:.0f} Hz"
    elif crest_db >= 14.5 or energy_cv >= 1.15:
        cat = "DRUMS"
        prefix = "DR_"
        conf = 0.78
        reason = f"High transient crest ({crest_db:.1f} dB) / onset variance ({energy_cv:.2f})"
    elif air_r > 0.35 and centroid > 3800:
        cat = "FX"
        prefix = "FX_"
        conf = 0.70
        reason = f"High-frequency airy spectrum ({centroid:.0f} Hz)"
    elif (hi_mid_r > 0.14 or (mid_r > 0.55 and 700 <= centroid <= 2200)) and energy_cv > 0.45:
        cat = "VOCALS_LEAD"
        prefix = "VX_"
        conf = 0.68
        reason = f"Vocal formant mid/presence balance (centroid {centroid:.0f} Hz)"
    elif mid_r >= 0.40 and energy_cv < 0.75:
        cat = "KEYS_SYNTH"
        prefix = "KY_"
        conf = 0.74
        reason = f"Sustained harmonic mid profile (centroid {centroid:.0f} Hz, CV {energy_cv:.2f})"
    else:
        cat = "GUITARS"
        prefix = "GT_"
        conf = 0.62
        reason = f"Broadband mid texture (centroid {centroid:.0f} Hz)"

    base = _clean_base_label(Path(audio_path).stem)
    return cat, f"{prefix}{base}", conf, f"Audio DSP: {reason}"


def _classify_tier3_ollama(filename: str) -> Optional[tuple[TrackCategory, str, float, str]]:
    """Optional Tier 3 local Ollama LLM fallback (sync short timeout)."""
    try:
        import httpx

        from pt_audio_assistant.config import settings

        prompt = (
            f"Classify this music production stem filename into ONE category from "
            f"{CATEGORY_ORDER}. Return strict JSON with keys category, prefix, reason. "
            f"Filename: {filename}"
        )
        with httpx.Client(timeout=2.5) as client:
            resp = client.post(
                f"{settings.ollama_url}/api/generate",
                json={
                    "model": settings.ollama_model,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
        if resp.status_code != 200:
            return None
        data = json.loads(resp.json().get("response", "{}"))
        cat = str(data.get("category", "")).upper()
        if cat not in CATEGORY_ORDER:
            return None
        prefix = str(data.get("prefix", "")).strip() or "TRK_"
        reason = str(data.get("reason", "Classified via local Ollama LLM"))
        base = _clean_base_label(Path(filename).stem)
        return cat, f"{prefix}{base}", 0.82, f"Ollama: {reason}"  # type: ignore[return-value]
    except Exception:
        return None


def classify_audit_files(
    files: list[StemAuditFile],
    *,
    custom_rules: Optional[list[CustomAliasRule]] = None,
    use_audio_ml: bool = True,
    use_llm: bool = False,
) -> list[StemAuditFile]:
    rules = custom_rules or []
    rank_map = {cat: idx for idx, cat in enumerate(CATEGORY_ORDER)}
    out: list[StemAuditFile] = []

    for f in files:
        t1 = classify_tier1_name(f.filename, rules)
        if t1 is not None:
            cat, suggested, conf, reason = t1
            tier = "rule"
        elif use_llm:
            t3 = _classify_tier3_ollama(f.filename)
            if t3 is not None:
                cat, suggested, conf, reason = t3
                tier = "local_llm"
            elif use_audio_ml:
                cat, suggested, conf, reason = classify_tier2_audio_features(f.path)
                tier = "audio_ml"
            else:
                cat, suggested, conf, reason = "OTHER", _clean_base_label(Path(f.filename).stem), 0.3, "Unrecognized filename"
                tier = "rule"
        elif use_audio_ml:
            cat, suggested, conf, reason = classify_tier2_audio_features(f.path)
            tier = "audio_ml"
        else:
            cat, suggested, conf, reason = "OTHER", _clean_base_label(Path(f.filename).stem), 0.3, "Unrecognized filename"
            tier = "rule"

        out.append(
            f.model_copy(
                update={
                    "category": cat,
                    "suggested_name": suggested,
                    "color_index": CATEGORY_COLOR_INDEX.get(cat, 20),
                    "classification_tier": tier,
                    "classification_confidence": round(conf, 2),
                    "classification_reason": reason,
                    "sort_order": rank_map.get(cat, 99),
                }
            )
        )

    out.sort(key=lambda x: (x.sort_order, x.suggested_name.lower()))
    return out
