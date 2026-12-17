"""CLI: root-cause investigation using available dataset fields."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.common import load_config  # noqa: E402
from flowsense_lib.rootcause import run_root_cause  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 异常溯源")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    out_dir = args.out_dir or args.run_dir
    try:
        res = run_root_cause(args.run_dir, out_dir, cfg)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    summary = {}
    for eid, ev in res["events"].items():
        summary[eid] = {
            "observed_facts": len(ev["observed_facts"]),
            "statistical_inferences": len(ev["statistical_inferences"]),
            "hypotheses": len(ev["hypotheses_to_verify"]),
            "dimensions_available": [k for k, v in ev["dimensions"].items() if v.get("available")],
            "degraded": len(ev["degraded_analyses"]),
        }
    print(
        json.dumps(
            {
                "success": True,
                "root_cause_json": str((Path(out_dir) / "root_cause.json").resolve()),
                "summary": res["summary"],
                "events": summary,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
