from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional

from pt_audio_assistant.models import (
    CustomAliasRule,
    DeliverableSpec,
    MemoryLocationInfo,
    MixSnapshot,
    RevisionItem,
    SnapshotDiff,
    SoloPreset,
    TrackInfo,
    utc_now_iso,
)

DEFAULT_SOLO_PRESETS: list[SoloPreset] = [
    SoloPreset(
        id="ref-rough",
        label="A/B Rough Mix",
        mode="ab_reference",
        track_patterns=["rough", "ref_rough", "demo"],
        description="Solo client rough mix and mute mix tracks.",
    ),
    SoloPreset(
        id="ref-commercial",
        label="A/B Reference",
        mode="ab_reference",
        track_patterns=["reference", "ref_track", "ref_master"],
        description="Solo commercial reference track for loudness/tone checks.",
    ),
    SoloPreset(
        id="grp-drums-bass",
        label="Drums + Bass",
        mode="solo_group",
        track_patterns=["dr_", "kick", "snare", "hat", "oh", "room", "bs_", "808", "bass"],
        description="Focus on low-end pocket and kick/bass phase.",
    ),
    SoloPreset(
        id="grp-vocals",
        label="All Vocals",
        mode="solo_group",
        track_patterns=["vx_", "vox", "vocal", "bgv", "adlib", "choir"],
        description="Inspect lead vocal edits, sibilance, and BGV blends.",
    ),
    SoloPreset(
        id="grp-no-drums",
        label="No Drums",
        mode="mute_group",
        track_patterns=["dr_", "kick", "snare", "hat", "oh", "room", "perc", "kendang"],
        description="Check groove and clarity without drums.",
    ),
    SoloPreset(
        id="grp-instrumental",
        label="Instrumental",
        mode="mute_group",
        track_patterns=["vx_", "vox", "vocal", "bgv", "adlib"],
        description="Quick TV/instrumental pass check.",
    ),
]

DEFAULT_DELIVERABLES: list[DeliverableSpec] = [
    DeliverableSpec(
        id="full_mix",
        label="Full Mix",
        suffix="Full Mix",
        mode="full",
        patterns=[],
        is_stem=False,
        enabled=True,
    ),
    DeliverableSpec(
        id="instrumental",
        label="Instrumental",
        suffix="Instrumental",
        mode="mute_patterns",
        patterns=["vx_", "vox", "vocal", "bgv", "adlib"],
        is_stem=False,
        enabled=True,
    ),
    DeliverableSpec(
        id="tv_track",
        label="TV Track (Minus Lead Vox)",
        suffix="TV Track",
        mode="mute_patterns",
        patterns=["vx_lead", "lead_vox", "lead vox", "vokal utama"],
        is_stem=False,
        enabled=True,
    ),
    DeliverableSpec(
        id="acapella",
        label="Acapella",
        suffix="Acapella",
        mode="solo_patterns",
        patterns=["vx_", "vox", "vocal", "bgv", "adlib"],
        is_stem=False,
        enabled=True,
    ),
    DeliverableSpec(
        id="stem_drums",
        label="Stem: Drums",
        suffix="STEM_Drums",
        mode="solo_patterns",
        patterns=["dr_", "kick", "snare", "hat", "oh", "room", "tom", "perc", "kendang"],
        is_stem=True,
        enabled=True,
    ),
    DeliverableSpec(
        id="stem_bass",
        label="Stem: Bass",
        suffix="STEM_Bass",
        mode="solo_patterns",
        patterns=["bs_", "bass", "808", "sub"],
        is_stem=True,
        enabled=True,
    ),
    DeliverableSpec(
        id="stem_music",
        label="Stem: Music (Gtr/Keys/Synth)",
        suffix="STEM_Music",
        mode="solo_patterns",
        patterns=["gt_", "gtr", "guitar", "ky_", "key", "piano", "rhodes", "synth", "pad", "organ", "audio_"],
        is_stem=True,
        enabled=True,
    ),
    DeliverableSpec(
        id="stem_lead_vox",
        label="Stem: Lead Vocal",
        suffix="STEM_LeadVox",
        mode="solo_patterns",
        patterns=["vx_lead", "lead_vox", "lead vox", "vokal utama"],
        is_stem=True,
        enabled=True,
    ),
    DeliverableSpec(
        id="stem_bgv",
        label="Stem: BGV / Adlibs",
        suffix="STEM_BGV",
        mode="solo_patterns",
        patterns=["bgv", "backing", "harmony", "adlib", "choir"],
        is_stem=True,
        enabled=True,
    ),
    DeliverableSpec(
        id="stem_fx",
        label="Stem: FX / Transitions",
        suffix="STEM_FX",
        mode="solo_patterns",
        patterns=["fx_", "sfx", "riser", "impact", "sweep", "reverb", "delay"],
        is_stem=True,
        enabled=True,
    ),
]


