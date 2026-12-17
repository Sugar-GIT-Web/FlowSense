"""Stage 3: deterministic anomaly detection algorithms and event building."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .analysis import phase_keys
from .common import atomic_write_json, now_iso, read_json, safe_float
from .profiling import load_clean


def _runs(mask: np.ndarray, gap: int = 0) -> list[tuple[int, int]]:
    """Return inclusive index intervals of True runs, merging gaps <= ``gap``."""
    idx = np.where(mask)[0]
    if len(idx) == 0:
        return []
    runs: list[tuple[int, int]] = []
    start = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev - 1 <= gap:
            prev = i
            continue
        runs.append((start, prev))
        start = prev = i
    runs.append((start, prev))
    return runs


def _trailing_median_mad(x: np.ndarray, window: int, min_periods: int) -> tuple[np.ndarray, np.ndarray]:
    """Causal trailing median and MAD using only points strictly before t."""
    n = len(x)
    med = np.full(n, np.nan)
    mad = np.full(n, np.nan)
    for t in range(1, n):
        seg = x[max(0, t - window) : t]
        seg = seg[~np.isnan(seg)]
        if len(seg) >= min_periods:
            m = float(np.median(seg))
            med[t] = m
            mad[t] = 1.4826 * float(np.median(np.abs(seg - m)))
    return med, mad


def _fill_scale(scale: np.ndarray, base: np.ndarray) -> np.ndarray:
    out = scale.copy()
    fallback = np.maximum(np.abs(base) * 0.05, 1e-6)
    bad = np.isnan(out) | (out <= 1e-9)
    out[bad] = fallback[bad]
    return out


def _avg_path(n: int) -> float:
    if n <= 1:
        return 0.0
    return 2.0 * (np.log(n - 1) + 0.5772156649) - 2.0 * (n - 1) / n


def _build_tree(x: np.ndarray, depth: int, limit: int, rng: np.random.Generator) -> dict[str, Any]:
    if depth >= limit or len(x) <= 1:
        return {"size": len(x)}
    dims = [j for j in range(x.shape[1]) if float(np.max(x[:, j]) - np.min(x[:, j])) > 1e-12]
    if not dims:
        return {"size": len(x)}
    j = int(rng.choice(dims))
    lo, hi = float(np.min(x[:, j])), float(np.max(x[:, j]))
    split = lo + float(rng.random()) * (hi - lo)
    left = x[x[:, j] < split]
    right = x[x[:, j] >= split]
    if len(left) == 0 or len(right) == 0:
        return {"size": len(x)}
    return {
        "dim": j,
        "split": split,
        "left": _build_tree(left, depth + 1, limit, rng),
        "right": _build_tree(right, depth + 1, limit, rng),
    }


def _path_lengths(node: dict[str, Any], x: np.ndarray, depth: int = 0) -> np.ndarray:
    m = len(x)
    if "size" in node:
        return np.full(m, depth + _avg_path(int(node["size"])))
    out = np.empty(m)
    mask = x[:, int(node["dim"])] < float(node["split"])
    if mask.any():
        out[mask] = _path_lengths(node["left"], x[mask], depth + 1)
    if (~mask).any():
        out[~mask] = _path_lengths(node["right"], x[~mask], depth + 1)
    return out


def _iforest_features(x: np.ndarray, index: pd.DatetimeIndex) -> np.ndarray:
    s = pd.Series(x)
    roll_mean = s.shift(1).rolling(48, min_periods=12).mean().to_numpy()
    roll_std = s.shift(1).rolling(48, min_periods=12).std().to_numpy()
    delta = s.diff().to_numpy()
    hour = np.array([ts.hour for ts in index], dtype=float)
    feats = np.column_stack(
        [x, roll_mean, roll_std, delta, np.sin(2 * np.pi * hour / 24.0), np.cos(2 * np.pi * hour / 24.0)]
    )
    return feats


def iforest_scores(
    x: np.ndarray,
    index: pd.DatetimeIndex,
    n_trees: int = 100,
    sample_size: int = 256,
    seed: int = 42,
) -> np.ndarray:
    """Deterministic Isolation Forest anomaly score (lower is normal)."""
    feats = _iforest_features(x, index)
    valid = ~np.isnan(feats).any(axis=1)
    out = np.full(len(x), np.nan)
    if valid.sum() < 10:
        return out
    fv = feats[valid]
    med = np.median(fv, axis=0)
    q75 = np.percentile(fv, 75, axis=0)
    q25 = np.percentile(fv, 25, axis=0)
    iqr = np.where(q75 - q25 > 1e-12, q75 - q25, 1.0)
    z = (fv - med) / iqr
    rng = np.random.default_rng(seed)
    n = len(z)
    sub = min(sample_size, n)
    depth_limit = int(np.ceil(np.log2(max(sub, 2))))
    c_n = _avg_path(sub)
    path_sum = np.zeros(n)
    for _ in range(n_trees):
        idx = rng.choice(n, size=sub, replace=False)
        tree = _build_tree(z[idx], 0, depth_limit, rng)
        path_sum += _path_lengths(tree, z)
    scores = 2.0 ** (-(path_sum / n_trees) / max(c_n, 1e-9))
    out[valid] = scores
    return out


def _standardized_residual_array(resid: np.ndarray, base: np.ndarray) -> np.ndarray:
    """Causal robust standardization of residuals using trailing median and MAD."""
    center, mad = _trailing_median_mad(resid, 288, 12)
    floor = np.maximum(np.abs(base) * 0.08, 1e-6)
    scale = np.where(np.isnan(mad), floor, np.maximum(np.where(np.isnan(mad), 0.0, mad), floor))
    scale = np.where(scale <= 1e-9, 1e-6, scale)
    center = np.where(np.isnan(center), 0.0, center)
    return (resid - center) / scale


def detect_metric(
    metric: str,
    x: np.ndarray,
    index: pd.DatetimeIndex,
    baseline: dict[str, Any],
    cfg: dict[str, Any],
    causal: bool = False,
    enabled_methods: set[str] | None = None,
) -> tuple[dict[str, Any], np.ndarray, np.ndarray]:
    """Run applicable detectors on one metric series."""
    det_cfg = cfg["detection"]
    n = len(x)
    expected = np.asarray(baseline.get("expected", [np.nan] * n), dtype=float)
    lower = np.asarray(baseline.get("lower", [np.nan] * n), dtype=float)
    upper = np.asarray(baseline.get("upper", [np.nan] * n), dtype=float)
    span_days = float((index[-1] - index[0]).total_seconds() / 86400.0) if n > 1 else 0.0
    phases = phase_keys(index, span_days)
    valid = ~np.isnan(x)

    sx = pd.Series(x)
    tr_med = sx.shift(1).rolling(288, min_periods=12).median().to_numpy()
    resid = np.where(np.isnan(expected), x - tr_med, x - expected)
    base_for_floor = np.where(np.isnan(expected), tr_med, expected)
    floor = np.maximum(np.abs(base_for_floor) * 0.08, 1e-6)

    detections: dict[str, dict[str, Any]] = {}
    flags_by_detector: dict[str, np.ndarray] = {}
    scores_by_detector: dict[str, np.ndarray] = {}

    rz = det_cfg["rolling_z"]
    w = int(rz["window"])
    mp = int(rz["min_periods"])
    r_med, r_mad = _trailing_median_mad(resid, w, mp)
    r_mean = np.where(np.isnan(r_med), 0.0, r_med)
    r_scale = np.where(np.isnan(r_mad), floor, np.maximum(np.where(np.isnan(r_mad), 0.0, r_mad), floor))
    r_scale = np.where(r_scale <= 1e-9, 1e-6, r_scale)
    z = (resid - r_mean) / r_scale
    rz_flag = valid & (np.abs(z) > float(rz["z"]))
    detections["rolling_z"] = {
        "available": True,
        "flagged_points": int(rz_flag.sum()),
        "params": {"window": w, "z": rz["z"], "min_periods": mp, "applied_on": "seasonal_residual"},
    }
    flags_by_detector["rolling_z"] = rz_flag
    scores_by_detector["rolling_z"] = np.abs(z)

    mad_cfg = det_cfg["mad"]
    mw = int(mad_cfg.get("window", max(w, 288)))
    med, mad = _trailing_median_mad(resid, mw, int(mad_cfg["min_periods"]))
    mad_scale = np.where(np.isnan(mad), floor, np.maximum(np.where(np.isnan(mad), 0.0, mad), floor))
    mad_scale = np.where(mad_scale <= 1e-9, 1e-6, mad_scale)
    med = np.where(np.isnan(med), 0.0, med)
    mz = (resid - med) / mad_scale
    mad_flag = valid & (np.abs(mz) > float(mad_cfg["k"]))
    detections["mad"] = {
        "available": True,
        "flagged_points": int(mad_flag.sum()),
        "params": {"window": mw, "k": mad_cfg["k"], "min_periods": mad_cfg["min_periods"]},
    }
    flags_by_detector["mad"] = mad_flag
    scores_by_detector["mad"] = np.abs(mz)

    se = det_cfg["seasonal"]
    s_flag = valid & ((x > upper) | (x < lower))
    width = np.where(np.isnan(expected), np.nan, np.maximum((upper - lower) / (2.0 * float(se["band"])), 1e-9))
    s_score = np.abs(x - expected) / width
    detections["seasonal"] = {
        "available": bool(np.isfinite(expected).sum() >= max(10, n * 0.05)),
        "flagged_points": int(s_flag.sum()),
        "params": {"band": se["band"], "min_phase_history": se["min_phase_history"]},
        "coverage": int(np.isfinite(expected).sum()),
    }
    flags_by_detector["seasonal"] = s_flag
    scores_by_detector["seasonal"] = s_score

    z_res = _standardized_residual_array(resid, base_for_floor)
    ew = det_cfg["ewma"]
    lam = float(ew["lambda"])
    ewma_stat = pd.Series(z_res).ewm(alpha=lam, adjust=False).mean().to_numpy()
    limit = float(ew["L"]) * np.sqrt(lam / (2.0 - lam))
    ew_flag = valid & (ewma_stat > limit)
    detections["ewma"] = {
        "available": True,
        "flagged_points": int(ew_flag.sum()),
        "params": {"lambda": lam, "L": ew["L"], "limit": round(float(limit), 4)},
    }
    flags_by_detector["ewma"] = ew_flag
    scores_by_detector["ewma"] = ewma_stat / max(limit, 1e-9)

    cu = det_cfg["cusum"]
    k, h = float(cu["k"]), float(cu["h"])
    sh = np.zeros(n)
    sl = np.zeros(n)
    for t in range(n):
        zt = z_res[t]
        if np.isnan(zt):
            sh[t] = sh[t - 1] if t > 0 else 0.0
            sl[t] = sl[t - 1] if t > 0 else 0.0
            continue
        prev_h = sh[t - 1] if t > 0 else 0.0
        prev_l = sl[t - 1] if t > 0 else 0.0
        sh[t] = min(h * 2.0, max(0.0, prev_h + zt - k))
        sl[t] = min(h * 2.0, max(0.0, prev_l - zt - k))
    cu_flag = valid & ((sh > h) | (sl > h))
    detections["cusum"] = {
        "available": True,
        "flagged_points": int(cu_flag.sum()),
        "params": {"k": k, "h": h},
    }
    flags_by_detector["cusum"] = cu_flag
    scores_by_detector["cusum"] = np.maximum(sh, sl) / max(h, 1e-9)

    fx = det_cfg["fixed_threshold"]
    fx_upper = fx.get("upper")
    fx_lower = fx.get("lower")
    if isinstance(fx_upper, dict):
        fx_upper = fx_upper.get(metric)
    if isinstance(fx_lower, dict):
        fx_lower = fx_lower.get(metric)
    fx_ok = fx_upper is not None or fx_lower is not None
    fx_flag = np.zeros(n, dtype=bool)
    fx_score = np.zeros(n)
    if fx_ok:
        if fx_upper is not None:
            fx_flag |= valid & (x > float(fx_upper))
            fx_score = np.maximum(fx_score, x / max(float(fx_upper), 1e-9))
        if fx_lower is not None:
            fx_flag |= valid & (x < float(fx_lower))
            fx_score = np.maximum(fx_score, float(fx_lower) / np.maximum(x, 1e-9))
    detections["fixed_threshold"] = {
        "available": bool(fx_ok),
        "flagged_points": int(fx_flag.sum()),
        "params": {"upper": fx_upper, "lower": fx_lower},
    }
    flags_by_detector["fixed_threshold"] = fx_flag
    scores_by_detector["fixed_threshold"] = fx_score

    fi = det_cfg["iforest"]
    if causal:
        detections["iforest"] = {
            "available": False,
            "flagged_points": 0,
            "params": {**fi, "skipped_reason": "causal 模式跳过全局拟合的 Isolation Forest"},
        }
        flags_by_detector["iforest"] = np.zeros(n, dtype=bool)
        scores_by_detector["iforest"] = np.zeros(n)
    else:
        if_scores = iforest_scores(x, index, int(fi["n_trees"]), int(fi["sample_size"]), int(fi["seed"]))
        valid_scores = if_scores[~np.isnan(if_scores)]
        if len(valid_scores) >= 20:
            thr = float(np.quantile(valid_scores, 1.0 - float(fi["contamination"])))
            if_flag = (~np.isnan(if_scores)) & (if_scores > thr)
        else:
            thr = None
            if_flag = np.zeros(n, dtype=bool)
        detections["iforest"] = {
            "available": bool(thr is not None),
            "flagged_points": int(if_flag.sum()),
            "params": {**fi, "score_threshold": thr},
        }
        flags_by_detector["iforest"] = if_flag
        scores_by_detector["iforest"] = np.where(np.isnan(if_scores), 0.0, if_scores)

    if enabled_methods is not None:
        for _name in list(detections):
            if _name not in enabled_methods:
                detections[_name]["available"] = False
                detections[_name]["skipped_reason"] = "disabled by analysis_plan"
                detections[_name]["flagged_points"] = 0
                if _name in flags_by_detector: flags_by_detector[_name][:] = False
                if _name in scores_by_detector: scores_by_detector[_name][:] = 0.0

    warm = int(det_cfg.get("warmup_points", 12))
    # Never let a sparse first seasonal baseline point mask a large part of a short series.
    warm = min(warm, max(0, n // 5))
    finite_exp = np.where(np.isfinite(expected))[0]
    if len(finite_exp) > 0 and n >= 100:
        warm = max(warm, min(int(finite_exp[0]), n // 5))
    if warm > 0:
        for name, flag in flags_by_detector.items():
            flag[:warm] = False
            detections[name]["flagged_points"] = int(flag.sum())

    union = np.zeros(n, dtype=bool)
    for name, flag in flags_by_detector.items():
        if detections[name]["available"]:
            union |= flag
    return {"detectors": detections, "flags": flags_by_detector, "scores": scores_by_detector}, union, np.arange(n)


def build_events(
    metric: str,
    x: np.ndarray,
    index: pd.DatetimeIndex,
    expected: np.ndarray,
    detector_out: dict[str, Any],
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    """Convert detector flags into merged, typed anomaly events."""
    det_cfg = cfg["detection"]
    gap = int(det_cfg["merge_gap"])
    flags = detector_out["flags"]
    det_info = detector_out["detectors"]
    applicable = [k for k, v in det_info.items() if v["available"]]
    LEVEL_DETECTORS = {"rolling_z", "mad", "seasonal", "fixed_threshold"}
    union = np.zeros(len(x), dtype=bool)
    for k in applicable:
        if k in LEVEL_DETECTORS:
            union |= flags[k]
    intervals = _runs(union, gap=gap)
    if not intervals:
        return []
    core_flags = np.zeros(len(x), dtype=bool)
    for k in ("rolling_z", "mad", "seasonal", "ewma"):
        f = flags.get(k)
        if f is not None and det_info.get(k, {}).get("available"):
            core_flags |= f
    trimmed: list[tuple[int, int]] = []
    for a, b in intervals:
        while a < b and not core_flags[a] and flags.get("cusum") is not None and flags["cusum"][a]:
            a += 1
        while b > a and not core_flags[b] and flags.get("cusum") is not None and flags["cusum"][b]:
            b -= 1
        trimmed.append((a, b))
    min_rel = float(det_cfg.get("min_relative_deviation", 0.35))
    rel_series = np.abs(x - expected) / np.maximum(np.abs(expected), 1e-9)
    merged_iv: list[tuple[int, int]] = []
    for a, b in trimmed:
        if merged_iv:
            pa, pb = merged_iv[-1]
            gap_pts = a - pb - 1
            max_gap = max(gap * 4, int(round(0.1 * (pb - pa + 1))))
            if 0 <= gap_pts <= max_gap:
                gap_vals = rel_series[pb + 1 : a]
                gap_vals = gap_vals[np.isfinite(gap_vals)]
                if len(gap_vals) == 0 or float(np.median(gap_vals)) >= 0.5 * min_rel:
                    merged_iv[-1] = (pa, b)
                    continue
        merged_iv.append((a, b))
    intervals = merged_iv
    global_med = float(np.nanmedian(x)) if np.isfinite(x).any() else 0.0
    events: list[dict[str, Any]] = []
    idx = 0
    for i0, i1 in intervals:
        idx += 1
        seg = x[i0 : i1 + 1]
        valid_seg = seg[~np.isnan(seg)]
        if len(valid_seg) == 0:
            continue
        exp_seg = expected[i0 : i1 + 1]
        exp_valid = exp_seg[~np.isnan(exp_seg)]
        exp_mean = float(np.mean(exp_valid)) if len(exp_valid) else global_med
        obs_max = float(np.max(valid_seg))
        obs_min = float(np.min(valid_seg))
        obs_mean = float(np.mean(valid_seg))
        peak_offset = int(np.nanargmax(np.abs(seg - exp_mean))) if len(valid_seg) else 0
        peak_value = float(seg[peak_offset])
        direction = "high" if peak_value >= exp_mean else "low"
        duration = int(i1 - i0 + 1)
        rel_dev = abs(peak_value - exp_mean) / max(abs(exp_mean), 1e-9)
        if rel_dev < float(det_cfg.get("min_relative_deviation", 0.25)):
            continue
        eps = max(abs(exp_mean) * 0.01, 1e-9)
        if direction == "high":
            deviation_ratio = (obs_max) / max(abs(exp_mean), eps) if exp_mean > 0 else (obs_max - exp_mean) / eps
            mean_baseline_ratio = (obs_mean / max(abs(exp_mean), eps)) if exp_mean > 0 else (obs_mean - exp_mean) / eps
        else:
            deviation_ratio = abs(exp_mean) / max(abs(obs_min), eps) if exp_mean > 0 else (exp_mean - obs_min) / eps
            mean_baseline_ratio = (abs(exp_mean) / max(abs(obs_mean), eps)) if exp_mean > 0 else (exp_mean - obs_mean) / eps
        pair_mask = np.isfinite(seg) & np.isfinite(exp_seg)
        cumulative_delta = float(np.sum(seg[pair_mask] - exp_seg[pair_mask])) if pair_mask.any() else None
        flagged_by = [k for k in applicable if flags[k][i0 : i1 + 1].any()]
        spike_max = int(det_cfg["spike_max_run"])
        sustained_min = int(det_cfg["sustained_min_run"])
        level_min = int(det_cfg["level_shift_min_run"])
        if direction == "low":
            atype = "drop"
        elif duration <= spike_max:
            atype = "periodic_anomaly" if flagged_by == ["seasonal"] else "spike"
        elif duration >= level_min and deviation_ratio < 2.5:
            atype = "level_shift"
        elif duration >= sustained_min:
            atype = "sustained_high"
        else:
            atype = "periodic_anomaly" if "seasonal" in flagged_by else "spike"
        secondary: list[str] = []
        if "ewma" in flagged_by or "cusum" in flagged_by:
            secondary.append("sustained_high")
        if "seasonal" in flagged_by:
            secondary.append("periodic_anomaly")
        if "iforest" in flagged_by and atype not in {"spike", "drop"}:
            secondary.append("point_outlier")
        secondary = sorted(set(s for s in secondary if s != atype))
        if deviation_ratio >= 3.0 or duration >= level_min:
            severity = "high"
        elif deviation_ratio >= 2.0 or duration >= sustained_min:
            severity = "medium"
        else:
            severity = "low"
        total_applicable = len(applicable)
        votes = {"detected_by": len(flagged_by), "total": total_applicable}
        cumulative_display = f"{cumulative_delta:.4g}" if cumulative_delta is not None else "NA"
        evidence = (
            f"在 {index[i0].isoformat()} 至 {index[i1].isoformat()} 共 {duration} 个采样点出现{direction}偏离："
            f"观测峰值（下降为谷值） {peak_value:.4g}，基线均值 {exp_mean:.4g}，峰值/基线均值倍数 {deviation_ratio:.2f}；"
            f"事件均值/基线均值倍数 {mean_baseline_ratio:.2f}；累计增量（事件窗观测总量-基线期望总量） {cumulative_display}；"
            f"命中检测器：{', '.join(flagged_by)}。"
        )
        events.append(
            {
                "event_id": f"E{idx:03d}",
                "metric": metric,
                "anomaly_type": atype,
                "secondary_types": secondary,
                "start_index": int(i0),
                "end_index": int(i1),
                "start_time": index[i0].isoformat(),
                "end_time": index[i1].isoformat(),
                "duration_points": duration,
                "observed_peak": peak_value,
                "observed_max": obs_max,
                "observed_min": obs_min,
                "observed_mean": obs_mean,
                "baseline_value": exp_mean,
                "deviation_ratio": round(float(deviation_ratio), 4),
                "peak_baseline_ratio": round(float(deviation_ratio), 4),
                "mean_baseline_ratio": round(float(mean_baseline_ratio), 4),
                "cumulative_delta": round(float(cumulative_delta), 4) if cumulative_delta is not None else None,
                "ratio_definitions": {
                    "peak_baseline_ratio": "观测峰值/基线均值（下降事件为基线均值/观测谷值），旧字段 deviation_ratio 同义",
                    "mean_baseline_ratio": "事件窗观测均值/基线均值（下降事件为基线均值/观测均值）",
                    "cumulative_delta": "事件窗观测总量 - 基线期望总量（求和口径）",
                },
                "severity": severity,
                "detectors": flagged_by,
                "votes": votes,
                "is_business_peak": False,
                "data_quality_related": False,
                "evidence": evidence,
            }
        )
    return events


def run_detection(
    input_dir: str | Path,
    out_dir: str | Path,
    config: dict[str, Any],
    causal: bool = False,
    metrics_filter: list[str] | None = None,
    enabled_methods: list[str] | None = None,
) -> dict[str, Any]:
    """Run all detectors on all metrics, build events, write ``detections.json``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    metrics_doc = read_json(Path(input_dir) / "metrics.json")
    profile = read_json(Path(input_dir) / "profile.json")
    ts_index = pd.DatetimeIndex(pd.to_datetime(metrics_doc["timestamps"]))
    all_events: list[dict[str, Any]] = []
    out_metrics: dict[str, Any] = {}
    enabled_set = set(enabled_methods) if enabled_methods is not None else None
    TRAFFIC_TYPES = {
        "interval_volume", "rate", "packet_rate", "packet_count", "connection_count",
        "cumulative_counter", "ratio", "unknown_numeric",
    }
    DEFAULT_TYPES = TRAFFIC_TYPES - {"unknown_numeric"}
    for metric in profile.get("metric_columns", []):
        if metric not in metrics_doc.get("series", {}):
            continue
        sem_type = profile.get("metric_semantics", {}).get(metric, {}).get("type", "unknown_numeric")
        if metrics_filter:
            if metric not in metrics_filter:
                out_metrics[metric] = {"skipped": True, "reason": "not selected by metrics_filter"}
                continue
        elif sem_type not in DEFAULT_TYPES:
            out_metrics[metric] = {
                "skipped": True,
                "reason": f"语义类型 {sem_type} 不属于默认流量指标范围；如确需检测请通过 --metrics 显式指定",
            }
            continue
        x = np.asarray([np.nan if v is None else float(v) for v in metrics_doc["series"][metric]], dtype=float)
        baseline = metrics_doc.get("baseline", {}).get(metric, {})
        expected = np.asarray(
            [np.nan if v is None else float(v) for v in baseline.get("expected", [np.nan] * len(x))], dtype=float
        )
        detector_out, _union, _ = detect_metric(metric, x, ts_index, baseline, config, causal=causal, enabled_methods=enabled_set)
        events = build_events(metric, x, ts_index, expected, detector_out, config)
        out_metrics[metric] = {
            "detectors": detector_out["detectors"],
            "events": events,
        }
        all_events.extend(events)

    # Assign globally unique, deterministic event IDs across all metrics and
    # metrics_filter orders.  ``out_metrics[metric]["events"]`` holds the same
    # dict objects as ``all_events``, so per-metric views stay consistent.
    for idx, ev in enumerate(all_events, start=1):
        ev["event_id"] = f"E{idx:03d}"

    gaps = profile.get("quality", {}).get("gaps", [])
    for gi, g in enumerate(gaps, start=1):
        if g.get("start") and g.get("end"):
            ev = {
                "event_id": f"G{gi:03d}",
                "metric": "*",
                "anomaly_type": "data_gap",
                "secondary_types": [],
                "start_index": None,
                "end_index": None,
                "start_time": g["start"],
                "end_time": g["end"],
                "duration_points": g.get("missing_points", 0),
                "observed_peak": None,
                "observed_max": None,
                "observed_min": None,
                "observed_mean": None,
                "baseline_value": None,
                "deviation_ratio": None,
                "severity": "low",
                "detectors": [],
                "votes": {"detected_by": 0, "total": 0},
                "is_business_peak": False,
                "data_quality_related": True,
                "evidence": f"时间戳断档：{g['start']} 至 {g['end']}，缺失约 {g.get('missing_points', 0)} 个采样点。",
            }
            all_events.append(ev)

    result = {
        "dataset_id": profile.get("dataset_id"),
        "generated_at": now_iso(),
        "causal": causal,
        "enabled_methods": sorted(enabled_set) if enabled_set is not None else None,
        "method_selection_mode": "selected" if enabled_set is not None else "full_all_available",
        "config_used": config["detection"],
        "metrics": out_metrics,
        "events": all_events,
    }
    atomic_write_json(out / "detections.json", result)
    return result
