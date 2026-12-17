"""Stage 4: cross-validation, consensus scoring and event filtering."""

from __future__ import annotations

import csv
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .analysis import phase_keys
from .aggregate import aggregate_events
from .common import atomic_write_json, now_iso, read_json
from .detect import detect_metric


def _perturb(cfg: dict[str, Any], factor: float) -> dict[str, Any]:
    """Scale detection thresholds by ``factor`` (<1 stricter, >1 looser)."""
    c = deepcopy(cfg)
    det = c["detection"]
    det["rolling_z"]["z"] = float(det["rolling_z"]["z"]) * factor
    det["mad"]["k"] = float(det["mad"]["k"]) * factor
    det["seasonal"]["band"] = float(det["seasonal"]["band"]) * factor
    det["ewma"]["L"] = float(det["ewma"]["L"]) * factor
    det["cusum"]["h"] = float(det["cusum"]["h"]) * factor
    return c


def _phase_of(ts: str, sub_hourly: bool) -> str:
    t = pd.Timestamp(ts)
    prefix = "W" if t.weekday() < 5 else "E"
    return prefix + " " + (f"{t.hour:02d}:{t.minute:02d}" if sub_hourly else str(t.hour))


def _interval_hit(flags: np.ndarray, i0: int, i1: int) -> bool:
    return bool(flags[max(0, i0) : i1 + 1].any())


