"""CLI: time-series preparation, statistics, periodicity and robust baseline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.analysis import run_analysis  # noqa: E402
from flowsense_lib.common import load_config  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 时序统计分析")
    ap.add_argument("--run-dir", required=True, help="包含 profile.json 与 clean.csv 的目录")
    ap.add_argument("--out-dir", default=None, help="输出目录，默认同 run-dir")
    ap.add_argument("--config", default=None)
    ap.add_argument("--metric", default=None, help="仅分析指定指标列")
    args = ap.parse_args()
    cfg = load_config(args.config)
    out_dir = args.out_dir or args.run_dir
    try:
        res = run_analysis(args.run_dir, out_dir, cfg, limit_metric=args.metric)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    summary = {
        "success": True,
        "metrics_json": str((Path(out_dir) / "metrics.json").resolve()),
        "points": res["points"],
        "interval_seconds": res["interval_seconds"],
        "span_days": res["span_days"],
        "metrics": {
            m: {
                "stats": {k: md["stats"].get(k) for k in ("count", "mean", "median", "std", "skew", "min", "max")},
                "periodicity": md["periodicity"],
                "baseline_coverage": md["baseline"]["expected_coverage"],
            }
            for m, md in res["metrics"].items()
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
