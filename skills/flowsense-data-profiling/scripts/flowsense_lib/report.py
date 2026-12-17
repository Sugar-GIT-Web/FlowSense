"""Stage 6: static figures, Markdown report, CSV and offline interactive HTML report."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .analysis import phase_keys
from .common import atomic_write_json, fmt_num, now_iso, read_json, safe_float
from .html_report import render_html
from .selfcheck import run_selfcheck
from .profiling import load_clean

TYPE_CN = {
    "spike": "突增",
    "drop": "骤降",
    "sustained_high": "持续高负载",
    "periodic_anomaly": "周期异常",
    "level_shift": "水平漂移",
    "data_gap": "数据缺口",
    "point_outlier": "点离群",
}
DET_CN = {
    "rolling_z": "Rolling Z-Score",
    "mad": "MAD 鲁棒统计",
    "seasonal": "周期历史基线",
    "ewma": "EWMA",
    "cusum": "CUSUM",
    "iforest": "Isolation Forest",
    "fixed_threshold": "固定阈值法",
}


def _setup_matplotlib() -> tuple[Any, bool]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    names = {f.name for f in font_manager.fontManager.ttflist}
    zh = False
    for cand in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC", "WenQuanYi Micro Hei"):
        if cand in names:
            plt.rcParams["font.sans-serif"] = [cand, "DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            zh = True
            break
    return plt, zh


def _num(v: Any) -> float:
    return np.nan if v is None else float(v)


def _series_arrays(metrics_doc: dict[str, Any], metric: str) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    x = np.asarray([_num(v) for v in metrics_doc["series"][metric]], dtype=float)
    b = metrics_doc.get("baseline", {}).get(metric, {})
    base = {
        k: np.asarray([_num(v) for v in b.get(k, [np.nan] * len(x))], dtype=float)
        for k in ("expected", "lower", "upper")
    }
    return x, base


def _event_peak_index(event: dict[str, Any], x: np.ndarray, expected: np.ndarray) -> int:
    """Locate the true extremum index inside an event window.

    Shared by HTML trend/replay charts and static PNG marker plots:
    - drop: index of the minimum observed value;
    - level_shift: index of the largest ``|observed - baseline|`` (covers both
      upward and downward shifts);
    - other event types: argmax when ``observed_peak >= baseline_value``,
      otherwise argmin.
    """
    i0 = event.get("start_index")
    i1 = event.get("end_index")
    n = len(x)
    if i0 is None or i1 is None or n == 0:
        return int(i0) if i0 is not None else 0
    i0 = max(0, min(int(i0), n - 1))
    i1 = max(i0, min(int(i1), n - 1))
    seg = x[i0 : i1 + 1]
    if not np.isfinite(seg).any():
        return i0
    atype = event.get("anomaly_type")
    peak = event.get("observed_peak")
    base = event.get("baseline_value")
    # Prefer the point whose observed value matches the event's recorded
    # extremum (observed_peak) so marker time/value stay consistent with JSON
    # for every direction (including upward and downward level_shift events).
    if peak is not None:
        try:
            pv = float(peak)
        except (TypeError, ValueError):
            pv = float("nan")
        if np.isfinite(pv):
            diff_to_peak = np.abs(seg - pv)
            if np.isfinite(diff_to_peak).any():
                return i0 + int(np.nanargmin(diff_to_peak))
    if atype == "drop":
        return i0 + int(np.nanargmin(seg))
    if atype == "level_shift":
        exp_seg = expected[i0 : i1 + 1] if expected is not None and len(expected) >= i1 + 1 else np.array([])
        if len(exp_seg):
            diff = np.abs(seg - exp_seg)
            if np.isfinite(diff).any():
                return i0 + int(np.nanargmax(diff))
        if peak is not None and base is not None:
            return i0 + int(np.nanargmin(seg) if float(peak) < float(base) else np.nanargmax(seg))
        return i0 + int(np.nanargmax(np.abs(seg - np.nanmedian(seg))))
    if peak is not None and base is not None and float(peak) < float(base):
        return i0 + int(np.nanargmin(seg))
    return i0 + int(np.nanargmax(seg))


def _plot_all(
    fig_dir: Path,
    ts_index: pd.DatetimeIndex,
    metrics_doc: dict[str, Any],
    events: list[dict[str, Any]],
    zh: bool,
    plt: Any,
) -> list[str]:
    fig_dir.mkdir(parents=True, exist_ok=True)
    produced: list[str] = []
    metric = metrics_doc.get("primary_metric")
    if not metric or metric not in metrics_doc["series"]:
        return produced
    x, base = _series_arrays(metrics_doc, metric)
    t = ts_index.to_pydatetime()
    xv = np.where(np.isfinite(x), x, np.nan)
    evm = [e for e in events if e.get("metric") == metric and e.get("start_index") is not None]

    def _span(ax: Any) -> None:
        for e in evm:
            color = "#ef4444" if e["severity"] == "high" else "#f59e0b"
            ax.axvspan(t[e["start_index"]], t[min(e["end_index"] + 1, len(t) - 1)], color=color, alpha=0.16, lw=0)

    plt.figure(figsize=(12, 4.2), dpi=130)
    plt.plot(t, xv, color="#2563eb", lw=1.1, label=("实际流量" if zh else "Observed"))
    exp = base["expected"]
    if np.isfinite(exp).any():
        plt.plot(t, exp, color="#0891b2", lw=1.0, ls="--", label=("周期基线中位数" if zh else "Seasonal baseline"))
        plt.fill_between(t, base["lower"], base["upper"], color="#94a3b8", alpha=0.2, label=("基线正常区间" if zh else "Baseline band"))
    _span(plt.gca())
    plt.title(("流量趋势与周期基线 · " if zh else "Traffic trend and baseline · ") + metric)
    plt.xlabel("时间" if zh else "Time")
    plt.ylabel(metric)
    if np.isfinite(xv).any() and float(np.nanmin(xv)) >= 0:
        plt.ylim(bottom=0)
    plt.legend(loc="upper right", fontsize=8, ncol=4)
    plt.grid(alpha=0.25)
    plt.tight_layout()
    p_trend = fig_dir / "trend_overview.png"
    plt.savefig(p_trend)
    plt.close()
    produced.append(str(p_trend))

    plt.figure(figsize=(12, 4.2), dpi=130)
    plt.plot(t, xv, color="#334155", lw=0.9)
    exp = base["expected"]
    if np.isfinite(exp).any():
        plt.plot(t, exp, color="#0891b2", lw=0.9, ls="--")
    for e in evm:
        idx = int(e["start_index"])
        if idx < len(xv) and np.isfinite(xv[idx:int(e["end_index"]) + 1]).any():
            k = _event_peak_index(e, xv, base["expected"])
            plt.scatter([t[k]], [xv[k]], color="#dc2626" if e["severity"] == "high" else "#f59e0b", s=34, zorder=5)
            plt.annotate(e["event_id"], (t[k], xv[k]), fontsize=7, xytext=(3, 6), textcoords="offset points")
    _span(plt.gca())
    plt.title(("异常事件标记图 · " if zh else "Anomaly markers · ") + metric)
    plt.xlabel("时间" if zh else "Time")
    plt.ylabel(metric)
    if np.isfinite(xv).any() and float(np.nanmin(xv)) >= 0:
        plt.ylim(bottom=0)
    plt.grid(alpha=0.25)
    plt.tight_layout()
    p_anom = fig_dir / "anomaly_marked.png"
    plt.savefig(p_anom)
    plt.close()
    produced.append(str(p_anom))

    valid = xv[np.isfinite(xv)]
    if len(valid):
        plt.figure(figsize=(7.5, 4.0), dpi=130)
        plt.hist(valid, bins=min(60, max(10, int(np.sqrt(len(valid))))), color="#2563eb", alpha=0.8, edgecolor="white")
        for q, ls in ((0.5, "-"), (0.95, "--"), (0.99, ":")):
            v = float(np.quantile(valid, q))
            plt.axvline(v, color="#dc2626" if q > 0.9 else "#0f766e", ls=ls, lw=1.1, label=f"P{int(q*100)}={v:.3g}")
        plt.title(("流量分布统计 · " if zh else "Distribution · ") + metric)
        plt.xlabel(metric)
        plt.ylabel("频数" if zh else "Count")
        plt.legend(fontsize=8)
        plt.grid(alpha=0.25)
        plt.tight_layout()
        p_dist = fig_dir / "distribution.png"
        plt.savefig(p_dist)
        plt.close()
        produced.append(str(p_dist))

    hm = _heatmap_matrix(xv, ts_index)
    plt.figure(figsize=(10, 3.4), dpi=130)
    im = plt.imshow(hm, aspect="auto", cmap="viridis")
    plt.colorbar(im, fraction=0.025, pad=0.02)
    plt.xticks(range(24), [str(h) for h in range(24)], fontsize=7)
    plt.yticks(range(7), [("周一", "周二", "周三", "周四", "周五", "周六", "周日")[i] if zh else ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[i] for i in range(7)], fontsize=8)
    plt.title(("星期 × 小时 平均流量热力图 · " if zh else "Weekday x hour mean · ") + metric)
    plt.tight_layout()
    p_heat = fig_dir / "heatmap.png"
    plt.savefig(p_heat)
    plt.close()
    produced.append(str(p_heat))
    return produced


def _heatmap_matrix(xv: np.ndarray, ts_index: pd.DatetimeIndex) -> np.ndarray:
    mat = np.full((7, 24), np.nan)
    dow = np.array([ts.weekday() for ts in ts_index])
    hour = np.array([ts.hour for ts in ts_index])
    for d in range(7):
        for h in range(24):
            vals = xv[(dow == d) & (hour == h)]
            vals = vals[np.isfinite(vals)]
            if len(vals):
                mat[d, h] = float(np.mean(vals))
    return mat


def _recommendations(
    final: dict[str, Any],
    root: dict[str, Any],
    profile: dict[str, Any],
    events: list[dict[str, Any]],
) -> list[str]:
    recs: list[str] = []
    types: dict[str, int] = {}
    for e in events:
        types[e["anomaly_type"]] = types.get(e["anomaly_type"], 0) + 1
    if types.get("sustained_high") or types.get("level_shift"):
        recs.append("持续高负载 / 水平漂移事件：建议结合业务日历核对是否为计划内任务，并对相关链路/设备评估容量余量或配置限流与告警阈值。")
    if types.get("spike"):
        recs.append("突增事件：建议优先核查事件时段的高贡献设备与地址，确认是否存在批量传输、备份、迟到重试或异常会话。")
    if types.get("drop"):
        recs.append("骤降事件：建议同时排查链路/设备可用性、采集任务状态与业务侧变更，区分真实中断与采集缺失（当前可按时间缺口事件对照）。")
    if types.get("periodic_anomaly"):
        recs.append("周期异常：建议检查固定时段的定时任务（备份、同步、批处理），并考虑将已确认的周期模式纳入基线。")
    if final.get("data_gaps"):
        recs.append("数据缺口：建议修复采集链路或补齐缺失时段，避免缺口被误判为流量骤降。")
    if final.get("business_peaks"):
        recs.append("已识别正常业务高峰事件（不纳入异常表）：建议持续积累同位历史基线，按季度更新高峰时段清单。")
    rc_events = (root.get("events") or {}).values()
    if any((r.get("dimensions", {}).get("device", {}) or {}).get("concentration") == "single_dominant" for r in rc_events):
        recs.append("溯源显示存在单设备主导的流量变化：建议对该设备设置更细粒度的监控指标（会话数、队列/错包、接口吞吐）。")
    missing = [label for key, label in (("device", "设备"), ("src_ip", "源地址"), ("dst_ip", "目的地址"), ("protocol", "协议"), ("connections", "活跃连接数")) if not profile.get({"device": "has_device", "src_ip": "has_src_ip", "dst_ip": "has_dst_ip", "protocol": "has_protocol", "connections": "has_connections"}[key])]
    if missing:
        recs.append("当前数据缺少以下字段，溯源能力受限：" + "、".join(missing) + "；建议在后续采集或数据集选择中补充。")
    if not profile.get("has_capacity"):
        recs.append("当前数据未提供链路容量，未计算带宽利用率；如需利用率评估，请补充链路容量配置。")
    if not recs:
        recs.append("未检测到需要通过配置调整应对的异常事件；建议保持当前基线参数并持续监控。")
    recs.append("建议将本次验证通过的阈值参数冻结，并在独立验证集上定期复核误报率与一致性评分分布。")
    return recs


def _plot_event_zooms(fig_dir, ts_index, metrics_doc, events_json, zh, plt, top_n=3):
    """Render typical anomaly local zoom PNGs for HTML gallery / paper support."""
    produced = []
    if plt is None or not events_json:
        return produced
    fig_dir.mkdir(parents=True, exist_ok=True)
    events = sorted(events_json, key=lambda e: (float(e.get("deviation_ratio") or 0), 1 if e.get("severity") == "high" else 0), reverse=True)[:max(1, int(top_n))]
    for ev in events:
        metric = ev.get("metric")
        if metric not in metrics_doc.get("series", {}) or ev.get("start_index") is None or ev.get("end_index") is None:
            continue
        x = np.asarray([_num(v) for v in metrics_doc["series"][metric]], dtype=float)
        b = metrics_doc.get("baseline", {}).get(metric, {})
        exp = np.asarray([_num(v) for v in b.get("expected", [np.nan] * len(x))], dtype=float)
        lo = np.asarray([_num(v) for v in b.get("lower", [np.nan] * len(x))], dtype=float)
        hi = np.asarray([_num(v) for v in b.get("upper", [np.nan] * len(x))], dtype=float)
        s_i, e_i = int(ev["start_index"]), int(ev["end_index"])
        pk = int(ev.get("peak_index") if ev.get("peak_index") is not None else s_i)
        pad = max(6, int((e_i - s_i + 1) * 3))
        a, z = max(0, s_i - pad), min(len(ts_index) - 1, e_i + pad)
        t = ts_index[a:z + 1].to_pydatetime()
        xv = x[a:z + 1]
        plt.figure(figsize=(8.4, 3.4), dpi=130)
        plt.plot(t, xv, color="#1f4e79", lw=1.2, label="实际观测" if zh else "Observed")
        if np.isfinite(exp[a:z + 1]).any():
            plt.plot(t, exp[a:z + 1], color="#c55a11", lw=1.0, ls="--", label="同相位基线" if zh else "Baseline")
            if np.isfinite(lo[a:z + 1]).any() and np.isfinite(hi[a:z + 1]).any():
                l2 = np.maximum(lo[a:z + 1], 0) if np.isfinite(xv).any() and np.nanmin(xv) >= 0 else lo[a:z + 1]
                plt.fill_between(t, l2, hi[a:z + 1], color="#9fb8cf", alpha=0.35, label="正常基线带" if zh else "Band")
        plt.axvspan(t[max(0, s_i - a)], t[min(len(t) - 1, e_i - a)], color="#ef4444", alpha=0.14)
        plt.scatter([ts_index[pk].to_pydatetime()], [x[pk]], color="#dc2626", s=28, zorder=5, label="真实极值点" if zh else "Peak")
        plt.annotate(str(ev.get("event_id")), (ts_index[pk].to_pydatetime(), x[pk]), fontsize=8, xytext=(4, 8), textcoords="offset points")
        plt.title(("典型异常局部放大 · " if zh else "Event zoom · ") + str(ev.get("event_id")) + " · " + str(metric))
        plt.xlabel("时间" if zh else "Time")
        plt.ylabel(metric)
        if np.isfinite(xv).any() and float(np.nanmin(xv)) >= 0:
            plt.ylim(bottom=0)
        plt.legend(fontsize=7.5, loc="best")
        plt.grid(alpha=0.25)
        plt.tight_layout()
        p = fig_dir / f"zoom_{ev.get('event_id')}.png"
        plt.savefig(p, facecolor="white")
        plt.close()
        produced.append({"event_id": ev.get("event_id"), "metric": metric, "path": str(p), "relative_path": f"figures/{p.name}",
                         "peak_value": float(x[pk]) if np.isfinite(x[pk]) else None, "peak_time": ts_index[pk].isoformat(),
                         "peak_value_display": f"{x[pk]:,.2f}" if np.isfinite(x[pk]) else "-"})
    return produced


def build_report(input_dir: str | Path, out_dir: str | Path, config: dict[str, Any]) -> dict[str, Any]:
    """Build PNG figures, Markdown report, HTML report and trace map."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    fig_dir = out / "figures"
    profile = read_json(Path(input_dir) / "profile.json")
    metrics_doc = read_json(Path(input_dir) / "metrics.json")
    detections = read_json(Path(input_dir) / "detections.json")
    validation = read_json(Path(input_dir) / "validation.json")
    final = read_json(Path(input_dir) / "events_final.json")
    incidents_doc = read_json(Path(input_dir) / "events_incidents.json") if (Path(input_dir) / "events_incidents.json").exists() else None
    root = read_json(Path(input_dir) / "root_cause.json")
    clean, _ = load_clean(input_dir)
    ts_index = pd.DatetimeIndex(pd.to_datetime(metrics_doc["timestamps"]))
    events = final.get("events", [])
    primary = None
    for m in profile.get("metric_columns", []):
        if m in metrics_doc.get("series", {}):
            primary = m
            break
    metrics_doc["primary_metric"] = primary
    conv = metrics_doc.get("unit_conversion", {})

    plt, zh = _setup_matplotlib()
    figures = _plot_all(fig_dir, ts_index, metrics_doc, events, zh, plt)

    x = np.asarray([_num(v) for v in metrics_doc["series"].get(primary, [])], dtype=float) if primary else np.array([])
    xv = np.where(np.isfinite(x), x, np.nan)
    peak_value = float(np.nanmax(xv)) if len(xv) and np.isfinite(xv).any() else None
    peak_time = ts_index[int(np.nanargmax(xv))].isoformat() if peak_value is not None else None
    heat = _heatmap_matrix(xv, ts_index) if len(xv) else np.full((7, 24), np.nan)
    heat_json = [[None if not np.isfinite(v) else round(float(v), 4) for v in row] for row in heat]

    type_counts: dict[str, int] = {}
    for e in events:
        type_counts[e["anomaly_type"]] = type_counts.get(e["anomaly_type"], 0) + 1
    type_distribution = [{"label": k, "value": v} for k, v in sorted(type_counts.items(), key=lambda kv: -kv[1])]

    protocol_share: list[dict[str, Any]] = []
    proto_col = profile.get("field_mapping", {}).get("protocol")
    if proto_col and proto_col in clean.columns:
        vc = clean[proto_col].astype(str).value_counts(normalize=True).head(10)
        protocol_share = [{"name": str(k), "share": round(float(v), 4)} for k, v in vc.items()]

    contrib_ranking: list[dict[str, Any]] = []
    for ev in events:
        r = (root.get("events") or {}).get(ev["event_id"], {})
        best = None
        for key, label in (("device", "设备"), ("src_ip", "源地址"), ("dst_ip", "目的地址"), ("protocol", "协议")):
            d = (r.get("dimensions") or {}).get(key, {})
            if d.get("available") and d.get("items"):
                it = d["items"][0]
                cand = {"event_id": ev["event_id"], "dim": key, "dim_label": label, "name": it["name"], "contribution": it["contribution"]}
                if best is None or cand["contribution"] > best["contribution"]:
                    best = cand
        if best:
            contrib_ranking.append(best)

    recs = _recommendations(final, root, profile, events)
    ai = {
        "observed_facts": [],
        "statistical_inferences": [],
        "hypotheses_to_verify": [],
        "recommendations": recs,
    }
    ai["observed_facts"].append(
        f"数据共 {profile['rows_clean']} 行有效记录，时间范围 {profile['time_range']['start']} ~ {profile['time_range']['end']}，采样间隔 {profile['interval_seconds']} 秒；质量评分 {profile['quality']['quality_score']:.3f}。"
    )
    ai["observed_facts"].append(
        f"经交叉验证后保留 {len(events)} 个异常事件（候选 {len(validation.get('items', []))} 个，低评分过滤 {len(final.get('filtered_out', []))} 个，业务高峰 {len(final.get('business_peaks', []))} 个，数据缺口 {len(final.get('data_gaps', []))} 个）。"
    )
    for ev in events[:8]:
        ai["observed_facts"].append(
            f"{ev['event_id']}：{ev['metric']} 在 {ev['start_time']} ~ {ev['end_time']} 出现{TYPE_CN.get(ev['anomaly_type'], ev['anomaly_type'])}，观测峰值 {fmt_num(ev.get('observed_peak'))}，基线 {fmt_num(ev.get('baseline_value'))}，偏离 {fmt_num(ev.get('deviation_ratio'))} 倍，一致性评分 {fmt_num(ev.get('evidence_support_score'))}。"
        )
    seen_inf: set[str] = set()
    for ev in events:
        r = (root.get("events") or {}).get(ev["event_id"], {})
        for s in r.get("statistical_inferences", []):
            if s not in seen_inf and len(ai["statistical_inferences"]) < 12:
                seen_inf.add(s)
                ai["statistical_inferences"].append(s)
    seen_h: set[str] = set()
    for ev in events:
        r = (root.get("events") or {}).get(ev["event_id"], {})
        for h in r.get("hypotheses_to_verify", []):
            key = h.get("hypothesis", "")
            if key not in seen_h and len(ai["hypotheses_to_verify"]) < 10:
                seen_h.add(key)
                ai["hypotheses_to_verify"].append(h)

    detector_names = sorted({d for e in events for d in e.get("detectors", [])})
    for d in ("rolling_z", "mad", "seasonal", "ewma", "cusum", "iforest", "fixed_threshold"):
        if d not in detector_names:
            info = {}
            for mdoc in detections.get("metrics", {}).values():
                info = (mdoc.get("detectors") or {}).get(d, {})
                if info:
                    break
            if info.get("available"):
                detector_names.append(d)

    timestamps_ms = [int(ts.timestamp() * 1000) for ts in ts_index]
    n_points = len(ts_index)
    # Phase 1: the Python embedding stage never fixes a stride to drop points.
    # Full-resolution arrays are embedded so extreme values, event boundaries and
    # replay time indices remain exact; large visible ranges are reduced in the
    # browser at draw time via Min-Max buckets with forced extreme/event points.
    embed_stride = 1

    def _full(arr: list[Any]) -> list[Any]:
        return list(arr)

    series_cache: dict[str, np.ndarray] = {}
    events_json = []
    for e in events:
        e2 = dict(e)
        metric = e2.get("metric")
        if metric in metrics_doc.get("series", {}) and e2.get("start_index") is not None:
            if metric not in series_cache:
                series_cache[metric] = np.asarray([_num(v) for v in metrics_doc["series"][metric]], dtype=float)
            exp_arr = np.asarray(
                [
                    _num(v)
                    for v in metrics_doc.get("baseline", {}).get(metric, {}).get("expected", [np.nan] * len(series_cache[metric]))
                ],
                dtype=float,
            )
            pk = _event_peak_index(e2, series_cache[metric], exp_arr)
            e2["peak_index"] = int(pk)
            if 0 <= pk < len(ts_index):
                e2["peak_time"] = ts_index[pk].isoformat()
        else:
            e2["peak_index"] = e2.get("start_index")
        events_json.append(e2)

    zoom_figures = _plot_event_zooms(fig_dir, ts_index, metrics_doc, events_json, zh, plt) if plt is not None else []
    if zoom_figures:
        figures = list(figures) + [z["path"] for z in zoom_figures]

    gaps_json = []
    for g in final.get("data_gaps", []) or []:
        g2 = {k: g.get(k) for k in ("event_id", "start_time", "end_time", "duration_points")}
        try:
            st = pd.Timestamp(g.get("start_time")) if g.get("start_time") else None
            et = pd.Timestamp(g.get("end_time")) if g.get("end_time") else None
            if st is not None and len(ts_index):
                g2["start_index"] = int(ts_index.searchsorted(st, side="left"))
            if et is not None and len(ts_index):
                g2["end_index"] = int(max(0, ts_index.searchsorted(et, side="right") - 1))
        except Exception:  # noqa: BLE001
            pass
        gaps_json.append(g2)

    sev_counts = {"high": 0, "medium": 0, "low": 0}
    for e in events:
        sev = str(e.get("severity") or "low")
        sev_counts[sev if sev in sev_counts else "low"] += 1
    severity_distribution = [{"label": k, "value": v} for k, v in sev_counts.items() if v > 0]
    incidents_list = (incidents_doc or {}).get("incidents") or final.get("incidents") or []
    incident_counts = (incidents_doc or {}).get("counts") or final.get("incident_counts") or {
        "events_before": len(events), "incidents_after": len(incidents_list),
        "reduction": len(events) - len(incidents_list),
        "reduction_ratio": round((len(events) - len(incidents_list)) / len(events), 4) if events else 0.0,
    }
    avg_rate_mbps = None
    try:
        if primary and len(xv) and profile.get("interval_seconds"):
            avg_rate_mbps = float(np.nansum(xv)) * 8.0 / (len(xv) * float(profile["interval_seconds"]) * 1e6)
    except Exception:
        avg_rate_mbps = None
    report_data = {
        "meta": {
            "dataset_id": profile.get("dataset_id"),
            "generated_at": now_iso(),
            "interval_seconds": profile.get("interval_seconds"),
            "rows_clean": profile.get("rows_clean"),
            "time_range": profile.get("time_range"),
            "metrics": profile.get("metric_columns", []),
            "metric_semantics": profile.get("metric_semantics", {}),
            "field_mapping": profile.get("field_mapping", {}),
            "quality_score": profile["quality"]["quality_score"],
            "downsample_stride": embed_stride,
            "embed_mode": "full",
        },
        "replay_mode": "online_causal" if detections.get("causal") else "offline_result_replay",
        "kpis": {
            "primary_metric": primary,
            "total_volume": safe_float(np.nansum(xv)) if len(xv) else None,
            "peak_value": peak_value,
            "peak_time": peak_time,
            "n_events": len(events),
            "n_candidates": len(validation.get("items", [])),
            "n_filtered": len(final.get("filtered_out", [])),
            "n_business_peaks": len(final.get("business_peaks", [])),
            "n_high": sum(1 for e in events if e["severity"] == "high"),
            "n_high_conf": sum(1 for e in events if (e.get("evidence_support_score") or 0) >= float(config["validation"]["high_score"])),
            "high_score": float(config["validation"]["high_score"]),
            "quality_score": profile["quality"]["quality_score"],
            "n_quality_issues": len(profile["quality"].get("issues", [])),
            "n_gaps": len(profile["quality"].get("gaps", [])),
            "n_missing_points": sum(g.get("missing_points", 0) for g in profile["quality"].get("gaps", [])),
            "n_algorithms": len(detector_names),
            "n_incidents": len(incidents_list),
            "n_events_before": int(incident_counts.get("events_before", len(events))),
            "incident_reduction_ratio": incident_counts.get("reduction_ratio"),
            "avg_rate_mbps": avg_rate_mbps,
        },
        "timestamps_ms": timestamps_ms,
        "series": {m: _full(metrics_doc["series"][m]) for m in metrics_doc["series"]},
        "baseline": {
            m: {k: list(v) for k, v in b.items() if isinstance(v, list)}
            for m, b in metrics_doc.get("baseline", {}).items()
        },
        "metrics": [m for m in metrics_doc["series"]],
        "events": events_json,
        "data_gaps": gaps_json,
        "detector_names": detector_names,
        "type_distribution": type_distribution,
        "heatmap": heat_json,
        "heatmap_hours": [str(h) for h in range(24)],
        "protocol_share": protocol_share,
        "contribution_ranking": contrib_ranking,
        "severity_distribution": severity_distribution,
        "incidents": incidents_list,
        "incident_counts": incident_counts,
        "incident_method": (incidents_doc or {}).get("method") or final.get("incident_method") or {},
        "metric_correlations": (incidents_doc or {}).get("metric_correlations") or {},
        "zoom_figures": zoom_figures,
        "root_cause": root,
        "ai": ai,
    }
    html = render_html(report_data)
    html_path = out / "report.html"
    html_path.write_text(html, encoding="utf-8")

    _write_markdown(
        out / "report.md", profile, metrics_doc, validation, final, root, events, ai, figures, conv, primary
    )
    trace = _build_trace(profile, validation, final, events, incidents_doc)
    atomic_write_json(out / "trace.json", trace)
    selfcheck = run_selfcheck(out, out)
    return {"html": str(html_path.resolve()), "markdown": str((out / "report.md").resolve()), "figures": figures, "zoom_figures": zoom_figures, "selfcheck": selfcheck}


