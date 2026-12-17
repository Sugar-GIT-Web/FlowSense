"""Semi-synthetic anomaly injection on an independent copy of real background traffic."""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .common import atomic_write_json, now_iso, read_json

INJECTION_TYPES = ["spike", "drop", "sustained_high", "level_shift", "periodic_anomaly", "mixed"]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _place_windows(n: int, count: int, dur: int, rng: np.random.Generator, occupied: list[tuple[int, int]],
                   margin: int) -> list[tuple[int, int]]:
    placed = []
    for _ in range(count):
        found = None
        for _try in range(500):
            if n - 2 * margin - dur <= 0:
                break
            i0 = int(rng.integers(margin, n - margin - dur))
            i1 = i0 + dur - 1
            if all(i1 < a or i0 > b for a, b in occupied + placed):
                found = (i0, i1)
                break
        if found:
            placed.append(found)
    return placed


def _factor_series(atype: str, length: int, strength: float, rng: np.random.Generator, interval_seconds: float) -> np.ndarray:
    strength = max(float(strength), 1.05)
    if atype == "spike":
        return np.full(length, strength, dtype=float)
    if atype == "drop":
        return np.full(length, 1.0 / strength, dtype=float)
    if atype == "sustained_high":
        target = 1.0 + 0.5 * (strength - 1.0)
        return np.full(length, target, dtype=float)
    if atype == "periodic_anomaly":
        amp = 0.5 * (strength - 1.0)
        period = max(2.0, (24.0 * 3600.0 / max(interval_seconds, 1.0)) / 2.0)
        t = np.arange(length, dtype=float)
        return 1.0 + amp * np.maximum(0.0, np.sin(2.0 * np.pi * t / period))
    if atype == "level_shift":
        target = 1.0 + 0.5 * (strength - 1.0)
        ramp = np.linspace(1.0, target, length)
        return ramp
    return np.full(length, strength, dtype=float)


def _apply_factor(df: pd.DataFrame, cols: list[str], i0: int, factors: np.ndarray, persistent: bool = False) -> None:
    for c in cols:
        if c not in df.columns:
            continue
        s = pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float).copy()
        if len(factors) > 0:
            if persistent:
                s[i0:] *= factors
            else:
                s[i0:i0 + len(factors)] *= factors
        if c != "traffic_bytes":
            if c == "flow_records":
                pass
        df[c] = np.where(np.isfinite(s), np.round(np.maximum(s, 0.0), 2), np.nan)


