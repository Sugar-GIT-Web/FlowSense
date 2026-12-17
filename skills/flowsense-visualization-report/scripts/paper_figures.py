"""CLI: export paper-grade figures (PNG 300dpi / SVG / PDF, single & double column)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.paper_figures import build_paper_figures  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 课程论文级静态图片导出")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--widths", default="single,double", help="single,double")
    ap.add_argument("--formats", default="png,svg,pdf", help="png,svg,pdf")
    ap.add_argument("--events", default=None, help="逗号分隔事件ID，默认选择偏离最大的前 top-n 个事件")
    ap.add_argument("--top-n", type=int, default=3)
    args = ap.parse_args()
    widths = [w.strip() for w in args.widths.split(",") if w.strip()]
    formats = [f.strip() for f in args.formats.split(",") if f.strip()]
    events = [e.strip() for e in args.events.split(",") if e.strip()] if args.events else None
    try:
        res = build_paper_figures(args.run_dir, args.out_dir, dpi=max(72, int(args.dpi)), widths=widths, formats=formats,
                                  events_filter=events, top_n=args.top_n)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    out = Path(args.out_dir) if args.out_dir else Path(args.run_dir) / "paper_figures"
    print(json.dumps({"success": True, "figures_manifest_json": str((out / "figures_manifest.json").resolve()),
                      "figure_files": len(res.get("figures", [])), "skipped": res.get("skipped", [])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
