"""CLI: inject semi-synthetic anomalies into an independent copy of real background traffic."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.semisynth import INJECTION_TYPES, inject_anomalies  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 半合成异常注入（基于真实背景流量的独立副本）")
    ap.add_argument("--input", required=True, help="真实背景标准化 CSV（只读，不修改）")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--types", default=",".join(INJECTION_TYPES), help="逗号分隔异常类型: spike,drop,sustained_high,level_shift,periodic_anomaly,mixed")
    ap.add_argument("--count-per-type", type=int, default=1)
    ap.add_argument("--strength", type=float, default=2.0)
    ap.add_argument("--duration-minutes", type=float, default=60.0)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--granularity", default="auto", choices=["auto", "10m", "1h"])
    args = ap.parse_args()
    types = [t.strip() for t in args.types.split(",") if t.strip()]
    try:
        res = inject_anomalies(args.input, args.out_dir, types=types, count_per_type=args.count_per_type,
                               strength=args.strength, duration_minutes=args.duration_minutes,
                               seed=args.seed, granularity=args.granularity)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    out = Path(args.out_dir)
    print(json.dumps({"success": True, "out_dir": str(out.resolve()), "data_csv": res["injected_csv"],
                      "background_csv": res["background_csv"], "truth_json": str((out / "truth.json").resolve()),
                      "injections": len(res.get("events", [])),
                      "types": [e["anomaly_type"] for e in res.get("events", [])]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
