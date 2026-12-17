"""CLI: record FlowSense run log and performance metrics."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.telemetry import collect_run_metrics  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 运行日志与性能统计（区分脚本耗时与 Agent 端到端耗时）")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--state-dir", default=None)
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--task-type", default=None)
    ap.add_argument("--model-name", default=None, help="平台真实提供的模型名称；未提供则标记不可用")
    ap.add_argument("--token-usage", default=None, help="平台真实提供的 Token 用量（整数或 JSON）；未提供则标记不可用，不估算")
    ap.add_argument("--agent-wall-seconds", type=float, default=None, help="Agent 端到端实测耗时（秒）")
    ap.add_argument("--completion-status", default=None)
    ap.add_argument("--retries", type=int, default=None)
    ap.add_argument("--degradation", action="append", default=[])
    ap.add_argument("--task-goal", default=None)
    ap.add_argument("--note", default=None)
    args = ap.parse_args()
    try:
        res = collect_run_metrics(args.run_dir, args.out_dir, run_id=args.run_id, task_type=args.task_type,
                                  model_name=args.model_name, token_usage=args.token_usage,
                                  agent_wall_seconds=args.agent_wall_seconds, completion_status=args.completion_status,
                                  retries=args.retries, degradations=args.degradation, state_dir=args.state_dir,
                                  task_goal=args.task_goal, note=args.note)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    out = Path(args.out_dir or args.run_dir)
    print(json.dumps({"success": True, "run_log_json": str((out / "run_log.json").resolve()),
                      "run_log_csv": str((out / "run_log.csv").resolve()),
                      "run_id": res["run_id"], "task_type": res["task_type"],
                      "script_runs": res["skill_calls"]["total"],
                      "script_success_rate": res["tool_calls"]["success_rate"],
                      "script_seconds_total": res["script_seconds_total"],
                      "agent_wall_seconds_available": res["agent_wall_seconds"]["available"],
                      "token_usage_available": res["token_usage"]["available"],
                      "completion_status": res["completion_status"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
