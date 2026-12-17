"""CLI: CESNET-TimeSeries24 institution-level adapter."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.cesnet_adapter import (  # noqa: E402
    export_selected_datasets, list_archive_members, load_times, scan_institutions, select_institutions,
)
from flowsense_lib.common import atomic_write_json  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="CESNET-TimeSeries24 机构级数据适配器")
    ap.add_argument("--action", required=True, choices=["members", "scan", "select", "convert"])
    ap.add_argument("--archive", default=None)
    ap.add_argument("--times-tar", default=None)
    ap.add_argument("--times-out", default=None)
    ap.add_argument("--gran", default="1h", choices=["10m", "1h", "1d"])
    ap.add_argument("--scan-in", default=None)
    ap.add_argument("--scan-out", default=None)
    ap.add_argument("--scan-10m-in", default=None, help="可选：10分钟扫描结果，提供后要求双粒度均满足完整性条件")
    ap.add_argument("--selection-in", default=None)
    ap.add_argument("--selected-out", default=None)
    ap.add_argument("--out-root", default=None)
    ap.add_argument("--granularities", default="10m,1h")
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--days", type=float, default=30.0)
    ap.add_argument("--window-start", default=None, help="可选：统一窗口起点（UTC ISO，如 2023-10-29T01:00:00+00:00），用于跨粒度共同时间窗口")
    ap.add_argument("--max-files", type=int, default=None)
    args = ap.parse_args()
    try:
        if args.action == "members":
            res = list_archive_members(args.archive)
            print(json.dumps({"success": True, **res}, ensure_ascii=False, indent=2))
            return 0
        if args.action == "scan":
            times = load_times(args.times_tar, args.times_out)
            rows = scan_institutions(args.archive, times, gran=args.gran, max_files=args.max_files)
            if args.scan_out:
                atomic_write_json(args.scan_out, {"generated_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                                                  "granularity": args.gran, "institutions": rows})
            print(json.dumps({"success": True, "scanned": len(rows), "scan_out": args.scan_out,
                              "valid": sum(1 for r in rows if not r.get("error"))}, ensure_ascii=False))
            return 0
        if args.action == "select":
            scan_doc = json.loads(Path(args.scan_in).read_text(encoding="utf-8"))
            rows = scan_doc.get("institutions", scan_doc if isinstance(scan_doc, list) else [])
            aux_rows = None
            if args.scan_10m_in:
                aux_doc = json.loads(Path(args.scan_10m_in).read_text(encoding="utf-8"))
                aux_rows = aux_doc.get("institutions", aux_doc if isinstance(aux_doc, list) else [])
            sel = select_institutions(rows, n=args.n, min_days=args.days,
                                      interval_seconds=3600.0 if scan_doc.get("granularity", "1h") == "1h" else 600.0,
                                      scan_aux_10m=aux_rows)
            if args.selected_out:
                atomic_write_json(args.selected_out, sel)
            print(json.dumps({"success": True, "selected": [{k: x.get(k) for k in ("institution_id", "stratum", "median_bytes", "span_days", "completeness", "max_gap_seconds")} for x in sel.get("selected", [])],
                              "eligible_count": sel.get("eligible_count"), "selected_out": args.selected_out}, ensure_ascii=False, indent=2))
            return 0
        if args.action == "convert":
            times = load_times(args.times_tar, args.times_out)
            selection = json.loads(Path(args.selection_in).read_text(encoding="utf-8"))
            grans = [g.strip() for g in args.granularities.split(",") if g.strip()]
            manifest = export_selected_datasets(args.archive, times, selection, args.out_root, granularities=grans, days=args.days, window_start=args.window_start)
            print(json.dumps({"success": True, "manifest": str((Path(args.out_root) / "manifest.json").resolve()),
                              "datasets": len(manifest.get("datasets", [])),
                              "rows": sum(int(d.get("rows") or 0) for d in manifest.get("datasets", []) if "error" not in d)},
                             ensure_ascii=False, indent=2))
            return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
