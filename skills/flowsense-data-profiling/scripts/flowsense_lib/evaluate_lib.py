"""Evaluation metrics: event matching protocol, point-level and false alarm metrics."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .common import local_tz, safe_float


def _ms(t: str) -> float:
    ts = pd.Timestamp(t)
    if ts.tzinfo is None:
        ts = ts.tz_localize(local_tz())
    return float(ts.timestamp() * 1000.0)


def _type_compatible(truth_type: str, pred_type: str) -> bool:
    if truth_type == pred_type:
        return True
    compat = {
        "level_shift": {"sustained_high", "level_shift"},
        "sustained_high": {"sustained_high", "level_shift"},
        "periodic_anomaly": {"periodic_anomaly", "spike", "sustained_high"},
        "spike": {"spike", "sustained_high", "periodic_anomaly"},
        "drop": {"drop"},
    }
    return pred_type in compat.get(truth_type, set())


def event_metrics(
    truth_doc: dict[str, Any],
    predicted: list[dict[str, Any]],
    interval_seconds: float,
) -> dict[str, Any]:
    """Compute event-level and point-level metrics using the defined protocol.

    Matching protocol:
    - candidate pairs: temporal overlap > 0 or boundary gap <= tolerance
    - tolerance = max(2 sampling intervals, 10% of truth duration)
    - one-to-one greedy matching sorted by IoU (overlap / union) descending
    - point-level metrics over a regular grid derived from truth meta
    - duplicate predicted events with same type and gap <= 1 interval merged
    """
    n = int(truth_doc["total_points"])
    interval_ms = interval_seconds * 1000.0
    truth = [dict(t) for t in truth_doc.get("events", [])]
    truth_metrics = {t.get("metric") for t in truth if t.get("metric")}

    preds: list[dict[str, Any]] = []
    for p in predicted:
        if p.get("anomaly_type") == "data_gap":
            continue
        if not p.get("start_time") or not p.get("end_time"):
            continue
        if truth_metrics and p.get("metric") and p["metric"] not in truth_metrics:
            continue
        preds.append({
            "event_id": p.get("event_id"),
            "start_ms": _ms(p["start_time"]),
            "end_ms": _ms(p["end_time"]),
            "anomaly_type": p.get("anomaly_type"),
            "score": p.get("evidence_support_score"),
            "detectors": p.get("detectors", []),
        })
    preds.sort(key=lambda x: x["start_ms"])
    merged: list[dict[str, Any]] = []
    for p in preds:
        if merged and merged[-1]["anomaly_type"] == p["anomaly_type"] and p["start_ms"] - merged[-1]["end_ms"] <= interval_ms:
            merged[-1]["end_ms"] = max(merged[-1]["end_ms"], p["end_ms"])
            merged[-1]["event_id"] = f"{merged[-1]['event_id']}+{p['event_id']}"
        else:
            merged.append(p)
    preds = merged

    t_items = []
    for t in truth:
        ts_ms, te_ms = _ms(t["start_time"]), _ms(t["end_time"])
        tol = max(2 * interval_ms, 0.1 * (te_ms - ts_ms))
        t_items.append({"t": t, "s": ts_ms, "e": te_ms, "tol": tol})
    pairs = []
    for ti, titem in enumerate(t_items):
        for pi, p in enumerate(preds):
            overlap = max(0.0, min(titem["e"], p["end_ms"]) - max(titem["s"], p["start_ms"]))
            union = max(titem["e"], p["end_ms"]) - min(titem["s"], p["start_ms"])
            gap = 0.0
            if overlap == 0.0:
                gap = max(p["start_ms"] - titem["e"], titem["s"] - p["end_ms"])
            if not (overlap > 0 or gap <= titem["tol"]):
                continue
            iou = overlap / union if union > 0 else 0.0
            pairs.append((iou, overlap, ti, pi))
    pairs.sort(key=lambda x: (x[0], x[1]), reverse=True)
    used_t: set[int] = set()
    used_p: set[int] = set()
    matches: list[tuple[int, int]] = []
    for _iou, _ov, ti, pi in pairs:
        if ti in used_t or pi in used_p:
            continue
        used_t.add(ti)
        used_p.add(pi)
        matches.append((ti, pi))
    tp = len(matches)
    fn = len(t_items) - tp
    fp = len(preds) - tp
    if not t_items:
        precision = None; recall = None; f1 = None
    else:
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    type_ok = sum(1 for ti, pi in matches if _type_compatible(t_items[ti]["t"]["anomaly_type"], preds[pi]["anomaly_type"]))
    type_acc = type_ok / tp if tp else None
    exact_ok = sum(1 for ti, pi in matches if t_items[ti]["t"]["anomaly_type"] == preds[pi]["anomaly_type"])
    exact_acc = exact_ok / tp if tp else None

    start0 = pd.Timestamp(truth_doc["events"][0]["start_time"]).normalize() if truth_doc.get("events") else pd.Timestamp("2026-03-01")
    if start0.tzinfo is None:
        start0 = start0.tz_localize(local_tz())
    grid = pd.date_range(start0, periods=n, freq=pd.Timedelta(seconds=interval_seconds))
    g_ms = np.array([t.timestamp() * 1000.0 for t in grid])
    truth_mask = np.zeros(n, dtype=bool)
    for ti in t_items:
        truth_mask |= (g_ms >= ti["s"]) & (g_ms <= ti["e"])
    pred_mask = np.zeros(n, dtype=bool)
    for p in preds:
        pred_mask |= (g_ms >= p["start_ms"]) & (g_ms <= p["end_ms"])
    tp_pts = int((truth_mask & pred_mask).sum())
    fp_pts = int((~truth_mask & pred_mask).sum())
    fn_pts = int((truth_mask & ~pred_mask).sum())
    tn_pts = int((~truth_mask & ~pred_mask).sum())
    if not truth_mask.any():
        point_precision = None; point_recall = None; point_f1 = None
    else:
        point_precision = tp_pts / (tp_pts + fp_pts) if tp_pts + fp_pts else 0.0
        point_recall = tp_pts / (tp_pts + fn_pts) if tp_pts + fn_pts else 0.0
        point_f1 = 2 * point_precision * point_recall / (point_precision + point_recall) if point_precision + point_recall else 0.0
    fpr = fp_pts / max(fp_pts + tn_pts, 1)
    days = max(float(n) * interval_seconds / 86400.0, 1e-9)
    false_alarms_per_day = round(fp / days, 4) if not truth_mask.any() else None

    def _r(v, nd):
        return None if v is None else round(v, nd)

    return {
        "scene": truth_doc.get("scenario"),
        "seed": truth_doc.get("seed"),
        "n_truth": len(t_items),
        "n_pred": len(preds),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "event_precision": _r(precision, 4),
        "event_recall": _r(recall, 4),
        "event_f1": _r(f1, 4),
        "type_accuracy": _r(type_acc, 4),
        "type_exact_accuracy": _r(exact_acc, 4),
        "point_precision": _r(point_precision, 4),
        "point_recall": _r(point_recall, 4),
        "point_f1": _r(point_f1, 4),
        "point_fpr": round(fpr, 6),
        "false_alarm_events": fp,
        "false_alarms_per_day": false_alarms_per_day,
        "no_anomaly_scenario": bool(not t_items),
        "missed_events": fn,
        "matches": [
            {
                "truth_type": t_items[ti]["t"]["anomaly_type"],
                "pred_type": preds[pi]["anomaly_type"],
                "truth_start": t_items[ti]["t"]["start_time"],
                "pred_start": pd.Timestamp(preds[pi]["start_ms"], unit="ms").isoformat(),
                "score": safe_float(preds[pi].get("score")),
            }
            for ti, pi in matches
        ],
        "unmatched_truth": [t_items[ti]["t"]["start_time"] for ti in range(len(t_items)) if ti not in used_t],
        "unmatched_pred": [preds[pi]["event_id"] for pi in range(len(preds)) if pi not in used_p],
    }

def attribution_metrics(truth_doc: dict[str, Any], root_cause_doc: dict[str, Any]) -> dict[str, Any]:
    """Evaluate source attribution against truth using root_cause dimension contributions."""
    rc_events = root_cause_doc.get("events", {}) or {}
    truth_events = [t for t in truth_doc.get("events", []) if t.get("true_contributions")]
    out: dict[str, Any] = {"n_truth_attribution_events": len(truth_events), "matched_events": 0, "unmatched_truth": [],
                           "top1_total": 0, "top1_hits": 0, "top3_primary_hits": 0, "top3_full_hits": 0,
                           "top3_recall_sum": 0.0, "contribution_abs_errors": [], "details": []}
    for t in truth_events:
        metric = t.get("metric")
        t_s, t_e = _ms(t["start_time"]), _ms(t["end_time"])
        best, best_iou = None, -1.0
        for eid, rc in rc_events.items():
            if metric and rc.get("metric") and rc.get("metric") != metric:
                continue
            try:
                s, e = _ms(rc["start_time"]), _ms(rc["end_time"])
            except Exception:
                continue
            overlap = max(0.0, min(t_e, e) - max(t_s, s))
            if overlap <= 0:
                continue
            union = max(t_e, e) - min(t_s, s)
            iou = overlap / union if union > 0 else 0.0
            if iou > best_iou:
                best_iou, best = iou, (eid, rc)
        if best is None:
            out["unmatched_truth"].append({"start_time": t.get("start_time"), "metric": metric, "anomaly_type": t.get("anomaly_type")})
            continue
        eid, rc = best
        out["matched_events"] += 1
        detail = {"truth_start": t.get("start_time"), "truth_type": t.get("anomaly_type"), "matched_event_id": eid, "matched_metric": rc.get("metric"), "dimensions": {}}
        for dim, tmap in (t.get("true_contributions") or {}).items():
            tdims = (rc.get("dimensions", {}) or {}).get(dim, {}) or {}
            items = tdims.get("items", []) if tdims.get("available") else []
            pred = {str(it.get("name")): float(it.get("contribution") or 0.0) for it in items}
            ordered_pred = sorted(pred.items(), key=lambda kv: kv[1], reverse=True)
            truth_items = sorted(((str(k), float(v)) for k, v in (tmap or {}).items()), key=lambda kv: kv[1], reverse=True)
            if not truth_items:
                continue
            primary = truth_items[0][0]
            top3 = [n for n, _ in ordered_pred[:3]]
            top1_hit = bool(ordered_pred and ordered_pred[0][0] == primary)
            top3_primary_hit = primary in top3
            top3_full_hit = all(n in top3 for n, _ in truth_items)
            recall = sum(1 for n, _ in truth_items if n in top3) / len(truth_items)
            errs = [abs(pred.get(n, 0.0) - v) for n, v in truth_items]
            detail["dimensions"][dim] = {"truth_contributions_sorted": truth_items, "predicted_top3": ordered_pred[:3], "top1_hit": top1_hit, "top3_primary_hit": top3_primary_hit, "top3_full_hit": top3_full_hit, "top3_recall": round(recall, 4), "contribution_mae": round(float(sum(errs) / len(errs)), 4) if errs else None, "contribution_max_error": round(float(max(errs)), 4) if errs else None, "baseline_credibility": tdims.get("baseline_credibility"), "dimension_available": bool(tdims.get("available"))}
            out["top1_total"] += 1
            out["top1_hits"] += 1 if top1_hit else 0
            out["top3_primary_hits"] += 1 if top3_primary_hit else 0
            out["top3_full_hits"] += 1 if top3_full_hit else 0
            out["top3_recall_sum"] += recall
            out["contribution_abs_errors"].extend(errs)
        out["details"].append(detail)
    total = out["top1_total"]
    errs = out["contribution_abs_errors"]
    out["top1_hit_rate"] = round(out["top1_hits"] / total, 4) if total else None
    out["top3_primary_hit_rate"] = round(out["top3_primary_hits"] / total, 4) if total else None
    out["top3_full_hit_rate"] = round(out["top3_full_hits"] / total, 4) if total else None
    out["top3_mean_recall"] = round(out["top3_recall_sum"] / total, 4) if total else None
    out["contribution_mae"] = round(float(sum(errs) / len(errs)), 4) if errs else None
    out["contribution_abs_error_count"] = len(errs)
    out["contribution_errors"] = [round(float(x), 4) for x in errs]
    for k in ("contribution_abs_errors", "top1_hits", "top3_primary_hits", "top3_full_hits", "top3_recall_sum"):
        out.pop(k, None)
    return out

def _event_overlap_ms(a_start, a_end, b_start, b_end):
    return max(0.0, min(a_end, b_end) - max(a_start, b_start)) > 0


def semi_synthetic_metrics(truth_doc, background_events, injected_events, interval_seconds=None):
    """Evaluate injections against real background alerts without calling all non-injected alerts FP."""
    interval = float(interval_seconds or truth_doc.get("interval_seconds") or 3600.0)
    truth = [t for t in truth_doc.get("events", []) if t.get("start_time") and t.get("end_time")]
    bg = [p for p in (background_events or []) if p.get("start_time") and p.get("end_time") and p.get("anomaly_type") != "data_gap"]
    pred_raw = [p for p in (injected_events or []) if p.get("start_time") and p.get("end_time") and p.get("anomaly_type") != "data_gap"]
    tol = max(2.0 * interval * 1000.0, 0.0)
    t_items = [{"t": t, "s": _ms(t["start_time"]), "e": _ms(t["end_time"])} for t in truth]
    # Merge duplicate predicted alerts of the same type within one sampling interval,
    # consistent with event_metrics duplicate-alert handling.
    interval_ms = interval * 1000.0
    pred_sorted = sorted(pred_raw, key=lambda x: _ms(x["start_time"]))
    pred: list[dict[str, Any]] = []
    for p in pred_sorted:
        ps, pe = _ms(p["start_time"]), _ms(p["end_time"])
        if pred and pred[-1].get("anomaly_type") == p.get("anomaly_type"):
            last_e = _ms(pred[-1]["end_time"])
            if ps - last_e <= interval_ms:
                if pe > last_e:
                    pred[-1] = {**pred[-1], "end_time": p["end_time"]}
                continue
        pred.append(dict(p))
    p_items = [{"p": p, "s": _ms(p["start_time"]), "e": _ms(p["end_time"])} for p in pred]
    b_items = [{"p": p, "s": _ms(p["start_time"]), "e": _ms(p["end_time"])} for p in bg]
    pairs = []
    for ti, t in enumerate(t_items):
        for pi, p in enumerate(p_items):
            overlap = max(0.0, min(t["e"], p["e"]) - max(t["s"], p["s"]))
            gap = max(p["s"] - t["e"], t["s"] - p["e"], 0.0)
            if overlap > 0 or gap <= tol:
                union = max(t["e"], p["e"]) - min(t["s"], p["s"])
                pairs.append((overlap / union if union > 0 else 0.0, ti, pi))
    pairs.sort(reverse=True)
    used_t, used_p, matches = set(), set(), []
    for iou, ti, pi in pairs:
        if ti in used_t or pi in used_p:
            continue
        used_t.add(ti); used_p.add(pi); matches.append((ti, pi))
    tp = len(matches); fn = len(t_items) - tp
    matched_pred_ids = {id(p_items[pi]["p"]) for _, pi in matches}
    new_unmatched = []
    background_carried = []
    for pi, p in enumerate(p_items):
        if pi in used_p:
            continue
        overlaps_bg = any(_event_overlap_ms(p["s"], p["e"], b["s"], b["e"]) for b in b_items)
        rec = {"event_id": p["p"].get("event_id"), "start_time": p["p"].get("start_time"), "anomaly_type": p["p"].get("anomaly_type"),
               "metric": p["p"].get("metric"), "overlaps_background_alert": overlaps_bg}
        if overlaps_bg:
            background_carried.append(rec)
        else:
            new_unmatched.append(rec)
    per_type = {}
    for t in truth:
        at = t.get("anomaly_type")
        per_type.setdefault(at, {"n_truth": 0, "tp": 0})
        per_type[at]["n_truth"] += 1
    for ti, pi in matches:
        at = truth[ti].get("anomaly_type")
        per_type.setdefault(at, {"n_truth": 0, "tp": 0})["tp"] += 1
    per_type_recall = {k: round(v["tp"] / max(v["n_truth"], 1), 4) for k, v in per_type.items()}
    return {
        "n_truth_injections": len(truth),
        "n_background_alerts": len(bg),
        "n_injected_alerts": len(pred),
        "injected_tp": tp,
        "injected_fn": fn,
        "injected_recall": round(tp / max(len(truth), 1), 4) if truth else None,
        "background_carried_unmatched_alerts": len(background_carried),
        "new_unmatched_alerts": len(new_unmatched),
        "unmatched_pred_not_all_fp_note": "未匹配注入真值的告警区分是否为原始背景已有告警；真实背景可能含真实异常，不能全部视为误报",
        "per_type_recall": per_type_recall,
        "background_carried_details": background_carried[:30],
        "new_unmatched_details": new_unmatched[:30],
        "matches": [{"truth_injection_id": t_items[ti]["t"].get("injection_id"), "pred_event_id": p_items[pi]["p"].get("event_id"),
                     "truth_type": t_items[ti]["t"].get("anomaly_type"), "pred_type": p_items[pi]["p"].get("anomaly_type")} for ti, pi in matches],
    }


def aggregation_metrics(events, incidents_doc):
    incs = incidents_doc.get("incidents", []) or []
    counts = incidents_doc.get("counts", {}) or {}
    multi = [i for i in incs if len(i.get("event_ids", [])) > 1]
    return {
        "events_before": counts.get("events_before", len(events)),
        "incidents_after": counts.get("incidents_after", len(incs)),
        "reduction": counts.get("reduction", len(events) - len(incs)),
        "reduction_ratio": counts.get("reduction_ratio"),
        "multi_event_incidents": len(multi),
        "avg_events_per_incident": round(len(events) / max(len(incs), 1), 4) if incs else None,
        "max_events_in_incident": max((len(i.get("event_ids", [])) for i in incs), default=0),
    }
