"""Stage 2: time-series preparation, statistics, periodicity and robust baseline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .common import atomic_write_json, clean_array, now_iso, read_json, safe_float, to_iso
from .profiling import load_clean


def align_time_grid(
    clean: pd.DataFrame,
    profile: dict[str, Any],
    tolerance_ratio: float = 0.15,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Align clean data onto a regular grid with small-drift tolerance.

    - Original clean.csv timestamps are never modified; only the in-memory grid
      index is aligned to nearest grid point (anchor = first timestamp).
    - Points within ``tolerance_ratio * interval`` of a grid point are snapped
      and every adjustment is recorded (original time, aligned time, delta).
    - Distinct samples are never merged: a grid-index collision raises an error.
    - Real missing points produce empty grid slots (NaN) exactly as before;
      values are copied unchanged (verified by non-null count preservation).
    """
    df = clean.sort_values("timestamp", kind="mergesort").drop_duplicates("timestamp", keep="first")
    df = df.set_index("timestamp")
    interval = float(profile.get("interval_seconds") or 0)
    if interval <= 0 or len(df) < 2:
        return df, {"enabled": False, "reason": "interval<=0 或点数<2", "grid_points": int(len(df)), "input_points": int(len(df))}
    tolerance = max(1.0, float(tolerance_ratio) * interval)
    ts = df.index
    t0 = ts[0]
    elapsed = np.asarray((ts - t0).total_seconds(), dtype=float)
    idx_float = elapsed / interval
    grid_idx = np.rint(idx_float).astype(np.int64)
    residual = elapsed - grid_idx * interval
    # grid index must be nonnegative and unique (never merge distinct samples)
    collisions = {}
    counts = {}
    for pos, gi in enumerate(grid_idx.tolist()):
        counts[gi] = counts.get(gi, 0) + 1
    collisions = {str(k): v for k, v in counts.items() if v > 1}
    if collisions:
        raise ValueError(f"时间网格对齐冲突：不同采样点映射到同一网格索引 {list(collisions.items())[:5]}；请检查重复/过近时间戳")
    if (grid_idx < 0).any():
        raise ValueError("时间网格对齐失败：存在早于首点锚点的时间戳")
    max_idx = int(grid_idx.max())
    grid = pd.date_range(start=t0, periods=max_idx + 1, freq=pd.Timedelta(seconds=interval))
    # Map rows to snapped grid indices (unique by check above) and reindex to keep gaps as NaN.
    aligned = df.copy()
    aligned.index = pd.DatetimeIndex([grid[int(i)] for i in grid_idx])
    aligned = aligned.reindex(grid)
    adjustments = []
    beyond_tol = 0
    adjusted_count = 0
    max_adjust = 0.0
    orig_non_null = {c: int(pd.Series(df[c]).notna().sum()) for c in df.columns}
    for pos, gi in enumerate(grid_idx.tolist()):
        resid = float(residual[pos])
        if abs(resid) > 1e-6:
            adjusted_count += 1
            max_adjust = max(max_adjust, abs(resid))
            within = abs(resid) <= tolerance
            if not within:
                beyond_tol += 1
            adjustments.append({
                "original_time": to_iso(ts[pos]),
                "aligned_time": to_iso(grid[gi]),
                "grid_index": int(gi),
                "adjustment_seconds": round(-resid, 3),
                "abs_adjustment_seconds": round(abs(resid), 3),
                "within_tolerance": bool(within),
            })
    aligned_non_null = {c: int(pd.Series(aligned[c]).notna().sum()) for c in df.columns}
    values_preserved = all(orig_non_null[c] == aligned_non_null[c] for c in df.columns)
    if not values_preserved:
        raise ValueError("时间网格对齐后非空值计数发生变化，拒绝继续分析")
    # Real gaps: grid slots between consecutive mapped indices (missing timestamps remain NaN)
    gaps = []
    grid_idx_sorted = np.sort(grid_idx)
    for a, b in zip(grid_idx_sorted[:-1], grid_idx_sorted[1:]):
        if b - a > 1:
            gaps.append({"prev_index": int(a), "next_index": int(b), "missing_points": int(b - a - 1),
                         "prev_time": to_iso(grid[int(a)]), "next_time": to_iso(grid[int(b)])})
    record = {
        "enabled": True,
        "method": "nearest_grid_with_tolerance",
        "interval_seconds": interval,
        "tolerance_seconds": round(float(tolerance), 3),
        "tolerance_ratio": float(tolerance_ratio),
        "anchor_time": to_iso(t0),
        "input_points": int(len(df)),
        "grid_points": int(len(grid)),
        "grid_start": to_iso(grid[0]),
        "grid_end": to_iso(grid[-1]),
        "adjusted_points": int(adjusted_count),
        "max_abs_adjustment_seconds": round(float(max_adjust), 3),
        "points_beyond_tolerance": int(beyond_tol),
        "duplicate_grid_indices": 0,
        "real_gap_count": int(len(gaps)),
        "real_gap_missing_points": int(sum(g["missing_points"] for g in gaps)),
        "gaps": gaps,
        "values_preserved_non_null_counts": bool(values_preserved),
        "original_non_null_counts": orig_non_null,
        "aligned_non_null_counts": aligned_non_null,
        "adjustments": adjustments,
        "note": "仅对小幅时间戳漂移按最近网格点对齐，保留原始 clean.csv 时间；不插值、不改变流量数值、不合并不同采样点；真实缺口仍为空值。",
    }
    return aligned, record


