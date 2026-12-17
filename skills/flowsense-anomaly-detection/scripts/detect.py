"""CLI: run FlowSense anomaly detectors and build events."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.common import load_config  # noqa: E402
from flowsense_lib.detect import run_detection  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 异常检测")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--causal", action="store_true", help="在线因果模式（仅用当前及之前数据，跳过全局 Isolation Forest）")
    ap.add_argument("--metrics", default=None, help="逗号分隔的指标列过滤")
    ap.add_argument("--methods", default=None, help="comma separated detectors")
    ap.add_argument("--method-plan", default=None, help="analysis_plan.json path")
    args = ap.parse_args()
    cfg = load_config(args.config)
    out_dir = args.out_dir or args.run_dir
    metrics_filter = [m.strip() for m in args.metrics.split(",") if m.strip()] if args.metrics else None
    enabled_methods = None
    if args.method_plan:
        plan = json.loads(Path(args.method_plan).read_text(encoding="utf-8"))
        enabled_methods = (plan.get("detection_methods") or {}).get("enabled_detectors")
        if metrics_filter is None:
            plan_metrics = plan.get("metrics_filter")
            if not plan_metrics and plan.get("task_mode") == "metric_analysis":
                plan_metrics = plan.get("selected_metrics")
            if plan_metrics:
                metrics_filter = [str(m) for m in plan_metrics]
    elif args.methods:
        enabled_methods = [m.strip() for m in args.methods.split(",") if m.strip()]
    try:
        res = run_detection(args.run_dir, out_dir, cfg, causal=args.causal, metrics_filter=metrics_filter, enabled_methods=enabled_methods)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    per_metric = {}
    for m, md in res["metrics"].items():
        if md.get("skipped"):
            per_metric[m] = {"skipped": True}
            continue
        per_metric[m] = {
            "detectors": {k: {"available": v["available"], "flagged_points": v["flagged_points"]} for k, v in md["detectors"].items()},
            "events": len(md["events"]),
            "event_summary": [
                {"id": e["event_id"], "type": e["anomaly_type"], "start": e["start_time"], "end": e["end_time"], "detectors": e["detectors"]}
                for e in md["events"]
            ],
        }
    print(
        json.dumps(
            {
                "success": True,
                "detections_json": str((Path(out_dir) / "detections.json").resolve()),
                "causal": res["causal"],
                "enabled_methods": res.get("enabled_methods"),
                "method_selection_mode": res.get("method_selection_mode"),
                "total_events": len(res["events"]),
                "metrics": per_metric,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
