"""CLI: data ingest, field mapping, metric semantics and quality profiling."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.common import load_config  # noqa: E402
from flowsense_lib.profiling import profile_data  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 数据体检")
    ap.add_argument("--input", required=True, help="CSV/Excel 数据文件路径")
    ap.add_argument("--out-dir", required=True, help="运行目录（显式传入）")
    ap.add_argument("--config", default=None, help="可选配置 JSON")
    ap.add_argument("--dataset-id", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    try:
        profile = profile_data(args.input, args.out_dir, dataset_id=args.dataset_id, config=cfg)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    out = profile["quality"]
    print(
        json.dumps(
            {
                "success": True,
                "profile": str((Path(args.out_dir) / "profile.json").resolve()),
                "clean": profile["clean_file"],
                "rows_raw": profile["rows_raw"],
                "rows_clean": profile["rows_clean"],
                "metric_columns": profile["metric_columns"],
                "metric_semantics": {k: v.get("type") for k, v in profile["metric_semantics"].items()},
                "quality_score": out["quality_score"],
                "issues": out["issues"],
                "interval_seconds": profile["interval_seconds"],
                "fields": {k: bool(profile.get(k)) for k in ("has_device", "has_src_ip", "has_dst_ip", "has_protocol", "has_connections", "has_capacity")},
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