def build_grid(clean: pd.DataFrame, profile: dict[str, Any], return_alignment: bool = False):
    """Return clean data indexed on a regular time grid (gaps become NaN)."""
    df, alignment = align_time_grid(clean, profile)
    if return_alignment:
        return df, alignment
    return df


def analyzed_series(df: pd.DataFrame, profile: dict[str, Any], limit_metric: str | None = None) -> dict[str, pd.Series]:
    """Build analysis series for each metric (diff for cumulative counters)."""
    out: dict[str, pd.Series] = {}
    for col in profile.get("metric_columns", []):
        if col not in df.columns:
            continue
        if limit_metric and col != limit_metric:
            continue
        s = pd.to_numeric(df[col], errors="coerce").astype(float)
        sem = profile.get("metric_semantics", {}).get(col, {})
        if sem.get("type") == "cumulative_counter":
            d = s.diff()
            d[d < 0] = np.nan
            out[col] = d
        else:
            out[col] = s
    return out


def phase_keys(index: pd.DatetimeIndex, span_days: float | None = None) -> list[str]:
    """Return seasonal phase key per point.

    Phase = weekday-type (workday W / weekend E) + time-of-day. Sub-hourly
    series use HH:MM, otherwise hour-of-day. ``span_days`` is accepted for
    compatibility and ignored.
    """
    del span_days
    if len(index) < 2:
        return [("W" if ts.weekday() < 5 else "E") + " " + str(ts.hour) for ts in index]
    step = float((index[1] - index[0]).total_seconds())
    if 0 < step <= 1800 and step % 60 == 0:
        return [("W" if ts.weekday() < 5 else "E") + " " + f"{ts.hour:02d}:{ts.minute:02d}" for ts in index]
    return [("W" if ts.weekday() < 5 else "E") + " " + str(ts.hour) for ts in index]