def _write_markdown(
    path: Path,
    profile: dict[str, Any],
    metrics_doc: dict[str, Any],
    validation: dict[str, Any],
    final: dict[str, Any],
    root: dict[str, Any],
    events: list[dict[str, Any]],
    ai: dict[str, Any],
    figures: list[str],
    conv: dict[str, Any],
    primary: str | None,
) -> None:
    L: list[str] = []
    L.append("# FlowSense 网络流量异常检测与智能分析报告\n")
    L.append(f"- 数据集：`{profile['dataset_id']}`")
    L.append(f"- 生成时间：{now_iso()}")
    L.append(f"- 数据文件：`{profile['file']}`（{profile['format'].upper()}，原始 {profile['rows_raw']} 行，清洗后 {profile['rows_clean']} 行）")
    tr = profile["time_range"]
    L.append(f"- 时间范围：{tr['start']} ~ {tr['end']}，采样间隔 {profile['interval_seconds']} 秒")
    L.append(f"- 质量评分：{profile['quality']['quality_score']:.3f}；问题：{'；'.join(profile['quality']['issues']) or '无'}\n")

    L.append("## 1. 数据概览与指标语义\n")
    L.append("| 标准字段 | 数据列 |\n|---|---|")
    for k, v in profile.get("field_mapping", {}).items():
        if v:
            L.append(f"| {k} | {v} |")
    L.append("\n| 指标列 | 语义类型 | 单位 | 缺失 | 异常说明 |\n|---|---|---|---|---|")
    for c in profile.get("metric_columns", []):
        s = profile["metric_semantics"].get(c, {})
        L.append(f"| {c} | {s.get('type')} | {s.get('unit','')} | {s.get('missing_values',0)} | {s.get('note','')} |")
    if conv:
        L.append("\n单位换算口径：")
        for c, v in conv.items():
            L.append(f"- `{c}`：{v['from']} → {v['to']}，`{v['formula']}`")
    L.append("")

    L.append("## 2. 时序统计特征与周期规律\n")
    L.append("| 指标 | 样本数 | 均值 | 中位数 | 标准差 | 偏度 | 相位方差解释率 |\n|---|---|---|---|---|---|---|")
    for m, md in (metrics_doc.get("metrics") or {}).items():
        st = md.get("stats", {})
        pe = md.get("periodicity", {})
        L.append(
            f"| {m} | {st.get('count','-')} | {fmt_num(st.get('mean'))} | {fmt_num(st.get('median'))} | {fmt_num(st.get('std'))} | {fmt_num(st.get('skew'))} | {fmt_num(pe.get('phase_variance_explained'))} |"
        )
    L.append("")

    L.append("## 3. 异常事件表（经交叉验证保留）\n")
    if not events:
        L.append("未发现通过交叉验证的异常事件。\n")
    else:
        L.append("| 事件 | 指标 | 类型 | 开始时间 | 结束时间 | 点数 | 观测峰值 | 基线均值 | 峰值/基线均值倍数 | 等级 | 一致性评分 | 命中检测器 |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for e in events:
            L.append(
                f"| {e['event_id']} | {e['metric']} | {TYPE_CN.get(e['anomaly_type'], e['anomaly_type'])} | {e['start_time']} | {e['end_time']} | {e['duration_points']} | {fmt_num(e.get('observed_peak'))} | {fmt_num(e.get('baseline_value'))} | {fmt_num(e.get('deviation_ratio'))} | {e['severity']} | {fmt_num(e.get('evidence_support_score'))} | {', '.join(e.get('detectors', []))} |"
            )
        L.append("")
        L.append("> 口径说明：峰值/基线均值倍数 = 观测峰值 ÷ 基线均值（下降事件为 基线均值 ÷ 观测谷值）；事件均值倍数与累计增量（事件窗观测总量 - 基线期望总量）见溯源分析与事件字段，不与峰值倍数混用。\n")
    cnt = validation.get("counts", {})
    L.append(
        f"验证统计：候选事件 {cnt.get('candidates', 0)} 个，保留 {cnt.get('kept', 0)} 个，低评分过滤 {cnt.get('filtered_low_score', 0)} 个，"
        f"判定为正常业务高峰 {cnt.get('business_peaks', 0)} 个，数据缺口 {cnt.get('data_gaps', 0)} 个。"
        "一致性评分（evidence_support_score）为加权算法支持度，不是概率置信度。\n"
    )

    if final.get("business_peaks"):
        L.append("### 判定为正常业务高峰（未纳入异常表）\n")
        for e in final["business_peaks"]:
            L.append(f"- {e['event_id']}：{e['start_time']} ~ {e['end_time']}，{TYPE_CN.get(e['anomaly_type'], e['anomaly_type'])}，峰值/基线均值倍数 {fmt_num(e.get('peak_baseline_ratio', e.get('deviation_ratio')))}，评分 {fmt_num(e.get('evidence_support_score'))}（位于历史高峰时段且未超季节基线，判为正常业务高峰）")
        L.append("")
    if final.get("data_gaps"):
        L.append("### 数据缺口（质量问题，不计入统计异常）\n")
        for e in final["data_gaps"]:
            L.append(f"- {e['event_id']}：{e['start_time']} ~ {e['end_time']}，缺失约 {e.get('duration_points')} 个采样点")
        L.append("")

    L.append("## 4. 异常溯源分析\n")
    if not events:
        L.append("无保留异常事件，溯源阶段无可分析对象。\n")
    for e in events:
        r = (root.get("events") or {}).get(e["event_id"], {})
        L.append(f"### 事件 {e['event_id']}（{e['metric']}，{TYPE_CN.get(e['anomaly_type'], e['anomaly_type'])}）\n")
        tot = r.get("total", {})
        L.append(f"- 总量对比：事件窗均值 {fmt_num(tot.get('event_mean'))}，基线窗均值 {fmt_num(tot.get('baseline_mean'))}，均值倍数（事件窗均值/基线均值） {fmt_num(tot.get('mean_baseline_ratio', tot.get('ratio')))}，累计增量（事件窗观测总量-基线期望总量） {fmt_num(tot.get('cumulative_delta', tot.get('delta_sum')))}，峰值/基线均值倍数 {fmt_num(tot.get('peak_baseline_ratio'))}")
        for key, label in (("device", "设备"), ("src_ip", "源地址"), ("dst_ip", "目的地址"), ("protocol", "协议")):
            d = (r.get("dimensions") or {}).get(key, {})
            if d.get("available"):
                items = "；".join(f"{it['name']}（贡献 {it['contribution']:.1%}，Δ={fmt_num(it['delta'])}）" for it in d.get("items", [])[:3])
                L.append(f"- {label}贡献度：{items}；集中度 {d.get('concentration')}（Top1={d.get('top1_share')}）")
            else:
                L.append(f"- {label}贡献度：不可用（{d.get('reason', '字段缺失')}）")
        conn = r.get("connections", {})
        if conn.get("available"):
            L.append(f"- 活跃连接数：事件均值 {fmt_num(conn.get('event_mean'))}，基线均值 {fmt_num(conn.get('baseline_mean'))}，倍数 {fmt_num(conn.get('ratio'))}")
        for t in r.get("observed_facts", []):
            L.append(f"- 观测事实：{t}")
        for t in r.get("statistical_inferences", []):
            L.append(f"- 统计推断：{t}")
        for h in r.get("hypotheses_to_verify", []):
            L.append(f"- 待验证假设：{h['hypothesis']}（支持证据：{h['supporting_evidence']}；缺失证据：{h['missing_evidence']}；建议下一步：{h['suggested_next_steps']}）")
        L.append("")

    L.append("## 5. 图表清单\n")
    for f in figures:
        L.append(f"- `{Path(f).name}`")
    L.append("- `report.html`：离线交互式报告（11 个模块，含回放、筛选排序与联动）\n")

    L.append("## 6. 综合结论与优化建议\n")
    L.append("**观测事实**")
    for x in ai["observed_facts"]:
        L.append(f"- {x}")
    L.append("\n**统计推断**")
    for x in ai["statistical_inferences"] or ["无"]:
        L.append(f"- {x}")
    L.append("\n**待验证假设**")
    for h in ai["hypotheses_to_verify"] or []:
        L.append(f"- {h.get('hypothesis', h)}")
    L.append("\n**优化建议**")
    for i, x in enumerate(ai["recommendations"], 1):
        L.append(f"{i}. {x}")
    L.append("\n## 7. 局限说明\n")
    L.append("- 统计异常不等同于网络故障或攻击；所有因果性解释均作为待验证假设给出。")
    L.append("- 异常等级由峰值/基线均值倍数与持续点数决定；一致性评分为证据支持度，非概率校准值。")
    if not profile.get("has_capacity"):
        L.append("- 数据未提供链路容量，未计算带宽利用率。")
    L.append("")
    path.write_text("\n".join(L), encoding="utf-8")


def _build_trace(
    profile: dict[str, Any],
    validation: dict[str, Any],
    final: dict[str, Any],
    events: list[dict[str, Any]],
    incidents_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "generated_at": now_iso(),
        "dataset_id": profile.get("dataset_id"),
        "note": "报告数字与工件字段映射（用于回溯校验）",
        "items": [
            {"claim": "数据质量评分", "value": profile["quality"]["quality_score"], "source_file": "profile.json", "field": "quality.quality_score"},
            {"claim": "清洗后行数", "value": profile["rows_clean"], "source_file": "profile.json", "field": "rows_clean"},
            {"claim": "候选事件数", "value": validation.get("counts", {}).get("candidates"), "source_file": "validation.json", "field": "counts.candidates"},
            {"claim": "保留事件数", "value": len(events), "source_file": "events_final.json", "field": "events.length"},
        ] + ([
            {"claim": "聚合前事件数", "value": (incidents_doc or {}).get("counts", {}).get("events_before"), "source_file": "events_incidents.json", "field": "counts.events_before"},
            {"claim": "聚合后网络事件数", "value": (incidents_doc or {}).get("counts", {}).get("incidents_after"), "source_file": "events_incidents.json", "field": "counts.incidents_after"},
            {"claim": "网络事件映射数", "value": len((incidents_doc or {}).get("event_incident_map", {})), "source_file": "events_incidents.json", "field": "event_incident_map"},
        ] if incidents_doc else [])
        + [
            {
                "claim": f"{e['event_id']} {e['metric']} {e['anomaly_type']}",
                "value": {
                    "start_time": e["start_time"],
                    "end_time": e["end_time"],
                    "observed_peak": e.get("observed_peak"),
                    "baseline_value": e.get("baseline_value"),
                    "deviation_ratio": e.get("deviation_ratio"),
                    "evidence_support_score": e.get("evidence_support_score"),
                },
                "source_file": "events_final.json",
                "field": f"events[{e['event_id']}]",
            }
            for e in events
        ],
    }
