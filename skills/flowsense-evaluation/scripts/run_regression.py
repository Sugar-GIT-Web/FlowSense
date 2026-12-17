"""CLI: script-level regression test: run full pipeline on synthetic datasets and evaluate."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[2] / "flowsense-data-profiling" / "scripts"
sys.path.insert(0, str(LIB))

from flowsense_lib.common import atomic_write_json, now_iso, read_json  # noqa: E402
from flowsense_lib.evaluate_lib import event_metrics  # noqa: E402

SKILLS = Path(__file__).resolve().parents[2]


def _run(script: str, args: list[str]) -> dict[str, Any]:
    t0 = time.time()
    proc = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, encoding="utf-8")
    out: dict[str, Any] = {"returncode": proc.returncode, "seconds": round(time.time() - t0, 2)}
    if proc.returncode != 0:
        out["stdout_tail"] = proc.stdout[-800:]
        out["stderr_tail"] = proc.stderr[-800:]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="FlowSense 脚本级回归评估")
    ap.add_argument("--data-root", required=True, help="包含 <scenario>/data.csv 与 truth.json 的目录")
    ap.add_argument("--out-dir", required=True, help="回归输出目录")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    root = Path(args.data_root)
    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    dirs = sorted([d for d in root.iterdir() if d.is_dir() and (d / "data.csv").exists() and (d / "truth.json").exists()])
    results = []
    stage_scripts = {
        "profile": SKILLS / "flowsense-data-profiling" / "scripts" / "profile.py",
        "analyze": SKILLS / "flowsense-time-series-analysis" / "scripts" / "analyze.py",
        "detect": SKILLS / "flowsense-anomaly-detection" / "scripts" / "detect.py",
        "validate": SKILLS / "flowsense-result-validation" / "scripts" / "validate.py",
        "root_cause": SKILLS / "flowsense-root-cause-analysis" / "scripts" / "root_cause.py",
        "report": SKILLS / "flowsense-visualization-report" / "scripts" / "build_report.py",
    }
    for d in dirs:
        run_dir = out_root / d.name
        run_dir.mkdir(parents=True, exist_ok=True)
        timing: dict[str, Any] = {}
        cfg_args = ["--config", args.config] if args.config else []
        r = _run(stage_scripts["profile"], ["--input", str(d / "data.csv"), "--out-dir", str(run_dir), *cfg_args])
        timing["profile"] = r
        if r["returncode"] == 0:
            for stage, run_flag in (("analyze", "--run-dir"), ("detect", "--run-dir"), ("validate", "--run-dir"), ("root_cause", "--run-dir"), ("report", "--run-dir")):
                r = _run(stage_scripts[stage], [run_flag, str(run_dir), "--out-dir", str(run_dir), *cfg_args])
                timing[stage] = r
                if r["returncode"] != 0:
                    break
        truth = read_json(d / "truth.json")
        metrics: dict[str, Any] = {}
        if (run_dir / "events_final.json").exists():
            final = read_json(run_dir / "events_final.json")
            metrics = event_metrics(truth, final.get("events", []), float(truth["interval_seconds"]))
        results.append({
            "dataset": d.name,
            "truth_events": len(truth.get("events", [])),
            "pipeline_ok": all(v["returncode"] == 0 for v in timing.values()) and len(timing) == 6,
            "seconds_total": round(sum(v["seconds"] for v in timing.values()), 2),
            "metrics": metrics,
        })
        print(f"[{d.name}] ok={results[-1]['pipeline_ok']} F1={metrics.get('event_f1')} P={metrics.get('event_precision')} R={metrics.get('event_recall')}")

    ok = [r for r in results if r["metrics"]]
    agg = {}
    if ok:
        for key in ("event_precision", "event_recall", "event_f1", "point_f1", "type_accuracy", "point_fpr"):
            vals = [r["metrics"].get(key) for r in ok if r["metrics"].get(key) is not None]
            agg[key] = round(sum(vals) / len(vals), 4) if vals else None
    report = {
        "generated_at": now_iso(),
        "note": "脚本级回归结果，仅评估脚本层算法；不能替代真实 Agent 端到端测试",
        "n_datasets": len(results),
        "aggregate": agg,
        "results": results,
    }
    atomic_write_json(out_root / "regression_report.json", report)
    lines = [
        "# FlowSense 脚本级回归评估摘要", "",
        f"- 数据集数量：{len(results)}；全部流水线成功：{sum(1 for r in results if r['pipeline_ok'])}",
        f"- 平均 event Precision / Recall / F1：{agg.get('event_precision')} / {agg.get('event_recall')} / {agg.get('event_f1')}",
        f"- 平均 point F1：{agg.get('point_f1')}；平均类型准确率：{agg.get('type_accuracy')}",
        "", "| 数据集 | 真值数 | 检出数 | TP | FP | FN | 事件P | 事件R | 事件F1 | 类型准确率 | 点F1 | FPR | 耗时(s) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        m = r["metrics"]
        lines.append(
            f"| {r['dataset']} | {r['truth_events']} | {m.get('n_pred','-')} | {m.get('tp','-')} | {m.get('fp','-')} | {m.get('fn','-')} | "
            f"{m.get('event_precision','-')} | {m.get('event_recall','-')} | {m.get('event_f1','-')} | {m.get('type_accuracy','-')} | "
            f"{m.get('point_f1','-')} | {m.get('point_fpr','-')} | {r['seconds_total']} |"
        )
    (out_root / "regression_summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"success": True, "aggregate": agg, "report": str((out_root / "regression_report.json").resolve())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