def inject_anomalies(input_csv: str | Path, out_dir: str | Path, *, types: list[str] | None = None,
                     count_per_type: int = 1, strength: float = 2.0, duration_minutes: float = 60.0,
                     seed: int = 2026, granularity: str = "auto") -> dict[str, Any]:
    src = Path(input_csv)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(src, encoding="utf-8-sig")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    df = df[df["timestamp"].notna()].sort_values("timestamp").reset_index(drop=True)
    if len(df) < 30:
        raise ValueError("real background too short for injection (<30 points)")
    interval = float(df["timestamp"].diff().dropna().dt.total_seconds().median())
    if granularity != "auto":
        expected = 600.0 if granularity == "10m" else (3600.0 if granularity == "1h" else None)
        if expected and abs(interval - expected) > 1:
            raise ValueError(f"granularity {granularity} mismatch: data interval={interval}s")
    dur = max(1, int(round(float(duration_minutes) * 60.0 / max(interval, 1.0))))
    types = types or ["spike", "drop", "sustained_high", "level_shift", "periodic_anomaly", "mixed"]
    rng = np.random.default_rng(int(seed))
    background = df.copy()
    work = df.copy()
    # Copy background untouched for provenance.
    shutil.copy2(src, out / "background.csv")
    margin = max(3, int(round(len(df) * 0.03)))
    occupied: list[tuple[int, int]] = []
    truth: list[dict[str, Any]] = []
    inj_idx = 0
    metric_cols = ["traffic_bytes", "packets", "flow_records"]
    # Build deterministic job list; persistent level_shift jobs are placed last so they do not
    # consume the remaining timeline before transient injections are scheduled.
    jobs: list[str] = []
    mixed_cycle = ["spike", "drop", "sustained_high", "level_shift", "periodic_anomaly"]
    mixed_offset = 0
    for atype in types:
        for _k in range(max(1, int(count_per_type))):
            if atype == "mixed":
                jobs.append(mixed_cycle[mixed_offset % len(mixed_cycle)])
                mixed_offset += 1
            else:
                jobs.append(atype)
    jobs = [j for j in jobs if j != "level_shift"] + [j for j in jobs if j == "level_shift"]
    for actual_type in jobs:
        windows = _place_windows(len(df), 1, dur, rng, occupied, margin)
        if not windows:
            continue
        i0, i1 = windows[0]
        persistent = actual_type == "level_shift"
        factors = _factor_series(actual_type, dur, strength, rng, interval)
        if actual_type == "level_shift":
            # slow ramp over duration then persist at shifted level
            factors_full = np.ones(len(df) - i0, dtype=float)
            factors_full[:dur] = factors
            factors_full[dur:] = factors[-1]
            _apply_factor(work, ["traffic_bytes", "packets"], i0, factors_full, persistent=False)
            fr = pd.to_numeric(work["flow_records"], errors="coerce").to_numpy(dtype=float) if "flow_records" in work.columns else None
            if fr is not None:
                fr[i0:] *= np.sqrt(factors_full)
                work["flow_records"] = np.round(np.maximum(fr, 0.0), 2)
            i1 = len(df) - 1
            mult_desc = {"min": float(np.min(factors_full)), "max": float(np.max(factors_full)), "shape": "slow_ramp_then_persist"}
        else:
            _apply_factor(work, ["traffic_bytes", "packets"], i0, factors, persistent=False)
            fr = pd.to_numeric(work["flow_records"], errors="coerce").to_numpy(dtype=float) if "flow_records" in work.columns else None
            if fr is not None:
                fr[i0:i0 + len(factors)] *= np.sqrt(factors)
                work["flow_records"] = np.round(np.maximum(fr, 0.0), 2)
            mult_desc = {"min": float(np.min(factors)), "max": float(np.max(factors)), "shape": "window"}
        occupied.append((i0, i1))
        inj_idx += 1
        bvals = pd.to_numeric(background["traffic_bytes"], errors="coerce").to_numpy(dtype=float)
        wvals = pd.to_numeric(work["traffic_bytes"], errors="coerce").to_numpy(dtype=float)
        delta = wvals[i0:i1 + 1] - bvals[i0:i1 + 1]
        truth.append({
            "injection_id": f"INJ{inj_idx:03d}",
            "anomaly_type": actual_type,
            "metric": "traffic_bytes",
            "start_index": int(i0), "end_index": int(i1),
            "start_time": df["timestamp"].iloc[i0].isoformat(),
            "end_time": df["timestamp"].iloc[i1].isoformat(),
            "duration_points": int(i1 - i0 + 1),
            "strength": float(strength),
            "multiplier": mult_desc,
            "affected_metrics": [c for c in metric_cols if c in work.columns],
            "injected_delta_sum": float(np.nansum(delta)),
            "injected_delta_max_abs": float(np.nanmax(np.abs(delta))) if len(delta) else None,
            "note": "injected into real background copy; background may contain real anomalies",
        })
    work["timestamp"] = df["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    work.to_csv(out / "data.csv", index=False, encoding="utf-8-sig")
    truth_doc = {
        "dataset_id": f"semisynth_{src.parent.name}_seed{seed}",
        "source_dataset": "CESNET-TimeSeries24 (institutions level)",
        "schema_version": 1,
        "generated_at": now_iso(),
        "seed": int(seed),
        "granularity": granularity,
        "interval_seconds": interval,
        "points": int(len(df)),
        "total_points": int(len(df)),
        "background_csv": str((out / "background.csv").resolve()),
        "background_sha256": _sha256(out / "background.csv"),
        "injected_csv": str((out / "data.csv").resolve()),
        "injected_sha256": _sha256(out / "data.csv"),
        "parameters": {"types": types, "count_per_type": int(count_per_type), "strength": float(strength),
                       "duration_minutes": float(duration_minutes), "duration_points": dur, "seed": int(seed),
                       "granularity": granularity, "interval_seconds": interval},
        "events": truth,
        "notes": ["truth.json 仅用于评价阶段，检测流程不得读取",
                  "真实背景可能本身包含未标注异常；评价时需同时报告背景告警与注入后新增告警，不得把全部非注入告警视为误报"],
    }
    atomic_write_json(out / "truth.json", truth_doc)
    return truth_doc
