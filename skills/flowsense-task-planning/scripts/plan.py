"""CLI: build structured FlowSense analysis plan."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.common import load_config  # noqa: E402
from flowsense_lib.planner import MODE_LABELS, build_plan  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 结构化任务规划与动态检测方法选择")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--task-mode", default="auto", help="auto 或 9 种任务模式之一")
    ap.add_argument("--user-intent", default="", help="用户自然语言请求原文或摘要")
    ap.add_argument("--goal", default=None)
    ap.add_argument("--metrics", default=None, help="逗号分隔的指定指标")
    ap.add_argument("--causal", action="store_true")
    ap.add_argument("--start-time", default=None)
    ap.add_argument("--end-time", default=None)
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    metrics = [m.strip() for m in args.metrics.split(",") if m.strip()] if args.metrics else None
    tr = {"start": args.start_time, "end": args.end_time} if (args.start_time or args.end_time) else None
    try:
        plan = build_plan(args.run_dir, args.out_dir, task_mode=args.task_mode, user_intent=args.user_intent,
                          goal=args.goal, metrics=metrics, causal=args.causal,
                          config=load_config(args.config), requested_time_range=tr)
    except Exception as exc:
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    out = Path(args.out_dir) if args.out_dir else Path(args.run_dir)
    print(json.dumps({
        "success": True,
        "analysis_plan_json": str((out / "analysis_plan.json").resolve()),
        "task_mode": plan["task_mode"],
        "task_mode_label": MODE_LABELS.get(plan["task_mode"], plan["task_mode"]),
        "enabled_detectors": plan["detection_methods"]["enabled_detectors"],
        "disabled_detectors": plan["detection_methods"]["disabled_detectors"],
        "limitations": plan["limitations"],
        "skills_sequence": [f"{s['skill']}/{s['script']}" for s in plan["skills_sequence"]],
        "expected_artifacts": plan["expected_artifacts"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
