"""Run logging and performance statistics (script vs agent end-to-end)."""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .common import atomic_write_json, read_json

CSV_FIELDS = [
    "run_id", "recorded_at", "dataset_id", "task_type", "plan_version", "enabled_detectors",
    "script_runs", "script_success_rate", "script_seconds_total", "agent_wall_seconds_available",
    "agent_wall_seconds", "model_name", "token_usage_available", "token_total", "retries",
    "completion_status", "kept_events", "incidents_after",
]


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def collect_run_metrics(
    input_dir: str | Path,
    out_dir: str | Path | None = None,
    *,
    run_id: str | None = None,
    task_type: str | None = None,
    model_name: str | None = None,
    token_usage: int | str | None = None,
    agent_wall_seconds: float | None = None,
    completion_status: str | None = None,
    retries: int | None = None,
    degradations: list[str] | None = None,
    state_dir: str | Path | None = None,
    task_goal: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    run = Path(input_dir)
    out = Path(out_dir) if out_dir else run
    out.mkdir(parents=True, exist_ok=True)
    profile = read_json(run / "profile.json") if (run / "profile.json").exists() else {}
    plan = read_json(run / "analysis_plan.json") if (run / "analysis_plan.json").exists() else {}
    final = read_json(run / "events_final.json") if (run / "events_final.json").exists() else {}
    selfcheck = read_json(run / "selfcheck.json") if (run / "selfcheck.json").exists() else {}
    py_calls = _read_jsonl(run / "py_calls.jsonl")
    trace_entries = _read_jsonl(run / "run_trace.jsonl")
    dataset_id = profile.get("dataset_id") or final.get("dataset_id") or "unknown"
    recorded_at = datetime.now().astimezone().isoformat(timespec="seconds")
    run_id = run_id or f"{dataset_id}_{datetime.now().astimezone().strftime('%Y%m%d_%H%M%S')}"
    task_type_final = task_type or plan.get("task_mode") or "unknown"
    model_name_final = model_name or os.environ.get("FLOWSENSE_MODEL_NAME")
    model_info = {"name": model_name_final, "available": bool(model_name_final),
                  "note": "由平台/调用方通过 --model-name 或 FLOWSENSE_MODEL_NAME 提供" if model_name_final else "平台未提供，未估算"}

    if token_usage is None:
        token_info = {"available": False, "value": None, "total_tokens": None,
                      "note": "平台未提供 Token 用量，未估算、未冒充实测"}
    else:
        try:
            if isinstance(token_usage, str):
                tu = token_usage.strip()
                if tu.startswith("{"):
                    val = json.loads(tu)
                    token_info = {"available": True, "value": val, "total_tokens": val.get("total_tokens") or val.get("total"), "note": "由调用方提供"}
                else:
                    token_info = {"available": True, "value": int(float(tu)), "total_tokens": int(float(tu)), "note": "由调用方提供"}
            else:
                token_info = {"available": True, "value": token_usage, "total_tokens": token_usage, "note": "由调用方提供"}
        except Exception as exc:  # noqa: BLE001
            token_info = {"available": False, "value": None, "total_tokens": None, "note": f"Token 参数解析失败，未记录: {exc}"}

    skill_calls = []
    stage_seconds: dict[str, float] = {}
    stage_runs: dict[str, int] = {}
    success_count = 0
    for rec in py_calls:
        script = str(rec.get("script") or "unknown")
        skill = str(rec.get("skill") or "unknown")
        ok = int(rec.get("returncode", 1)) == 0
        sec = float(rec.get("seconds") or 0.0)
        success_count += 1 if ok else 0
        skill_calls.append({"ts": rec.get("ts"), "skill": skill, "script": script, "returncode": rec.get("returncode"), "seconds": sec, "success": ok})
        stage_seconds[script] = round(stage_seconds.get(script, 0.0) + sec, 3)
        stage_runs[script] = stage_runs.get(script, 0) + 1
    script_total = len(py_calls)
    script_seconds_total = round(sum(float(r.get("seconds") or 0.0) for r in py_calls), 3)
    script_success_rate = round(success_count / script_total, 4) if script_total else None
    by_skill: dict[str, int] = {}
    for rec in py_calls:
        sk = str(rec.get("skill") or "unknown")
        by_skill[sk] = by_skill.get(sk, 0) + 1
    retries_derived = max(0, script_total - len(set((r.get("skill"), r.get("script")) for r in py_calls)))
    retries_final = retries if retries is not None else retries_derived
    plan_revisions = []
    state_plan = None
    if state_dir and (Path(state_dir) / "state.json").exists():
        state = read_json(Path(state_dir) / "state.json")
        plan_revisions = state.get("plan_history", []) or []
        state_plan = state.get("plan")
    agent_available = agent_wall_seconds is not None
    if completion_status is None:
        if selfcheck and not selfcheck.get("ok", True):
            completion_status = "completed_with_selfcheck_failures"
        elif plan and script_total:
            completion_status = "completed"
        else:
            completion_status = "unknown"
    degradation_list = list(degradations or [])
    if plan.get("limitations"):
        degradation_list = list(dict.fromkeys(degradation_list + list(plan.get("limitations") or [])))
    incidents = final.get("incident_counts", {}) or {}
    result = {
        "run_id": run_id,
        "recorded_at": recorded_at,
        "dataset_id": dataset_id,
        "task_type": task_type_final,
        "task_goal": task_goal or plan.get("task_goal"),
        "actual_plan": {
            "task_mode": plan.get("task_mode"),
            "skills_sequence": [f"{s.get('skill')}/{s.get('script')}" for s in plan.get("skills_sequence", [])],
            "enabled_detectors": (plan.get("detection_methods") or {}).get("enabled_detectors"),
            "disabled_detectors": (plan.get("detection_methods") or {}).get("disabled_detectors"),
            "plan_file": str((run / "analysis_plan.json").resolve()) if (run / "analysis_plan.json").exists() else None,
        },
        "plan_revisions": {"count": len(plan_revisions), "revisions": plan_revisions},
        "skill_calls": {"total": script_total, "by_skill": by_skill, "calls": skill_calls},
        "tool_calls": {
            "flowsense_py_script_runs": script_total,
            "successful_runs": success_count,
            "failed_runs": script_total - success_count,
            "success_rate": script_success_rate,
            "trace_entries": len(trace_entries),
            "note": "flowsense_py 调用来自 py_calls.jsonl；其他工具调用以平台会话日志为准，未提供时不估算",
        },
        "stage_seconds": stage_seconds,
        "stage_runs": stage_runs,
        "script_seconds_total": script_seconds_total,
        "agent_wall_seconds": {"available": agent_available, "value": round(float(agent_wall_seconds), 3) if agent_available else None,
                               "note": "端到端 Agent 耗时由调用方通过 --agent-wall-seconds 提供；未提供时不估算" if not agent_available else "调用方实测提供"},
        "retries": {"count": int(retries_final), "derived_from_repeated_script_runs": retries_derived},
        "degradations": degradation_list[:50],
        "completion_status": completion_status,
        "model": model_info,
        "token_usage": token_info,
        "selfcheck": {"available": bool(selfcheck), "ok": selfcheck.get("ok"), "passed": selfcheck.get("passed"), "failed": selfcheck.get("failed")} if selfcheck else {"available": False},
        "event_summary": {"kept_events": len(final.get("events", []) or []), "incidents_after": incidents.get("incidents_after"), "events_before": incidents.get("events_before")},
        "note": note,
    }
    atomic_write_json(out / "run_log.json", result)
    csv_path = out / "run_log.csv"
    write_header = not csv_path.exists()
    row = {
        "run_id": run_id, "recorded_at": recorded_at, "dataset_id": dataset_id, "task_type": task_type_final,
        "plan_version": plan.get("plan_version"), "enabled_detectors": "|".join((plan.get("detection_methods") or {}).get("enabled_detectors") or []),
        "script_runs": script_total, "script_success_rate": script_success_rate, "script_seconds_total": script_seconds_total,
        "agent_wall_seconds_available": str(agent_available).lower(),
        "agent_wall_seconds": round(float(agent_wall_seconds), 3) if agent_available else "",
        "model_name": model_name_final or "", "token_usage_available": str(token_info["available"]).lower(),
        "token_total": token_info.get("total_tokens") if token_info["available"] else "",
        "retries": int(retries_final), "completion_status": completion_status,
        "kept_events": len(final.get("events", []) or []), "incidents_after": incidents.get("incidents_after"),
    }
    with open(csv_path, "a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        if write_header:
            writer.writeheader()
        writer.writerow(row)
    return result
