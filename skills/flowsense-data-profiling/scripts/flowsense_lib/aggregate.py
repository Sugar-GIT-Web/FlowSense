"""Cross-metric anomaly event aggregation into network incidents."""
from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

from .common import now_iso

_COMPAT = {
    "spike": {"spike", "sustained_high", "periodic_anomaly", "point_outlier", "level_shift"},
    "sustained_high": {"spike", "sustained_high", "level_shift", "periodic_anomaly"},
    "level_shift": {"level_shift", "sustained_high", "spike"},
    "periodic_anomaly": {"periodic_anomaly", "spike"},
    "point_outlier": {"point_outlier", "spike"},
    "drop": {"drop", "level_shift"},
}


def _direction(ev):
    peak, base = ev.get("observed_peak"), ev.get("baseline_value")
    try:
        if peak is not None and base is not None:
            return "low" if float(peak) < float(base) else "high"
    except (TypeError, ValueError):
        pass
    return "low" if ev.get("anomaly_type") == "drop" else "high"


def _type_compatible(a, b):
    return a == b or (b in _COMPAT.get(a, set()) and a in _COMPAT.get(b, set()))


def _interval(ev):
    return pd.Timestamp(ev["start_time"]), pd.Timestamp(ev["end_time"])


def _overlaps(a, b):
    try:
        s1, e1 = _interval(a); s2, e2 = _interval(b)
        return max(s1, s2) <= min(e1, e2)
    except Exception:
        return False


def _correlations(metrics_doc):
    smap = metrics_doc.get("series", {}) or {}
    names = sorted(smap.keys())
    arr = {}
    for m in names:
        a = pd.to_numeric(pd.Series(smap[m]), errors="coerce").to_numpy(dtype=float)
        if len(a): arr[m] = a
    out = {m: {} for m in names}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            xa, xb = arr.get(a), arr.get(b)
            if xa is None or xb is None: continue
            n = min(len(xa), len(xb))
            mask = np.isfinite(xa[:n]) & np.isfinite(xb[:n])
            if int(mask.sum()) < 10: continue
            va, vb = xa[:n][mask], xb[:n][mask]
            if float(np.std(va)) <= 1e-12 or float(np.std(vb)) <= 1e-12: continue
            c = float(np.corrcoef(va, vb)[0, 1])
            if np.isfinite(c):
                out[a][b] = round(c, 4); out[b][a] = round(c, 4)
    return out


def _associated(ma, mb, corr, threshold):
    if ma == mb: return True, 1.0
    c = corr.get(ma, {}).get(mb)
    if c is None: return False, None
    return abs(c) >= threshold, c


