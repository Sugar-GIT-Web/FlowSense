"""CLI: build PNG figures, Markdown, CSV and offline interactive HTML report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.common import load_config  # noqa: E402
from flowsense_lib.report import build_report  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 报告生成")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    out_dir = args.out_dir or args.run_dir
    try:
        res = build_report(args.run_dir, out_dir, cfg)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"success": True, **res}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
