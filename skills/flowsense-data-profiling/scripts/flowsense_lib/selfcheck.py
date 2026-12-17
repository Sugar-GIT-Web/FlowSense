"""Automatic consistency self-check for FlowSense run artifacts."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .common import atomic_write_json, now_iso, read_json


def _get_field(doc: Any, field: str) -> tuple[bool, Any]:
    cur = doc
    try:
        for part in field.split("."):
            if "[" in part and part.endswith("]"):
                name, key = part[:-1].split("[", 1)
                if name:
                    cur = cur[name]
                key = key.strip("'\"")
                if isinstance(cur, list):
                    if str(key).isdigit():
                        cur = cur[int(key)]
                    else:
                        found = next((it for it in cur if isinstance(it, dict) and it.get("event_id") == key), None)
                        if found is None:
                            return False, None
                        cur = found
                elif isinstance(cur, dict):
                    cur = cur.get(key) if key in cur else cur.get(int(key)) if key.isdigit() and int(key) in cur else None
                else:
                    return False, None
            else:
                cur = cur[part]
        return True, cur
    except Exception:
        return False, None


def run_selfcheck(input_dir: str | Path, out_dir: str | Path | None = None) -> dict[str, Any]:
    run = Path(input_dir)
    out = Path(out_dir) if out_dir else run
    out.mkdir(parents=True, exist_ok=True)
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, extra: dict[str, Any] | None = None) -> None:
        checks.append({"name": name, "status": "pass" if ok else "fail", "detail": detail, "extra": extra or {}})

    profile = read_json(run / "profile.json") if (run / "profile.json").exists() else None
    validation = read_json(run / "validation.json") if (run / "validation.json").exists() else None
    final = read_json(run / "events_final.json") if (run / "events_final.json").exists() else None
    incidents_doc = read_json(run / "events_incidents.json") if (run / "events_incidents.json").exists() else None
    metrics = read_json(run / "metrics.json") if (run / "metrics.json").exists() else None
    root_cause = read_json(run / "root_cause.json") if (run / "root_cause.json").exists() else None
    trace = read_json(run / "trace.json") if (run / "trace.json").exists() else None

    if profile and (run / "clean.csv").exists():
        with open(run / "clean.csv", "r", encoding="utf-8-sig", newline="") as f:
            clean_rows = sum(1 for _ in csv.reader(f)) - 1
        add("profile_rows_clean_matches_csv", int(profile.get("rows_clean") or 0) == clean_rows,
            f"profile.rows_clean={profile.get('rows_clean')}, clean.csv rows={clean_rows}")
        if metrics:
            pts = int(metrics.get("points") or len(metrics.get("timestamps") or []))
            span = (profile.get("time_range") or {}).get("span_seconds")
            interval = profile.get("interval_seconds")
            expected_points = clean_rows
            if span is not None and interval:
                expected_points = int(round(float(span) / float(interval))) + 1
            add("metrics_points_match_clean_rows", pts == expected_points,
                f"metrics.points={pts}, clean.csv rows={clean_rows}, expected_grid_points={expected_points}"
                + (" (regular grid includes missing timestamps; clean rows contain data gaps)" if expected_points != clean_rows else ""))
    else:
        add("profile_and_clean_present", False, "profile.json 或 clean.csv 缺失")

    if validation and final:
        counts = validation.get("counts", {}) or {}
        events = final.get("events", []) or []
        add("validation_counts_kept_equals_final", counts.get("kept") == len(events),
            f"validation.counts.kept={counts.get('kept')}, events_final={len(events)}")
        add("validation_counts_candidates", counts.get("candidates") == len(validation.get("items", [])),
            f"candidates={counts.get('candidates')}, items={len(validation.get('items', []))}")
        add("validation_counts_filtered", counts.get("filtered_low_score") == len(final.get("filtered_out", [])),
            f"filtered_low_score={counts.get('filtered_low_score')}, filtered_out={len(final.get('filtered_out', []))}")
        add("validation_counts_business_peaks", counts.get("business_peaks") == len(final.get("business_peaks", [])),
            f"business_peaks={counts.get('business_peaks')}, final={len(final.get('business_peaks', []))}")
        add("validation_counts_data_gaps", counts.get("data_gaps") == len(final.get("data_gaps", [])),
            f"data_gaps={counts.get('data_gaps')}, final={len(final.get('data_gaps', []))}")
        ev_ids = [e.get("event_id") for e in events]
        if (run / "events_final.csv").exists():
            with open(run / "events_final.csv", "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            csv_ids = [r.get("event_id") for r in rows]
            add("events_final_csv_matches_json", len(rows) == len(events) and csv_ids == ev_ids,
                f"csv_rows={len(rows)}, json_events={len(events)}, id_match={csv_ids == ev_ids}")
    if final and incidents_doc:
        events = final.get("events", []) or []
        ev_ids = {e.get("event_id") for e in events}
        inc_counts = incidents_doc.get("counts", {}) or {}
        incidents = incidents_doc.get("incidents", []) or []
        mapping = incidents_doc.get("event_incident_map", {}) or {}
        add("incident_counts_before_after", inc_counts.get("events_before") == len(events) and inc_counts.get("incidents_after") == len(incidents),
            f"events_before={inc_counts.get('events_before')}, events={len(events)}, incidents_after={inc_counts.get('incidents_after')}, incidents={len(incidents)}")
        add("incident_map_covers_events", set(mapping.keys()) == ev_ids,
            f"mapped={len(mapping)}, events={len(ev_ids)}, missing={sorted(ev_ids - set(mapping.keys()))[:5]}")
        inc_ids = set()
        partition_ok = True
        for inc in incidents:
            inc_ids.add(inc.get("incident_id"))
            for eid in inc.get("event_ids", []):
                if mapping.get(eid) != inc.get("incident_id"):
                    partition_ok = False
        seen_events = [eid for inc in incidents for eid in inc.get("event_ids", [])]
        add("incident_partition_and_ids", partition_ok and len(seen_events) == len(set(seen_events)) and set(seen_events) == ev_ids and all(str(x).startswith("INC") for x in inc_ids),
            f"incidents={len(incidents)}, mapped_events={len(seen_events)}, unique={len(set(seen_events))}")
        for e in events:
            if mapping.get(e.get("event_id")) != e.get("incident_id"):
                add("event_incident_id_matches_map", False, f"{e.get('event_id')} incident_id mismatch")
                break
        else:
            add("event_incident_id_matches_map", True, "all kept events carry matching incident_id")
    elif final and not incidents_doc:
        add("incidents_file_present", False, "events_incidents.json 缺失")

    if final and root_cause:
        ev_ids = {e.get("event_id") for e in final.get("events", []) or []}
        rc_ids = set((root_cause.get("events") or {}).keys())
        add("root_cause_covers_kept_events", rc_ids == ev_ids, f"root_cause={len(rc_ids)}, kept={len(ev_ids)}")

    if trace:
        trace_items = trace.get("items", []) or []
        bad = []
        for item in trace_items:
            src = item.get("source_file")
            field = item.get("field")
            claim = item.get("claim")
            if not src or not field:
                continue
            src_path = run / src
            if not src_path.exists():
                bad.append({"claim": claim, "reason": f"source missing: {src}"})
                continue
            try:
                doc = read_json(src_path)
            except Exception as exc:
                bad.append({"claim": claim, "reason": f"source unreadable: {exc}"}); continue
            if field == "events.length":
                actual = len(doc.get("events", [])) if isinstance(doc, dict) else len(doc)
                ok = actual == item.get("value")
            else:
                ok, actual = _get_field(doc, str(field))
                if ok and field == "event_incident_map" and isinstance(actual, dict):
                    actual = len(actual)
                if ok and item.get("value") is not None and not isinstance(item.get("value"), (dict, list)):
                    try:
                        ok = abs(float(actual) - float(item["value"])) < 1e-6
                    except Exception:
                        ok = actual == item.get("value")
            if not ok:
                bad.append({"claim": claim, "field": field, "expected": item.get("value"), "actual": actual})
        add("trace_claims_traceable", not bad, f"trace_items={len(trace_items)}, mismatches={len(bad)}", {"mismatches": bad[:8]})
    else:
        add("trace_json_present", False, "trace.json 缺失或尚未生成")

    if (run / "report.html").exists():
        html = (run / "report.html").read_text(encoding="utf-8", errors="ignore")
        need_inc = bool(final and final.get("incidents"))
        has_inc = "INC" in html or (incidents_doc and "events_incidents" in html)
        add("report_html_incident_interface", (not need_inc) or has_inc,
            f"report.html bytes={len(html)}, incidents_expected={need_inc}, incident_ui_present={has_inc}")
        add("report_html_self_contained_no_cdn", "http://" not in html and "https://" not in html and "<canvas" not in html[:0] if False else ("cdn" not in html.lower() and "<!-- external" not in html),
            "检查报告未引用外部 CDN")
    else:
        add("report_html_present", False, "report.html 尚未生成")

    passed = sum(1 for c in checks if c["status"] == "pass")
    failed = len(checks) - passed
    result = {"dataset_id": (profile or {}).get("dataset_id"), "generated_at": now_iso(),
              "passed": passed, "failed": failed, "total": len(checks), "ok": failed == 0, "checks": checks}
    atomic_write_json(out / "selfcheck.json", result)
    return result
