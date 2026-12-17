"""CLI: FlowSense result self-check."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.selfcheck import run_selfcheck  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 报告/事件/聚合/数据一致性自检")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    args = ap.parse_args()
    try:
        res = run_selfcheck(args.run_dir, args.out_dir)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"success": res["ok"], "selfcheck_json": str((Path(args.out_dir or args.run_dir) / "selfcheck.json").resolve()),
                      "passed": res["passed"], "failed": res["failed"], "total": res["total"],
                      "failed_checks": [c["name"] + ": " + c["detail"] for c in res["checks"] if c["status"] != "pass"]},
                     ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