def compute_snapshot_diff(snap_a: MixSnapshot, snap_b: MixSnapshot) -> SnapshotDiff:
    """Compute a structural diff between two Pro Tools session snapshots."""
    tracks_a: dict[str, TrackInfo] = {t.name: t for t in snap_a.tracks}
    tracks_b: dict[str, TrackInfo] = {t.name: t for t in snap_b.tracks}

    added_tracks = sorted(set(tracks_b) - set(tracks_a))
    removed_tracks = sorted(set(tracks_a) - set(tracks_b))

    state_fields = [
        "is_muted",
        "is_soloed",
        "is_hidden",
        "is_inactive",
        "is_frozen",
        "is_record_enabled",
    ]
    track_state_changes: list[dict[str, Any]] = []
    for name in sorted(set(tracks_a) & set(tracks_b)):
        ta, tb = tracks_a[name], tracks_b[name]
        diffs: dict[str, dict[str, Any]] = {}
        for f in state_fields:
            va, vb = getattr(ta, f), getattr(tb, f)
            if va != vb:
                diffs[f] = {"from": va, "to": vb}
        if diffs:
            track_state_changes.append({"track": name, "changes": diffs})

    markers_a: dict[int, MemoryLocationInfo] = {m.number: m for m in snap_a.markers}
    markers_b: dict[int, MemoryLocationInfo] = {m.number: m for m in snap_b.markers}

    added_markers = [
        markers_b[n].model_dump() for n in sorted(set(markers_b) - set(markers_a))
    ]
    removed_markers = [
        markers_a[n].model_dump() for n in sorted(set(markers_a) - set(markers_b))
    ]
    changed_markers: list[dict[str, Any]] = []
    for n in sorted(set(markers_a) & set(markers_b)):
        ma, mb = markers_a[n], markers_b[n]
        diffs = {}
        for f in ("name", "start_time", "end_time", "comments"):
            va, vb = getattr(ma, f), getattr(mb, f)
            if va != vb:
                diffs[f] = {"from": va, "to": vb}
        if diffs:
            changed_markers.append({"number": n, "name": mb.name, "changes": diffs})

    return SnapshotDiff(
        from_label=f"{snap_a.label} ({snap_a.version_tag})",
        to_label=f"{snap_b.label} ({snap_b.version_tag})",
        added_tracks=added_tracks,
        removed_tracks=removed_tracks,
        track_state_changes=track_state_changes,
        added_markers=added_markers,
        removed_markers=removed_markers,
        changed_markers=changed_markers,
    )