def aggregate_events(events, metrics_doc, config):
    """Aggregate metric-level events into INC incidents while preserving original IDs."""
    cfg = config.get("aggregation", {}) if isinstance(config.get("aggregation"), dict) else {}
    enabled = bool(cfg.get("enabled", True))
    threshold = float(cfg.get("correlation_threshold", 0.3))
    same_dir = bool(cfg.get("require_same_direction", True))
    need_overlap = bool(cfg.get("require_temporal_overlap", True))
    sev_rank = cfg.get("severity_rank", {"high": 3, "medium": 2, "low": 1})
    corr = _correlations(metrics_doc)
    ordered = sorted(events, key=lambda e: (str(e.get("start_time") or ""), str(e.get("event_id") or "")))
    clusters = []
    if enabled:
        for ev in ordered:
            ev_dir = _direction(ev); target = None
            for inc in clusters:
                if same_dir and inc["direction"] != ev_dir: continue
                if not _type_compatible(str(ev.get("anomaly_type")), inc["primary_type"]): continue
                overlaps = [m for m in inc["members"] if _overlaps(m, ev)]
                if need_overlap and not overlaps: continue
                for m in overlaps:
                    ok, _c = _associated(str(ev.get("metric")), str(m.get("metric")), corr, threshold)
                    if ok:
                        target = inc; break
                if target: break
            if target is None:
                clusters.append({"direction": ev_dir, "primary_type": str(ev.get("anomaly_type")), "members": [ev]})
            else:
                target["members"].append(ev)
    else:
        clusters = [{"direction": _direction(e), "primary_type": str(e.get("anomaly_type")), "members": [e]} for e in ordered]

    incidents, mapping = [], {}
    for idx, cl in enumerate(clusters, 1):
        inc_id = f"INC{idx:03d}"
        members = sorted(cl["members"], key=lambda e: (str(e.get("start_time") or ""), str(e.get("event_id") or "")))
        for m in members: mapping[str(m.get("event_id"))] = inc_id
        starts = [str(m["start_time"]) for m in members if m.get("start_time")]
        ends = [str(m["end_time"]) for m in members if m.get("end_time")]
        counts = Counter(str(m.get("anomaly_type")) for m in members)
        primary = max(counts.items(), key=lambda kv: (kv[1], kv[0] == cl["primary_type"]))[0]
        secondary = sorted(set(counts) - {primary})
        metrics = []
        for m in members:
            if m.get("metric") not in metrics: metrics.append(m.get("metric"))
        severity = max((str(m.get("severity") or "low") for m in members), key=lambda x: int(sev_rank.get(x, 0)))
        scores = [float(m["evidence_support_score"]) for m in members if m.get("evidence_support_score") is not None]
        stabs = [float(m["threshold_stability"]) for m in members if m.get("threshold_stability") is not None]
        detectors = sorted({d for m in members for d in (m.get("detectors") or [])})
        details = []
        for m in members:
            details.append({k: m.get(k) for k in ("event_id", "metric", "anomaly_type", "start_time", "end_time", "severity",
                                                  "observed_peak", "baseline_value", "deviation_ratio", "duration_points",
                                                  "evidence_support_score", "threshold_stability", "detectors", "evidence")})
            details[-1]["secondary_types"] = m.get("secondary_types", [])
            details[-1]["detectors"] = m.get("detectors", [])
            details[-1]["evidence"] = m.get("evidence", "")
        pair_corrs = []
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                ok, c = _associated(str(members[i].get("metric")), str(members[j].get("metric")), corr, threshold)
                if c is not None:
                    pair_corrs.append({"metric_a": members[i].get("metric"), "metric_b": members[j].get("metric"), "pearson_r": c, "associated": ok})
        reason = ["single_metric_event"] if len(members) == 1 else ["temporal_overlap", "same_change_direction", f"metric_abs_correlation>={threshold}"]
        incidents.append({
            "incident_id": inc_id, "event_ids": [m.get("event_id") for m in members], "metrics": metrics,
            "start_time": min(starts) if starts else None, "end_time": max(ends) if ends else None,
            "primary_anomaly_type": primary, "secondary_types": secondary, "severity": severity, "direction": cl["direction"],
            "event_count": len(members), "evidence_support_score": round(max(scores), 4) if scores else None,
            "evidence_support_score_mean": round(sum(scores) / len(scores), 4) if scores else None,
            "evidence_support_score_range": [round(min(scores), 4), round(max(scores), 4)] if scores else None,
            "threshold_stability_mean": round(sum(stabs) / len(stabs), 4) if stabs else None,
            "detectors": detectors, "relation_reason": reason, "metric_correlations": pair_corrs,
            "supporting_evidence": [{"event_id": m.get("event_id"), "metric": m.get("metric"),
                                     "evidence_support_score": m.get("evidence_support_score"),
                                     "detectors": m.get("detectors", []), "evidence": m.get("evidence", "")} for m in members],
            "events": details,
        })
    counts = {"events_before": len(events), "incidents_after": len(incidents),
              "reduction": len(events) - len(incidents),
              "reduction_ratio": round((len(events) - len(incidents)) / len(events), 4) if events else 0.0}
    return {
        "generated_at": now_iso(),
        "method": {"enabled": enabled, "criteria": ["时间重叠（闭区间）", "变化方向一致", "异常类型兼容", "指标相关性绝对值达到阈值"],
                   "correlation_threshold": threshold, "require_same_direction": same_dir, "require_temporal_overlap": need_overlap},
        "counts": counts, "metric_correlations": corr, "incidents": incidents, "event_incident_map": mapping,
    }
