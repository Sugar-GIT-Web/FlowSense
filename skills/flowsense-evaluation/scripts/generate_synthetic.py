"""CLI: generate synthetic FlowSense evaluation datasets."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.synth import SCENARIOS, generate  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 合成数据集生成")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--scenarios", default="all", help="逗号分隔场景名或 all")
    ap.add_argument("--seeds", default="1000", help="逗号分隔随机种子")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--interval-minutes", type=int, default=5)
    args = ap.parse_args()
    scenarios = SCENARIOS if args.scenarios == "all" else [s.strip() for s in args.scenarios.split(",") if s.strip()]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    out_root = Path(args.out_dir)
    created = []
    for sc in scenarios:
        for seed in seeds:
            d = out_root / f"{sc}_s{seed}"
            doc = generate(sc, seed, d, days=args.days, interval_minutes=args.interval_minutes)
            created.append({"scenario": sc, "seed": seed, "dir": str(d.resolve()), "events": len(doc["events"])})
    print(json.dumps({"success": True, "created": created, "count": len(created)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