class StudioStore:
    """Thread-safe SQLite store for revisions, snapshots, alias rules, and presets."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_label TEXT NOT NULL,
                    timestamp_str TEXT NOT NULL,
                    seconds REAL NOT NULL,
                    end_timestamp_str TEXT,
                    note TEXT NOT NULL,
                    category TEXT NOT NULL,
                    color_index INTEGER NOT NULL,
                    parser_tier TEXT NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0,
                    marker_number INTEGER,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT NOT NULL,
                    version_tag TEXT NOT NULL,
                    ptx_path TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    tracks_json TEXT NOT NULL,
                    markers_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alias_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pattern TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL,
                    canonical_prefix TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS kv_store (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );
                """
            )

    # --- Revisions ---

    def add_revisions(self, items: list[RevisionItem]) -> list[RevisionItem]:
        now = utc_now_iso()
        saved: list[RevisionItem] = []
        with self._lock, self._connect() as conn:
            for item in items:
                cur = conn.execute(
                    """
                    INSERT INTO revisions (
                        session_label, timestamp_str, seconds, end_timestamp_str,
                        note, category, color_index, parser_tier, done, marker_number, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.session_label,
                        item.timestamp_str,
                        item.seconds,
                        item.end_timestamp_str,
                        item.note,
                        item.category,
                        item.color_index,
                        item.parser_tier,
                        int(item.done),
                        item.marker_number,
                        now,
                    ),
                )
                saved.append(item.model_copy(update={"id": int(cur.lastrowid)}))
        return saved

    def list_revisions(self, session_label: Optional[str] = None) -> list[RevisionItem]:
        with self._lock, self._connect() as conn:
            if session_label:
                rows = conn.execute(
                    "SELECT * FROM revisions WHERE session_label = ? ORDER BY seconds ASC, id ASC",
                    (session_label,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM revisions ORDER BY seconds ASC, id ASC"
                ).fetchall()
        return [
            RevisionItem(
                id=r["id"],
                session_label=r["session_label"],
                timestamp_str=r["timestamp_str"],
                seconds=r["seconds"],
                end_timestamp_str=r["end_timestamp_str"],
                note=r["note"],
                category=r["category"],
                color_index=r["color_index"],
                parser_tier=r["parser_tier"],
                done=bool(r["done"]),
                marker_number=r["marker_number"],
            )
            for r in rows
        ]

    def update_revision(
        self,
        rev_id: int,
        *,
        done: Optional[bool] = None,
        marker_number: Optional[int] = None,
        note: Optional[str] = None,
    ) -> Optional[RevisionItem]:
        updates: list[str] = []
        params: list[Any] = []
        if done is not None:
            updates.append("done = ?")
            params.append(int(done))
        if marker_number is not None:
            updates.append("marker_number = ?")
            params.append(marker_number)
        if note is not None:
            updates.append("note = ?")
            params.append(note)
        if not updates:
            return self.get_revision(rev_id)
        params.append(rev_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE revisions SET {', '.join(updates)} WHERE id = ?", params
            )
        return self.get_revision(rev_id)

    def get_revision(self, rev_id: int) -> Optional[RevisionItem]:
        with self._lock, self._connect() as conn:
            r = conn.execute("SELECT * FROM revisions WHERE id = ?", (rev_id,)).fetchone()
        if not r:
            return None
        return RevisionItem(
            id=r["id"],
            session_label=r["session_label"],
            timestamp_str=r["timestamp_str"],
            seconds=r["seconds"],
            end_timestamp_str=r["end_timestamp_str"],
            note=r["note"],
            category=r["category"],
            color_index=r["color_index"],
            parser_tier=r["parser_tier"],
            done=bool(r["done"]),
            marker_number=r["marker_number"],
        )

    def delete_revision(self, rev_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM revisions WHERE id = ?", (rev_id,))
            return cur.rowcount > 0

    def clear_revisions(self, session_label: Optional[str] = None) -> int:
        with self._lock, self._connect() as conn:
            if session_label:
                cur = conn.execute(
                    "DELETE FROM revisions WHERE session_label = ?", (session_label,)
                )
            else:
                cur = conn.execute("DELETE FROM revisions")
            return cur.rowcount

    # --- Snapshots ---

    def save_snapshot(self, snapshot: MixSnapshot) -> MixSnapshot:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO snapshots (
                    label, version_tag, ptx_path, notes, created_at, tracks_json, markers_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.label,
                    snapshot.version_tag,
                    snapshot.ptx_path,
                    snapshot.notes,
                    snapshot.created_at,
                    json.dumps([t.model_dump() for t in snapshot.tracks]),
                    json.dumps([m.model_dump() for m in snapshot.markers]),
                ),
            )
            return snapshot.model_copy(update={"id": int(cur.lastrowid)})

    def list_snapshots(self) -> list[MixSnapshot]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM snapshots ORDER BY id DESC").fetchall()
        return [
            MixSnapshot(
                id=r["id"],
                label=r["label"],
                version_tag=r["version_tag"],
                ptx_path=r["ptx_path"],
                notes=r["notes"],
                created_at=r["created_at"],
                tracks=[TrackInfo(**t) for t in json.loads(r["tracks_json"])],
                markers=[MemoryLocationInfo(**m) for m in json.loads(r["markers_json"])],
            )
            for r in rows
        ]

    def get_snapshot(self, snap_id: int) -> Optional[MixSnapshot]:
        with self._lock, self._connect() as conn:
            r = conn.execute("SELECT * FROM snapshots WHERE id = ?", (snap_id,)).fetchone()
        if not r:
            return None
        return MixSnapshot(
            id=r["id"],
            label=r["label"],
            version_tag=r["version_tag"],
            ptx_path=r["ptx_path"],
            notes=r["notes"],
            created_at=r["created_at"],
            tracks=[TrackInfo(**t) for t in json.loads(r["tracks_json"])],
            markers=[MemoryLocationInfo(**m) for m in json.loads(r["markers_json"])],
        )

    # --- Custom alias rules ---

    def list_alias_rules(self) -> list[CustomAliasRule]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM alias_rules ORDER BY id ASC").fetchall()
        return [
            CustomAliasRule(
                id=r["id"],
                pattern=r["pattern"],
                category=r["category"],
                canonical_prefix=r["canonical_prefix"],
                notes=r["notes"],
            )
            for r in rows
        ]

    def upsert_alias_rule(self, rule: CustomAliasRule) -> CustomAliasRule:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alias_rules (pattern, category, canonical_prefix, notes)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(pattern) DO UPDATE SET
                    category = excluded.category,
                    canonical_prefix = excluded.canonical_prefix,
                    notes = excluded.notes
                """,
                (rule.pattern.lower().strip(), rule.category, rule.canonical_prefix, rule.notes),
            )
            row = conn.execute(
                "SELECT * FROM alias_rules WHERE pattern = ?", (rule.pattern.lower().strip(),)
            ).fetchone()
        return CustomAliasRule(
            id=row["id"],
            pattern=row["pattern"],
            category=row["category"],
            canonical_prefix=row["canonical_prefix"],
            notes=row["notes"],
        )

    def delete_alias_rule(self, rule_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM alias_rules WHERE id = ?", (rule_id,))
            return cur.rowcount > 0

    # --- Presets ---

    def get_solo_presets(self) -> list[SoloPreset]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value_json FROM kv_store WHERE key = 'solo_presets'").fetchone()
        if not row:
            return list(DEFAULT_SOLO_PRESETS)
        return [SoloPreset(**p) for p in json.loads(row["value_json"])]

    def get_deliverable_presets(self) -> list[DeliverableSpec]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM kv_store WHERE key = 'deliverable_presets'"
            ).fetchone()
        if not row:
            return list(DEFAULT_DELIVERABLES)
        return [DeliverableSpec(**p) for p in json.loads(row["value_json"])]

    def save_deliverable_presets(self, presets: list[DeliverableSpec]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO kv_store (key, value_json) VALUES ('deliverable_presets', ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
                """,
                (json.dumps([p.model_dump() for p in presets]),),
            )