def run_validation(
    input_dir: str | Path,
    out_dir: str | Path,
    config: dict[str, Any],
) -> dict[str, Any]:
    """Compute evidence support scores and write ``validation.json`` / ``events_final.json``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    metrics_doc = read_json(Path(input_dir) / "metrics.json")
    detections = read_json(Path(input_dir) / "detections.json")
    profile = read_json(Path(input_dir) / "profile.json")
    ts_index = pd.DatetimeIndex(pd.to_datetime(metrics_doc["timestamps"]))
    weights = config["weights"]
    val_cfg = config["validation"]
    factors = [float(f) for f in val_cfg.get("sensitivity_factors", [0.8, 1.2])]
    min_score = float(val_cfg["min_score"])
    high_score = float(val_cfg["high_score"])
    short_max_points = int(val_cfg.get("short_event_max_points", 6))
    short_min_ratio = float(val_cfg.get("short_event_min_ratio", 1.6))
    business_peak_max_ratio = float(val_cfg.get("business_peak_max_ratio", 2.0))
    business_peak_max_points = int(val_cfg.get("business_peak_max_points", 2))
    business_peak_types = set(val_cfg.get("business_peak_types", ["spike", "sustained_high", "point_outlier", "periodic_anomaly"]))
    weak_single_point_max_score = float(val_cfg.get("weak_single_point_max_score", 0.75))
    drop_min_ratio = float(val_cfg.get("drop_min_ratio", 1.7))
    long_span = 0 < float(metrics_doc.get("interval_seconds", 3600)) <= 1800

    sensitivity_masks: dict[tuple[str, float], dict[str, np.ndarray]] = {}
    for metric, mdoc in detections.get("metrics", {}).items():
        if mdoc.get("skipped"):
            continue
        x = np.asarray([np.nan if v is None else float(v) for v in metrics_doc["series"][metric]], dtype=float)
        baseline = metrics_doc.get("baseline", {}).get(metric, {})
        enabled_methods = detections.get("enabled_methods")
        enabled_set = set(enabled_methods) if enabled_methods else None
        for factor in factors:
            cfg_p = _perturb(config, factor)
            dout, _u, _ = detect_metric(metric, x, ts_index, baseline, cfg_p, causal=bool(detections.get("causal")), enabled_methods=enabled_set)
            sensitivity_masks[(metric, factor)] = dout["flags"]

    peak_sets = {
        m: {p["phase"] for p in plist} for m, plist in metrics_doc.get("peak_phases", {}).items()
    }

    kept: list[dict[str, Any]] = []
    filtered: list[dict[str, Any]] = []
    business_peaks: list[dict[str, Any]] = []
    data_gaps: list[dict[str, Any]] = []
    validation_items: list[dict[str, Any]] = []

    for ev in detections.get("events", []):
        if ev.get("anomaly_type") == "data_gap":
            data_gaps.append(ev)
            continue
        metric = ev["metric"]
        mdoc = detections["metrics"].get(metric, {})
        detectors_info = mdoc.get("detectors", {})
        applicable = [k for k, v in detectors_info.items() if v.get("available")]
        num = den = 0.0
        for d in applicable:
            w = float(weights.get(d, 1.0))
            den += w
            if d in ev.get("detectors", []):
                num += w
        score = round(num / den, 4) if den > 0 else 0.0

        stab_hits = 0
        stab_total = 0
        i0, i1 = ev.get("start_index"), ev.get("end_index")
        if i0 is not None and i1 is not None:
            for factor in factors:
                fset = sensitivity_masks.get((metric, factor), {})
                for d in applicable:
                    if d in fset:
                        stab_total += 1
                        if _interval_hit(fset[d], int(i0), int(i1)):
                            stab_hits += 1
        stability = round(stab_hits / stab_total, 4) if stab_total else None

        peak_phase = peak_sets.get(metric, set())
        phase_hit = (_phase_of(ev["start_time"], long_span) in peak_phase
                     or _phase_of(ev.get("end_time") or ev["start_time"], long_span) in peak_phase)
        ratio = float(ev.get("deviation_ratio") or 1.0)
        duration_points = int(ev.get("duration_points") or 0)
        is_peak = bool(
            phase_hit
            and ratio < business_peak_max_ratio
            and duration_points <= business_peak_max_points
            and str(ev.get("anomaly_type")) in business_peak_types
        )
        ev["evidence_support_score"] = score
        ev["score_level"] = "high" if score >= high_score else ("medium" if score >= min_score else "low")
        ev["threshold_stability"] = stability
        ev["is_business_peak"] = is_peak

        updated = {
            "event_id": ev["event_id"],
            "metric": metric,
            "anomaly_type": ev["anomaly_type"],
            "start_time": ev["start_time"],
            "end_time": ev["end_time"],
            "evidence_support_score": score,
            "threshold_stability": stability,
            "detected_by": ev.get("votes", {}).get("detected_by"),
            "total_detectors": ev.get("votes", {}).get("total"),
            "is_business_peak": is_peak,
        }
        validation_items.append(updated)

        dev_ratio = float(ev.get("deviation_ratio") or 0.0)
        weak_short_event = bool(duration_points <= short_max_points and dev_ratio < short_min_ratio)
        weak_single_point = bool(duration_points <= 1 and score < weak_single_point_max_score)
        weak_drop = bool(str(ev.get("anomaly_type")) == "drop" and dev_ratio < drop_min_ratio)
        if is_peak:
            ev["filter_reason"] = "business_peak"
            business_peaks.append(ev)
        elif score < min_score:
            ev["filter_reason"] = "low_support_score"
            filtered.append(ev)
        elif weak_short_event:
            ev["filter_reason"] = "weak_short_event"
            filtered.append(ev)
        elif weak_drop:
            ev["filter_reason"] = "weak_drop"
            filtered.append(ev)
        elif weak_single_point:
            ev["filter_reason"] = "weak_single_point"
            filtered.append(ev)
        else:
            kept.append(ev)

    agg_doc = aggregate_events(kept, metrics_doc, config)
    for ev in kept:
        ev["incident_id"] = agg_doc.get("event_incident_map", {}).get(ev.get("event_id"))
    validation = {
        "dataset_id": profile.get("dataset_id"),
        "generated_at": now_iso(),
        "weights": weights,
        "min_score": min_score,
        "high_score": high_score,
        "sensitivity_factors": factors,
        "note": "evidence_support_score 为算法一致性评分（加权支持度），不是概率置信度",
        "items": validation_items,
        "counts": {
            "candidates": len(validation_items),
            "kept": len(kept),
            "filtered_low_score": len(filtered),
            "business_peaks": len(business_peaks),
            "data_gaps": len(data_gaps),
        },
        "incident_summary": agg_doc.get("counts", {}),
    }
    atomic_write_json(out / "validation.json", validation)
    final = {
        "dataset_id": profile.get("dataset_id"),
        "generated_at": now_iso(),
        "events": kept,
        "filtered_out": filtered,
        "business_peaks": business_peaks,
        "data_gaps": data_gaps,
        "incidents": agg_doc.get("incidents", []),
        "incident_counts": agg_doc.get("counts", {}),
        "incident_method": agg_doc.get("method", {}),
    }
    atomic_write_json(out / "events_final.json", final)
    atomic_write_json(out / "events_incidents.json", agg_doc)

    csv_path = out / "events_final.csv"
    fields = [
        "event_id", "metric", "anomaly_type", "secondary_types", "start_time", "end_time",
        "duration_points", "observed_peak", "baseline_value", "deviation_ratio", "severity",
        "evidence_support_score", "threshold_stability", "is_business_peak", "detectors", "evidence",
    ]

    def _csv_row(ev: dict[str, Any], status: str, reason: str) -> dict[str, Any]:
        row = dict(ev)
        row["secondary_types"] = "|".join(ev.get("secondary_types", []) or [])
        row["detectors"] = "|".join(ev.get("detectors", []) or [])
        row["is_business_peak"] = str(bool(ev.get("is_business_peak"))).lower()
        row["filter_status"] = status
        row["filter_reason"] = reason
        return row

    # events_final.csv: only the kept events, row-for-row identical to
    # events_final.json -> events.
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for ev in kept:
            writer.writerow(_csv_row(ev, "kept", ""))

    # events_candidates.csv: all candidates with filter status and reason.
    candidates_path = out / "events_candidates.csv"
    candidate_fields = fields + ["filter_status", "filter_reason"]
    with open(candidates_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=candidate_fields, extrasaction="ignore")
        writer.writeheader()
        for ev in kept:
            writer.writerow(_csv_row(ev, "kept", ""))
        for ev in filtered:
            writer.writerow(_csv_row(ev, "filtered", str(ev.get("filter_reason") or "filtered")))
        for ev in business_peaks:
            writer.writerow(_csv_row(ev, "business_peak", str(ev.get("filter_reason") or "business_peak")))
        for ev in data_gaps:
            writer.writerow(_csv_row(ev, "data_gap", "data_gap"))
    incidents = agg_doc.get("incidents", [])
    incident_fields = ["incident_id", "event_ids", "metrics", "start_time", "end_time", "primary_anomaly_type", "secondary_types", "severity", "direction", "event_count", "evidence_support_score", "evidence_support_score_mean", "threshold_stability_mean", "detectors", "relation_reason"]
    with open(out / "events_incidents.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=incident_fields, extrasaction="ignore")
        writer.writeheader()
        for inc in incidents:
            row = dict(inc)
            row["event_ids"] = "|".join(str(x) for x in inc.get("event_ids", []))
            row["metrics"] = "|".join(str(x) for x in inc.get("metrics", []))
            row["secondary_types"] = "|".join(str(x) for x in inc.get("secondary_types", []))
            row["detectors"] = "|".join(str(x) for x in inc.get("detectors", []))
            row["relation_reason"] = "|".join(str(x) for x in inc.get("relation_reason", []))
            writer.writerow(row)
    with open(out / "events_incident_map.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["event_id", "incident_id", "metric", "anomaly_type", "start_time", "end_time"])
        writer.writeheader()
        for inc in incidents:
            for ev in inc.get("events", []):
                writer.writerow({"event_id": ev.get("event_id"), "incident_id": inc.get("incident_id"), "metric": ev.get("metric"), "anomaly_type": ev.get("anomaly_type"), "start_time": ev.get("start_time"), "end_time": ev.get("end_time")})
    return final
