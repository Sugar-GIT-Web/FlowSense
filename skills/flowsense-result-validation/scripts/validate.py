"""CLI: cross-validation, consensus scoring and event filtering."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.common import load_config  # noqa: E402
from flowsense_lib.validate import run_validation  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 结果交叉验证")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    out_dir = args.out_dir or args.run_dir
    try:
        final = run_validation(args.run_dir, out_dir, cfg)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(
        json.dumps(
            {
                "success": True,
                "events_final_json": str((Path(out_dir) / "events_final.json").resolve()),
                "events_csv": str((Path(out_dir) / "events_final.csv").resolve()),
                "kept": [
                    {
                        "event_id": e["event_id"],
                        "metric": e["metric"],
                        "anomaly_type": e["anomaly_type"],
                        "start_time": e["start_time"],
                        "end_time": e["end_time"],
                        "severity": e["severity"],
                        "evidence_support_score": e.get("evidence_support_score"),
                        "threshold_stability": e.get("threshold_stability"),
                        "detectors": e.get("detectors"),
                    }
                    for e in final["events"]
                ],
                "filtered_out": len(final["filtered_out"]),
                "business_peaks": len(final["business_peaks"]),
                "data_gaps": len(final["data_gaps"]),
                "incidents": final.get("incident_counts", {}),
                "events_incidents_json": str((Path(out_dir) / "events_incidents.json").resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