def seasonal_baseline(
    s: pd.Series,
    phases: list[str],
    band: float = 3.5,
    min_phase_history: int = 1,
    exclude: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Causal seasonal baseline: compare each point with previous samples of the same phase.

    ``exclude`` marks prior points (e.g. first-pass anomalies) that must not
    pollute the baseline (two-pass robust baseline).
    """
    values = s.to_numpy(dtype=float)
    n = len(values)
    expected = np.full(n, np.nan)
    lower = np.full(n, np.nan)
    upper = np.full(n, np.nan)
    groups: dict[str, list[int]] = {}
    for i, ph in enumerate(phases):
        groups.setdefault(ph, []).append(i)
    for idxs in groups.values():
        prior: list[float] = []
        for i in idxs:
            if len(prior) >= min_phase_history:
                arr = np.asarray(prior, dtype=float)
                med = float(np.median(arr))
                mad = float(np.median(np.abs(arr - med)))
                scale = max(1.4826 * mad, 0.10 * abs(med))
                if scale <= 1e-9:
                    std = float(np.std(arr))
                    scale = std if std > 1e-9 else max(abs(med) * 0.10, 1e-6)
                expected[i] = med
                lower[i] = med - band * scale
                upper[i] = med + band * scale
            if not np.isnan(values[i]) and not (exclude is not None and exclude[i]):
                prior.append(float(values[i]))
    return expected, lower, upper


def _stats(s: pd.Series) -> dict[str, Any]:
    valid = s.dropna()
    if len(valid) == 0:
        return {"count": 0}
    std = float(valid.std(ddof=1)) if len(valid) > 1 else 0.0
    return {
        "count": int(len(valid)),
        "missing": int(s.isna().sum()),
        "zero_count": int((valid == 0).sum()),
        "mean": safe_float(valid.mean()),
        "median": safe_float(valid.median()),
        "std": safe_float(std),
        "cv": safe_float(std / abs(float(valid.mean()))) if float(valid.mean()) != 0 else None,
        "min": safe_float(valid.min()),
        "max": safe_float(valid.max()),
        "p01": safe_float(valid.quantile(0.01)),
        "p05": safe_float(valid.quantile(0.05)),
        "p25": safe_float(valid.quantile(0.25)),
        "p75": safe_float(valid.quantile(0.75)),
        "p95": safe_float(valid.quantile(0.95)),
        "p99": safe_float(valid.quantile(0.99)),
        "skew": safe_float(valid.skew()) if len(valid) > 2 else None,
        "kurtosis": safe_float(valid.kurt()) if len(valid) > 3 else None,
    }


def _periodicity(s: pd.Series, phases: list[str], interval: float, span_days: float = 0.0) -> dict[str, Any]:
    valid = s.dropna()
    out: dict[str, Any] = {}
    if len(valid) < 10:
        return out
    phase_values = [p for p, v in zip(phases, s.notna()) if v]
    phase_s = pd.Series(phase_values, dtype="object")
    phase_counts = phase_s.value_counts() if len(phase_s) else pd.Series(dtype=int)
    covered = phase_s.map(phase_counts).to_numpy(dtype=float) if len(phase_s) else np.array([])
    coverage_ge2 = float((covered >= 2).mean()) if len(covered) else 0.0
    # Avoid degenerate periodicity on very short series where each phase has only one sample.
    reliable = bool(len(valid) >= 30 and span_days >= 3.0 and len(phase_counts) >= 2
                    and coverage_ge2 >= 0.5 and (phase_counts.max() >= 2 if len(phase_counts) else False))
    out["phase_variance_reliable"] = reliable
    out["phase_sample_coverage_ge2"] = round(coverage_ge2, 4)
    if reliable and float(valid.var()) > 0:
        tmp = pd.DataFrame({"v": valid.to_numpy(), "ph": phase_values})
        grp = tmp.groupby("ph")["v"].transform("mean")
        resid_var = float((tmp["v"] - grp).var())
        out["phase_variance_explained"] = round(max(0.0, 1.0 - resid_var / float(valid.var())), 4)
    else:
        out["phase_variance_explained"] = None
        out["phase_variance_unreliable_reason"] = (
            f"周期解释率不可靠：样本 {len(valid)} 点、跨度 {span_days:.2f} 天、相位=2样本覆盖率 {coverage_ge2:.2f}；"
            "极短序列/相位样本不足时不计算该指标")
    for label, seconds in (("lag_day", 86400.0), ("lag_week", 604800.0)):
        lag = int(round(seconds / interval)) if interval > 0 else 0
        if lag >= 2 and lag < len(valid) / 2 and span_days >= 3.0:
            try:
                ac = valid.autocorr(lag=lag)
                out[f"autocorr_{label}"] = safe_float(ac)
            except Exception:
                out[f"autocorr_{label}"] = None
    return out


def run_analysis(
    input_dir: str | Path,
    out_dir: str | Path,
    config: dict[str, Any],
    limit_metric: str | None = None,
) -> dict[str, Any]:
    """Run statistics/periodicity analysis and write ``metrics.json``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    clean, profile = load_clean(input_dir)
    df, alignment = align_time_grid(clean, profile)
    atomic_write_json(out / "time_alignment.json", alignment)
    alignment_summary = {k: v for k, v in alignment.items() if k not in {"adjustments", "gaps"}}
    alignment_summary["gaps_summary"] = alignment.get("gaps", [])
    alignment_summary["alignment_file"] = str((out / "time_alignment.json").resolve())
    interval = float(profile.get("interval_seconds") or 0)
    ts_index = df.index
    n = len(ts_index)
    span_days = float((ts_index[-1] - ts_index[0]).total_seconds() / 86400.0) if n > 1 else 0.0
    phases = phase_keys(ts_index, span_days)

    series_map = analyzed_series(df, profile, limit_metric=limit_metric)
    band = float(config["detection"]["seasonal"]["band"])
    min_hist = int(config["detection"]["seasonal"]["min_phase_history"])

    unit_conversion: dict[str, Any] = {}
    metrics: dict[str, Any] = {}
    series_json: dict[str, list[float | None]] = {}
    baseline_json: dict[str, Any] = {}
    peak_phases: dict[str, Any] = {}

    for col, s in series_map.items():
        sem = dict(profile.get("metric_semantics", {}).get(col, {}))
        expected, lower, upper = seasonal_baseline(s, phases, band=band, min_phase_history=min_hist)
        xv = s.to_numpy(dtype=float)
        for _ in range(2):
            anom = np.isfinite(expected) & ((xv > upper) | (xv < lower))
            if not anom.any():
                break
            expected, lower, upper = seasonal_baseline(
                s, phases, band=band, min_phase_history=min_hist, exclude=anom
            )
        valid_exp = expected[~np.isnan(expected)]
        sem["baseline_expected_coverage"] = round(float(len(valid_exp) / max(n, 1)), 4)
        if sem.get("type") == "cumulative_counter":
            sem["analysis_transform"] = "一阶差分后分析（负差分为计数器复位/回绕，置为空值）"
            unit_conversion[col] = {"from": "cumulative bytes", "to": "bytes/interval", "formula": "diff(value)"}
        elif sem.get("type") == "interval_volume" and interval > 0:
            unit_conversion[col] = {
                "from": "bytes/interval",
                "to": "Mbps",
                "formula": f"value * 8 / {interval:g} / 1e6",
            }
        elif sem.get("type") == "packet_count" and interval > 0:
            unit_conversion[col] = {"from": "packets/interval", "to": "pps", "formula": f"value / {interval:g}"}
        elif sem.get("type") == "rate":
            unit_conversion[col] = {"from": sem.get("unit", "rate"), "to": sem.get("unit", "rate"), "formula": "value"}
        else:
            unit_conversion[col] = {"from": sem.get("unit", ""), "to": sem.get("unit", ""), "formula": "value"}

        stat = _stats(s)
        period = _periodicity(s, phases, interval, span_days=span_days)
        exp_phase = pd.Series(expected).groupby(np.asarray(phases)).mean().dropna().sort_values(ascending=False)
        top_n = max(1, int(round(len(exp_phase) * 0.25)))
        peak_list = [
            {"phase": str(k), "expected_mean": safe_float(v)} for k, v in exp_phase.head(top_n).items()
        ]
        peak_phases[col] = peak_list
        metrics[col] = {
            "semantics": sem,
            "stats": stat,
            "periodicity": period,
            "baseline": {
                "method": "seasonal_median_mad_causal",
                "band": band,
                "min_phase_history": min_hist,
                "phase_definition": "HH:MM" if 0 < interval <= 1800 else "hour",
                "expected_coverage": sem["baseline_expected_coverage"],
                "gap_points": int(np.isnan(expected).sum()),
            },
        }
        series_json[col] = clean_array(s.to_numpy(dtype=float))
        baseline_json[col] = {
            "expected": clean_array(expected),
            "lower": clean_array(lower),
            "upper": clean_array(upper),
        }

    result: dict[str, Any] = {
        "dataset_id": profile.get("dataset_id"),
        "generated_at": now_iso(),
        "interval_seconds": interval,
        "span_days": round(span_days, 3),
        "points": int(n),
        "timestamps": [to_iso(t) for t in ts_index],
        "unit_conversion": unit_conversion,
        "metrics": metrics,
        "peak_phases": peak_phases,
        "series": series_json,
        "baseline": baseline_json,
        "time_alignment": alignment_summary,
        "time_range": profile.get("time_range"),
    }
    atomic_write_json(out / "metrics.json", result)
    return result


def load_metrics(path_or_dir: str | Path) -> dict[str, Any]:
    """Load ``metrics.json`` from a file or run directory."""
    p = Path(path_or_dir)
    if p.is_dir():
        p = p / "metrics.json"
    return read_json(p)
