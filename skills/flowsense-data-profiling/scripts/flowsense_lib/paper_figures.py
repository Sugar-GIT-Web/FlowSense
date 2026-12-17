"""Paper-grade static figures with traceable source metadata."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .common import atomic_write_json, now_iso, read_json

PALETTE = {
    "raw": "#1f4e79", "baseline": "#c55a11", "band": "#bdd7ee", "event": "#c00000",
    "accent": "#548235", "muted": "#7f7f7f", "grid": "#d9d9d9", "bar": "#2e75b6", "bar2": "#bf9000",
}
WIDTHS = {"single": (4.6, 3.1), "double": (7.2, 3.5)}


def _mpl():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.sans-serif": ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"],
        "font.family": "sans-serif",
        "axes.unicode_minus": False,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "axes.edgecolor": "#333333",
        "axes.linewidth": 0.8,
        "grid.color": PALETTE["grid"],
        "grid.alpha": 0.7,
        "grid.linestyle": "--",
        "legend.frameon": False,
        "font.size": 9,
    })
    return plt


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def _metric_unit(profile: dict[str, Any], metric: str) -> tuple[str, float]:
    sem = (profile.get("metric_semantics") or {}).get(metric, {})
    typ = sem.get("type")
    if typ in {"interval_volume", "cumulative_counter"}:
        return "MB/区间", 1e-6
    if typ == "packet_count":
        return "packets/区间", 1.0
    if typ == "packet_rate":
        return "pps", 1.0
    if typ == "rate":
        unit = sem.get("unit") or "Mbps"
        return unit, 1.0
    if typ == "connection_count":
        return "连接数", 1.0
    if typ == "ratio":
        return sem.get("unit") or "比例", 1.0
    return sem.get("unit") or "unit", 1.0


def _save(fig, out_dir: Path, stem: str, widths: list[str], formats: list[str], dpi: int,
          manifest: list[dict], meta: dict[str, Any], plt) -> None:
    for width in widths:
        if width not in WIDTHS:
            continue
        # For each width we recreate figure externally; this helper saves current fig using its figsize.
        for fmt in formats:
            path = out_dir / f"{stem}_{width}.{fmt}"
            kwargs = {"dpi": dpi, "bbox_inches": "tight", "facecolor": "white"} if fmt == "png" else {"bbox_inches": "tight", "facecolor": "white"}
            fig.savefig(path, **kwargs)
            manifest.append({"file": str(path.resolve()), "figure": stem, "width_type": width, "format": fmt,
                             "dpi": dpi if fmt == "png" else None, "figsize": [round(x, 2) for x in fig.get_size_inches()],
                             "source_files": meta.get("source_files", []), "event_ids": meta.get("event_ids", []),
                             "params": meta.get("params", {})})


def _make_figure(kind: str, width: str, data: dict[str, Any], plt):
    w, h = WIDTHS[width]
    fig, ax = plt.subplots(figsize=(w, h))
    ax.grid(True, axis="y")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    if kind == "trend":
        x = data["timestamps"]
        y = data["series"] * data["factor"]
        ax.plot(x, y, color=PALETTE["raw"], lw=1.1, label="实际观测")
        base = data["expected"] * data["factor"]
        if np.isfinite(base).any():
            ax.plot(x, base, color=PALETTE["baseline"], lw=1.0, ls="--", label="同相位历史基线")
        lo, hi = data["lower"] * data["factor"], data["upper"] * data["factor"]
        if np.isfinite(lo).any() and np.isfinite(hi).any():
            lo = np.where(lo < 0, 0, lo) if data["non_negative"] else lo
            ax.fill_between(x, lo, hi, color=PALETTE["band"], alpha=0.45, lw=0, label="正常基线带")
        for ev in data["events"]:
            s, e = ev["start"], ev["end"]
            ax.axvspan(s, e, color=PALETTE["event"], alpha=0.12)
            if ev.get("peak_time") is not None:
                ax.scatter([ev["peak_time"]], [ev["peak_value"] * data["factor"]], color=PALETTE["event"], s=18, zorder=5)
        ax.set_xlabel("时间")
        ax.set_ylabel(f"{data['metric_label']} ({data['unit']})")
        ax.set_title(f"总流量趋势与异常区间（{data['metric']}）", fontsize=10)
        ax.legend(loc="upper right", fontsize=7.5)
        try:
            fig.autofmt_xdate(rotation=25)
        except Exception:
            pass
    elif kind == "event_zoom":
        x = data["timestamps"]
        y = data["series"] * data["factor"]
        ax.plot(x, y, color=PALETTE["raw"], lw=1.2, label="实际观测")
        base = data["expected"] * data["factor"]
        if np.isfinite(base).any():
            ax.plot(x, base, color=PALETTE["baseline"], lw=1.0, ls="--", label="同相位历史基线")
        lo, hi = data["lower"] * data["factor"], data["upper"] * data["factor"]
        if np.isfinite(lo).any() and np.isfinite(hi).any():
            if data["non_negative"]:
                lo = np.maximum(lo, 0)
            ax.fill_between(x, lo, hi, color=PALETTE["band"], alpha=0.45, lw=0, label="正常基线带")
        ev = data["event"]
        ax.axvspan(ev["start"], ev["end"], color=PALETTE["event"], alpha=0.14, label="异常区间")
        ax.scatter([ev["peak_time"]], [ev["peak_value"] * data["factor"]], color=PALETTE["event"], s=28, zorder=5, label="真实极值点")
        ax.annotate(f"{ev['event_id']}\n{ev['peak_value'] * data['factor']:.4g} {data['unit']}",
                    xy=(ev["peak_time"], ev["peak_value"] * data["factor"]), xytext=(6, 12), textcoords="offset points",
                    fontsize=7, color=PALETTE["event"])
        ax.set_xlabel("时间")
        ax.set_ylabel(f"{data['metric_label']} ({data['unit']})")
        ax.set_title(f"典型异常局部放大：{ev['event_id']}（{data['metric']}）", fontsize=10)
        ax.legend(loc="best", fontsize=7)
        try:
            fig.autofmt_xdate(rotation=25)
        except Exception:
            pass
    elif kind == "incidents":
        labels = ["原始指标告警", "聚合网络事件"]
        vals = [data["before"], data["after"]]
        bars = ax.bar(labels, vals, color=[PALETTE["bar2"], PALETTE["bar"]], width=0.5)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v, f"{v}", ha="center", va="bottom", fontsize=9)
        ax.set_ylabel("数量（个）")
        ax.set_title(f"跨指标聚合前后告警数量对比（压缩率 {data['reduction_ratio']*100:.1f}%）", fontsize=10)
    elif kind == "attribution":
        items = data["items"]
        labels = [f"{it['event_id']} · {it['dim_label']}:{it['name']}" for it in items][::-1]
        vals = [it["contribution"] * 100 for it in items][::-1]
        ax.barh(labels, vals, color=PALETTE["bar"])
        ax.set_xlabel("贡献度 (%)")
        ax.set_title("事件主要来源贡献度排名（Top1 维度）", fontsize=10)
        for i, v in enumerate(vals):
            ax.text(v + 1, i, f"{v:.1f}%", va="center", fontsize=7)
    elif kind == "protocol":
        items = data["items"]
        names = [x["name"] for x in items][::-1]
        vals = [x["share"] * 100 for x in items][::-1]
        ax.barh(names, vals, color=PALETTE["accent"])
        ax.set_xlabel("流量占比 (%)")
        ax.set_title("协议流量分布", fontsize=10)
    elif kind == "detectors":
        events = data["events"]
        dets = data["detectors"]
        mat = np.array([[1.0 if d in (e.get("detectors") or []) else 0.0 for d in dets] for e in events])
        ax.imshow(mat, aspect="auto", cmap="Blues", vmin=0, vmax=1)
        ax.set_xticks(range(len(dets)))
        ax.set_xticklabels(dets, rotation=35, ha="right", fontsize=7)
        ax.set_yticks(range(len(events)))
        ax.set_yticklabels([e.get("event_id") for e in events], fontsize=6.5)
        ax.set_title("多算法检测证据矩阵（深色表示命中）", fontsize=10)
        ax.grid(False)
    return fig


def build_paper_figures(input_dir: str | Path, out_dir: str | Path | None = None, *, dpi: int = 300,
                        widths: list[str] | None = None, formats: list[str] | None = None,
                        events_filter: list[str] | None = None, top_n: int = 3) -> dict[str, Any]:
    run = Path(input_dir)
    out = Path(out_dir) if out_dir else run / "paper_figures"
    out.mkdir(parents=True, exist_ok=True)
    widths = widths or ["single", "double"]
    formats = formats or ["png", "svg", "pdf"]
    plt = _mpl()
    profile = read_json(run / "profile.json")
    metrics_doc = read_json(run / "metrics.json")
    final = read_json(run / "events_final.json")
    root = read_json(run / "root_cause.json") if (run / "root_cause.json").exists() else {}
    incidents_doc = read_json(run / "events_incidents.json") if (run / "events_incidents.json").exists() else {}
    ts = pd.DatetimeIndex(pd.to_datetime(metrics_doc["timestamps"]))
    primary = None
    for m in profile.get("metric_columns", []):
        if m in metrics_doc.get("series", {}):
            primary = m
            break
    series_map = metrics_doc.get("series", {})
    baseline_map = metrics_doc.get("baseline", {})
    manifest: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    events = final.get("events", []) or []

    if primary:
        x = np.asarray([_num(v) for v in series_map[primary]], dtype=float)
        b = baseline_map.get(primary, {}) or {}
        exp = np.asarray([_num(v) for v in b.get("expected", [np.nan] * len(x))], dtype=float)
        lo = np.asarray([_num(v) for v in b.get("lower", [np.nan] * len(x))], dtype=float)
        hi = np.asarray([_num(v) for v in b.get("upper", [np.nan] * len(x))], dtype=float)
        unit, factor = _metric_unit(profile, primary)
        sem = (profile.get("metric_semantics") or {}).get(primary, {})
        metric_label = {"traffic_bytes": "流量体积", "packets": "数据包数", "connections": "活跃连接数"}.get(primary, primary)
        non_negative = bool(np.isfinite(x).any() and np.nanmin(x) >= 0)
        ev_items = []
        for e in events:
            s_i = e.get("start_index"); e_i = e.get("end_index")
            if s_i is None or e_i is None:
                continue
            pk = e.get("peak_index")
            if pk is None:
                pk = s_i
            ev_items.append({"event_id": e.get("event_id"), "start": ts[int(s_i)], "end": ts[int(e_i)],
                             "peak_time": ts[int(pk)], "peak_value": float(x[int(pk)]) if np.isfinite(x[int(pk)]) else float("nan"),
                             "start_index": int(s_i), "end_index": int(e_i), "peak_index": int(pk)})
        data_trend = {"timestamps": ts, "series": x, "expected": exp, "lower": lo, "upper": hi, "factor": factor,
                      "unit": unit, "metric_label": metric_label, "metric": primary, "non_negative": non_negative, "events": ev_items}
        for width in widths:
            fig = _make_figure("trend", width, data_trend, plt)
            _save(fig, out, "fig_trend_overview", [width], formats, dpi, manifest,
                  {"source_files": ["metrics.json", "events_final.json", "profile.json"], "event_ids": [e["event_id"] for e in ev_items],
                   "params": {"metric": primary, "unit": unit, "factor": factor, "width": width, "dpi": dpi, "theme": "paper_white"}}, plt)
            plt.close(fig)

        # event zoom figures
        chosen = [e for e in events if (not events_filter or e.get("event_id") in events_filter)]
        if not events_filter:
            chosen = sorted(events, key=lambda e: (float(e.get("deviation_ratio") or 0), 1 if e.get("severity") == "high" else 0), reverse=True)
        chosen = chosen[: max(1, int(top_n ))]
        for e in chosen:
            eid = e.get("event_id")
            metric = e.get("metric") or primary
            if metric not in series_map:
                skipped.append({"figure": f"fig_event_zoom_{eid}", "reason": f"metric {metric} not in metrics"}); continue
            xm = np.asarray([_num(v) for v in series_map[metric]], dtype=float)
            bm = baseline_map.get(metric, {}) or {}
            expm = np.asarray([_num(v) for v in bm.get("expected", [np.nan] * len(xm))], dtype=float)
            lom = np.asarray([_num(v) for v in bm.get("lower", [np.nan] * len(xm))], dtype=float)
            him = np.asarray([_num(v) for v in bm.get("upper", [np.nan] * len(xm))], dtype=float)
            s_i, e_i = int(e.get("start_index")), int(e.get("end_index"))
            pk_i = int(e.get("peak_index") if e.get("peak_index") is not None else s_i)
            pad = max(6, int((e_i - s_i + 1) * 3))
            a, z = max(0, s_i - pad), min(len(ts) - 1, e_i + pad)
            unit_m, factor_m = _metric_unit(profile, metric)
            ev_zoom = {"event_id": eid, "start": ts[s_i], "end": ts[e_i], "peak_time": ts[pk_i],
                       "peak_value": float(xm[pk_i]) if np.isfinite(xm[pk_i]) else float("nan")}
            data_zoom = {"timestamps": ts[a:z + 1], "series": xm[a:z + 1], "expected": expm[a:z + 1],
                         "lower": lom[a:z + 1], "upper": him[a:z + 1], "factor": factor_m, "unit": unit_m,
                         "metric_label": metric, "metric": metric, "non_negative": bool(np.isfinite(xm[a:z + 1]).any() and np.nanmin(xm[a:z + 1]) >= 0),
                         "event": ev_zoom}
            for width in widths:
                fig = _make_figure("event_zoom", width, data_zoom, plt)
                _save(fig, out, f"fig_event_zoom_{eid}", [width], formats, dpi, manifest,
                      {"source_files": ["metrics.json", "events_final.json", "root_cause.json"], "event_ids": [eid],
                       "params": {"metric": metric, "window": [a, z], "width": width, "dpi": dpi, "theme": "paper_white"}}, plt)
                plt.close(fig)
    else:
        skipped.append({"figure": "fig_trend_overview", "reason": "no primary metric"})

    # incidents comparison
    if incidents_doc:
        counts = incidents_doc.get("counts", {}) or {}
        if counts.get("events_before") is not None:
            data_inc = {"before": counts.get("events_before"), "after": counts.get("incidents_after"),
                        "reduction_ratio": float(counts.get("reduction_ratio") or 0)}
            for width in widths:
                fig = _make_figure("incidents", width, data_inc, plt)
                _save(fig, out, "fig_incident_aggregation", [width], formats, dpi, manifest,
                      {"source_files": ["events_incidents.json", "final.json"], "event_ids": [],
                       "params": {"width": width, "dpi": dpi, "theme": "paper_white"}}, plt)
                plt.close(fig)
        else:
            skipped.append({"figure": "fig_incident_aggregation", "reason": "missing counts"})
    else:
        skipped.append({"figure": "fig_incident_aggregation", "reason": "events_incidents.json not available"})

    # attribution ranking from root_cause
    ranking = []
    for e in events:
        r = (root.get("events") or {}).get(e.get("event_id"), {})
        best = None
        for key, label in (("device", "设备"), ("src_ip", "源地址"), ("dst_ip", "目的地址"), ("protocol", "协议")):
            d = (r.get("dimensions") or {}).get(key, {})
            if d.get("available") and d.get("items"):
                it = d["items"][0]
                cand = {"event_id": e.get("event_id"), "dim": key, "dim_label": label, "name": it.get("name"), "contribution": float(it.get("contribution") or 0)}
                if best is None or cand["contribution"] > best["contribution"]:
                    best = cand
        if best:
            ranking.append(best)
    if ranking:
        data_rank = {"items": ranking[:8]}
        for width in widths:
            fig = _make_figure("attribution", width, data_rank, plt)
            _save(fig, out, "fig_attribution_ranking", [width], formats, dpi, manifest,
                  {"source_files": ["root_cause.json", "events_final.json"], "event_ids": [x["event_id"] for x in ranking[:8]],
                   "params": {"top_n": 8, "width": width, "dpi": dpi, "theme": "paper_white"}}, plt)
            plt.close(fig)
    else:
        skipped.append({"figure": "fig_attribution_ranking", "reason": "no available dimension contributions"})

    # protocol share
    proto_col = (profile.get("field_mapping") or {}).get("protocol")
    if proto_col:
        try:
            clean = pd.read_csv(run / "clean.csv", encoding="utf-8-sig", usecols=[proto_col])
            vc = clean[proto_col].astype(str).value_counts(normalize=True).head(8)
            items = [{"name": str(k), "share": float(v)} for k, v in vc.items()]
            for width in widths:
                fig = _make_figure("protocol", width, {"items": items}, plt)
                _save(fig, out, "fig_protocol_share", [width], formats, dpi, manifest,
                      {"source_files": ["clean.csv", "profile.json"], "event_ids": [],
                       "params": {"field": proto_col, "top_n": 8, "width": width, "dpi": dpi, "theme": "paper_white"}}, plt)
                plt.close(fig)
        except Exception as exc:
            skipped.append({"figure": "fig_protocol_share", "reason": str(exc)[:120]})
    else:
        skipped.append({"figure": "fig_protocol_share", "reason": "protocol field not available"})

    # detector evidence matrix
    if events:
        dets = sorted({d for e in events for d in (e.get("detectors") or [])})
        if dets:
            for width in widths:
                fig = _make_figure("detectors", width, {"events": events, "detectors": dets}, plt)
                _save(fig, out, "fig_detector_evidence", [width], formats, dpi, manifest,
                      {"source_files": ["events_final.json", "detection.json"], "event_ids": [e.get("event_id") for e in events],
                       "params": {"detectors": dets, "width": width, "dpi": dpi, "theme": "paper_white"}}, plt)
                plt.close(fig)
        else:
            skipped.append({"figure": "fig_detector_evidence", "reason": "no detector evidence"})
    else:
        skipped.append({"figure": "fig_detector_evidence", "reason": "no events"})

    manifest_doc = {
        "generated_at": now_iso(),
        "run_dir": str(run.resolve()),
        "dataset_id": profile.get("dataset_id"),
        "dpi": dpi,
        "widths": widths,
        "formats": formats,
        "font_config": {"family": ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"], "pdf_fonttype": 42, "svg_fonttype": "none"},
        "theme": "paper_white",
        "figures": manifest,
        "skipped": skipped,
    }
    atomic_write_json(out / "figures_manifest.json", manifest_doc)
    return manifest_doc
