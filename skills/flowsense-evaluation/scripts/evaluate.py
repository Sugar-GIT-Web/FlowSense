"""CLI: unified evaluation interface (event/point, attribution, aggregation, semi-synthetic)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from typing import Any
from flowsense_lib.common import atomic_write_json, read_json  # noqa: E402
from flowsense_lib.evaluate_lib import (  # noqa: E402
    aggregation_metrics,
    attribution_metrics,
    event_metrics,
    semi_synthetic_metrics,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 统一评估接口：事件/点级、溯源、聚合、半合成")
    ap.add_argument("--truth", required=True)
    ap.add_argument("--events", required=True)
    ap.add_argument("--root-cause", default=None, help="可选：root_cause.json，输出溯源 Top-1/Top-3 与贡献度误差")
    ap.add_argument("--background-events", default=None, help="可选：背景运行 events_final.json，半合成评价区分背景告警与新增告警")
    ap.add_argument("--incidents", default=None, help="可选：events_incidents.json，输出事件聚合指标")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    truth_doc = read_json(args.truth)
    final = read_json(args.events)
    interval = float(truth_doc.get("interval_seconds") or final.get("interval_seconds") or 60.0)
    metrics = event_metrics(truth_doc, final.get("events", []), interval)
    extras: dict[str, Any] = {}
    if args.root_cause:
        rc = read_json(args.root_cause)
        extras["attribution"] = attribution_metrics(truth_doc, rc)
    if args.incidents:
        inc = read_json(args.incidents)
        extras["aggregation"] = aggregation_metrics(final.get("events", []), inc)
    if args.background_events:
        bg_doc = read_json(args.background_events)
        bg_events = bg_doc.get("events", []) if isinstance(bg_doc, dict) else bg_doc
        extras["semi_synthetic"] = semi_synthetic_metrics(truth_doc, bg_events, final.get("events", []), interval)
    if extras:
        payload: dict[str, Any] = {"detection": metrics, **extras}
    else:
        payload = metrics
    if args.out:
        atomic_write_json(args.out, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
