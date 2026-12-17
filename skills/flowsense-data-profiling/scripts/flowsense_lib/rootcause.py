"""Stage 5: root-cause investigation using phase-matched historical baselines."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .common import atomic_write_json, now_iso, read_json, safe_float
from .profiling import load_clean

DIMENSIONS = [("device", "设备"), ("src_ip", "源地址"), ("dst_ip", "目的地址"), ("protocol", "协议")]


def _analyzed_values(df, profile, metric):
    s = pd.to_numeric(df[metric], errors="coerce").astype(float)
    if profile.get("metric_semantics", {}).get(metric, {}).get("type") == "cumulative_counter":
        d = s.diff(); d[d < 0] = np.nan
        return d
    return s


def _device_name(col):
    n = str(col)
    for pre in ("device_", "device-", "device"):
        if n.lower().startswith(pre):
            return n[len(pre):].lstrip("_-") or col
    return n


class _PhaseBaseline:
    def __init__(self, clean, values, p1, p2, base_mask, *, buffer_points, min_phase_samples,
                 min_baseline_points, phase_definition, excluded_points, excluded_windows):
        self.min_phase = int(min_phase_samples); self.min_base = int(min_baseline_points)
        self.buffer_points = int(buffer_points); self.phase_definition = phase_definition
        self.excluded_points = int(excluded_points); self.excluded_windows = int(excluded_windows)
        self.p1, self.p2 = p1, p2
        self.ts = pd.to_datetime(clean["timestamp"]).to_numpy()
        vals = pd.to_numeric(values, errors="coerce").to_numpy(dtype=float)
        valid = base_mask & np.isfinite(vals)
        self.base_points = int(valid.sum())
        bd = clean.copy()
        bd["v"] = vals; bd["p1"] = p1; bd["p2"] = p2; bd["__ts__"] = self.ts
        self.bd = bd[valid].copy()
        if len(self.bd):
            self.stats1 = self.bd.groupby("p1")["v"].agg(["median", "count"])
            self.stats2 = self.bd.groupby("p2")["v"].agg(["median", "count"])
            self.global_median = float(self.bd["v"].median())
        else:
            self.stats1 = pd.DataFrame(columns=["median", "count"])
            self.stats2 = pd.DataFrame(columns=["median", "count"])
            self.global_median = None
        self._cache = {}; self._cat_cache = {}

    def _choices(self, idxs):
        out = []
        for i in idxs:
            k1 = self.p1[i]
            c1 = int(self.stats1.loc[k1, "count"]) if k1 in self.stats1.index else 0
            if c1 >= self.min_phase:
                out.append({"level": "primary", "key": str(k1), "samples": c1, "expected": float(self.stats1.loc[k1, "median"])}); continue
            k2 = self.p2[i]
            c2 = int(self.stats2.loc[k2, "count"]) if k2 in self.stats2.index else 0
            if c2 >= self.min_phase:
                out.append({"level": "fallback", "key": str(k2), "samples": c2, "expected": float(self.stats2.loc[k2, "median"])}); continue
            out.append({"level": "global", "key": "__global__", "samples": self.base_points,
                        "expected": np.nan if self.global_median is None else self.global_median})
        return out

    def _meta(self, pts, cnt):
        p, f, g = int(cnt.get("primary", 0)), int(cnt.get("fallback", 0)), int(cnt.get("global", 0))
        if p > 0 and f == 0 and g == 0: src = "per_sample_same_phase_historical_median"
        elif p > 0: src = "per_sample_same_phase_with_fallback"
        elif f > 0: src = "time_of_day_fallback"
        else: src = "global_robust_median"
        notes = []
        if self.base_points < self.min_base:
            cred = "low"; notes.append(f"可用基线样本仅 {self.base_points} 个（<{self.min_base}），可信性低")
        elif pts and p / pts >= 0.8: cred = "high"
        elif pts and (p + f) / pts >= 0.6: cred = "medium"
        else: cred = "low"; notes.append("同相位样本不足，已使用降级基线")
        if g: notes.append(f"{g}/{pts} 个事件点使用全局稳健中位数兜底")
        if f: notes.append(f"{f}/{pts} 个事件点降级为同时段跨日历史中位数")
        if not notes: notes.append("事件点均使用同相位（工作日/周末+时段）历史中位数，已排除异常区间及缓冲区")
        return {"method": "per_sample_same_phase_historical_median", "phase_definition": self.phase_definition,
                "buffer_points": self.buffer_points, "excluded_anomaly_windows": self.excluded_windows,
                "excluded_points": self.excluded_points, "baseline_available_points": self.base_points,
                "min_phase_samples": self.min_phase, "min_baseline_points": self.min_base,
                "event_points": int(pts), "primary_phase_points": p, "fallback_time_of_day_points": f,
                "global_fallback_points": g, "source": src, "credibility": cred, "credibility_notes": notes}

    def total(self, idxs):
        key = tuple(idxs)
        if key in self._cache: return self._cache[key]
        ch = self._choices(idxs)
        exp_vals = [c["expected"] for c in ch if np.isfinite(c["expected"])]
        esum = float(sum(exp_vals)) if exp_vals else None
        meta = self._meta(len(idxs), Counter(c["level"] for c in ch))
        self._cache[key] = (esum, meta)
        return esum, meta

    def expected_by_category(self, idxs, cat_col=None, wide_cols=None):
        choices = self._choices(idxs)
        freq = Counter((c["level"], c["key"]) for c in choices)
        total = {}
        for (level, key), m in freq.items():
            if level == "primary": subset = self.bd[self.bd["p1"] == key]
            elif level == "fallback": subset = self.bd[self.bd["p2"] == key]
            else: subset = self.bd
            if len(subset) == 0: continue
            if cat_col:
                ck = (cat_col, level, key)
                if ck in self._cat_cache: med = self._cat_cache[ck]
                else:
                    tmp = subset[["__ts__", cat_col, "v"]].dropna(subset=["v"])
                    med = pd.Series(dtype=float) if len(tmp) == 0 else tmp.groupby(["__ts__", cat_col], sort=False)["v"].sum().unstack(fill_value=0.0).median(axis=0)
                    self._cat_cache[ck] = med
                for name, val in med.items():
                    total[str(name)] = total.get(str(name), 0.0) + float(val) * m
            else:
                cols = [c for c in (wide_cols or []) if c in subset.columns]
                ck = ("__wide__:" + "|".join(cols), level, key)
                if ck in self._cat_cache: med = self._cat_cache[ck]
                else:
                    med = subset[cols].apply(pd.to_numeric, errors="coerce").median(axis=0, skipna=True)
                    med.index = [_device_name(c) for c in med.index]
                    self._cat_cache[ck] = med
                for name, val in med.items():
                    if np.isfinite(val): total[str(name)] = total.get(str(name), 0.0) + float(val) * m
        return pd.Series(total, dtype=float)


def _contributions(event_values, event_cats, expected, direction, wide_event_sums=None):
    if len(event_values) == 0 and not wide_event_sums:
        return {"available": False, "reason": "事件窗口无有效数据"}
    if expected is None or len(expected) == 0:
        return {"available": False, "reason": "同相位历史基线样本不足，无法计算贡献度"}
    if wide_event_sums is not None:
        ev_sum = pd.Series(wide_event_sums, dtype=float)
    else:
        tmp = pd.DataFrame({"v": event_values.to_numpy(dtype=float), "d": event_cats.astype(str).to_numpy()})
        ev_sum = tmp.groupby("d")["v"].sum()
    event_cats_original = {str(x) for x in ev_sum.index}
    base_cats_original = {str(x) for x in expected.index}
    union = ev_sum.index.union(expected.index)
    ev_sum = ev_sum.reindex(union).fillna(0.0); base_sum = expected.reindex(union).fillna(0.0)
    ordered = (ev_sum - base_sum).sort_values(ascending=(direction == "low"))
    if direction == "low":
        total_delta = -float(sum(v for v in ordered.to_dict().values() if v < 0))
    else:
        total_delta = float(sum(v for v in ordered.to_dict().values() if v > 0))
    rows = []
    for name, dval in list(ordered.items())[:10]:
        contrib = 0.0
        if total_delta > 0:
            if direction == "low" and dval < 0: contrib = float(-dval / total_delta)
            elif direction == "high" and dval > 0: contrib = float(dval / total_delta)
        rows.append({"name": str(name), "event_value": safe_float(ev_sum.get(name, 0.0)),
                     "baseline_value_scaled": safe_float(base_sum.get(name, 0.0)),
                     "delta": safe_float(dval), "contribution": round(contrib, 4)})
    rows.sort(key=lambda r: r["contribution"] or 0.0, reverse=True)
    top1 = rows[0]["contribution"] if rows else 0.0
    shares = [float(x["contribution"] or 0.0) for x in rows if (x["contribution"] or 0.0) > 0]
    event_cats = event_cats_original
    base_cats = base_cats_original
    return {"available": True, "items": rows[:5], "top1_share": round(float(top1), 4),
            "hhi": round(float(sum(s * s for s in shares)), 4) if shares else 0.0,
            "concentration": "single_dominant" if top1 >= 0.7 else ("dispersed" if shares else "unknown"),
            "event_window_unique_categories": int(len(event_cats)),
            "baseline_unique_categories": int(len(base_cats)),
            "union_categories": int(len(event_cats | base_cats)),
            "n_categories": int(len(event_cats)),
            "n_categories_note": "n_categories=事件窗口实际去重类别数；union_categories=事件窗口与基线类别并集数量；baseline_unique_categories=基线出现的类别数"}


def run_root_cause(input_dir, out_dir, config):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    clean, profile = load_clean(input_dir)
    final = read_json(Path(input_dir) / "events_final.json")
    interval = float(profile.get("interval_seconds") or 0)
    events = final.get("events", [])
    rc_cfg = config.get("root_cause", {}) if isinstance(config.get("root_cause"), dict) else {}
    bp = int(rc_cfg.get("baseline_buffer_points", 2)); min_phase = int(rc_cfg.get("min_phase_samples", 3))
    min_base = int(rc_cfg.get("min_baseline_points", 10))
    phase_def = str(rc_cfg.get("phase_definition", "weekend_time_of_day -> time_of_day -> global_median"))
    windows = []
    for bucket in ("events", "filtered_out", "business_peaks", "data_gaps"):
        for o in (events if bucket == "events" else final.get(bucket, [])):
            if o.get("start_time") and o.get("end_time"):
                windows.append((pd.Timestamp(o["start_time"]), pd.Timestamp(o["end_time"])))
    ts = pd.to_datetime(clean["timestamp"]); n = len(clean)
    exclude = np.zeros(n, dtype=bool); buf_sec = max(interval, 1.0) * bp
    for ws, we in windows:
        idx = np.where(((ts >= ws) & (ts <= we)).to_numpy())[0]
        if len(idx):
            exclude[max(0, int(idx[0]) - bp):min(n - 1, int(idx[-1]) + bp) + 1] = True
        else:
            b = pd.Timedelta(seconds=buf_sec); exclude |= ((ts >= ws - b) & (ts <= we + b)).to_numpy()
    base_mask = ~exclude
    tod = ts.dt.strftime("%H:%M") if 0 < interval <= 1800 else ts.dt.strftime("%H")
    p1 = ((ts.dt.weekday >= 5).map({True: "E", False: "W"}) + " " + tod).to_numpy(); p2 = tod.to_numpy()
    result = {
        "dataset_id": profile.get("dataset_id"), "generated_at": now_iso(),
        "baseline_method": {"name": "per_sample_same_phase_historical_median", "phase_definition": phase_def,
                            "buffer_points": bp, "buffer_seconds": buf_sec, "min_phase_samples": min_phase,
                            "min_baseline_points": min_base, "excluded_anomaly_windows": len(windows),
                            "excluded_points": int(exclude.sum()), "available_baseline_points": int(base_mask.sum()),
                            "fallback_strategy": "同相位样本不足时先用工作日/周末+时段，再用仅时段，最后用全局稳健中位数；样本过少标记低可信性"},
        "field_availability": {"device": profile.get("has_device"), "src_ip": profile.get("has_src_ip"),
                               "dst_ip": profile.get("has_dst_ip"), "protocol": profile.get("has_protocol"),
                               "connections": profile.get("has_connections"), "capacity": profile.get("has_capacity")},
        "events": {},
        "summary": {"events_analyzed": 0, "events_with_dimension_analysis": 0,
                    "baseline_credibility_counts": {"high": 0, "medium": 0, "low": 0}},
    }
    fm = profile.get("field_mapping", {})
    wide_cols = [c for c in (fm.get("device_columns") or []) if c in clean.columns]
    engines, vals_cache = {}, {}

    def get_engine(key, values):
        if key not in engines:
            engines[key] = _PhaseBaseline(clean, values, p1, p2, base_mask, buffer_points=bp,
                                          min_phase_samples=min_phase, min_baseline_points=min_base,
                                          phase_definition=phase_def, excluded_points=int(exclude.sum()),
                                          excluded_windows=len(windows))
        return engines[key]

    for ev in events:
        metric = ev["metric"]; start = pd.Timestamp(ev["start_time"]); end = pd.Timestamp(ev["end_time"])
        emask = ((ts >= start) & (ts <= end)).to_numpy()
        if metric not in vals_cache: vals_cache[metric] = _analyzed_values(clean, profile, metric)
        mv = vals_cache[metric]; engine = get_engine(metric, mv)
        sem = profile.get("metric_semantics", {}).get(metric, {})
        direction = "low" if (ev.get("observed_peak") is not None and ev.get("baseline_value") is not None and float(ev["observed_peak"]) < float(ev["baseline_value"])) else "high"
        eidx = np.where(emask & mv.notna().to_numpy())[0].tolist()
        ev_vals = mv.to_numpy(dtype=float)[eidx] if eidx else np.array([])
        esum, bmeta = engine.total(eidx)
        ev_sum = float(np.nansum(ev_vals)) if len(ev_vals) else None
        ev_mean = float(np.nanmean(ev_vals)) if len(ev_vals) else None
        bmean = safe_float(esum / len(eidx)) if (esum is not None and eidx) else None
        mean_ratio = safe_float(ev_mean / bmean) if (ev_mean is not None and bmean not in (None, 0)) else None
        peak_ratio = safe_float(ev.get("deviation_ratio"))
        delta_sum = safe_float(ev_sum - esum) if (ev_sum is not None and esum is not None) else None
        total = {"event_sum": safe_float(ev_sum), "baseline_sum_scaled": safe_float(esum), "baseline_sum_expected": safe_float(esum),
                 "event_mean": safe_float(ev_mean), "baseline_mean": bmean,
                 "delta_sum": delta_sum, "cumulative_delta": delta_sum,
                 "ratio": mean_ratio, "mean_baseline_ratio": mean_ratio, "peak_baseline_ratio": peak_ratio,
                 "ratio_definitions": {"mean_baseline_ratio": "事件窗观测均值/基线均值",
                                       "peak_baseline_ratio": "检测事件的观测峰值/基线均值（下降为基线均值/观测谷值）",
                                       "cumulative_delta": "事件窗观测总量-基线期望总量（求和口径）"},
                 "event_points": len(eidx), "baseline_points": engine.base_points,
                 "baseline_source": bmeta["source"], "baseline_credibility": bmeta["credibility"]}
        cred = bmeta["credibility"]
        result["summary"]["baseline_credibility_counts"][cred] = result["summary"]["baseline_credibility_counts"].get(cred, 0) + 1
        facts, infs, hyps, deg = [], [], [], []
        if ev_mean is not None and bmean is not None:
            mr = f"{mean_ratio:.2f}" if mean_ratio is not None else "NA"
            pr = f"{peak_ratio:.2f}" if peak_ratio is not None else "NA"
            cd = f"{delta_sum:.4g}" if delta_sum is not None else "NA"
            facts.append(f"事件窗口 {ev['start_time']} ~ {ev['end_time']} 内 {metric} 均值 {ev_mean:.4g}，逐采样点同相位历史基线均值 {bmean:.4g}（来源：{bmeta['source']}；主相位点 {bmeta['primary_phase_points']}/{bmeta['event_points']}，可用基线样本 {bmeta['baseline_available_points']}，可信性 {cred}）；均值倍数（事件窗均值/基线均值） {mr}；累计增量（事件窗观测总量-基线期望总量） {cd}；峰值/基线均值倍数 {pr}。")
        if sem.get("type") == "cumulative_counter":
            deg.append({"analysis": "dimension_contribution", "reason": "累计计数器不支持按维度重算增量，仅使用差分后的总量"})
        dims = {}
        for key, label in DIMENSIONS:
            col = fm.get(key); use_wide = key == "device" and bool(wide_cols)
            base_meta = {"baseline_method": "per_sample_same_phase_historical_median", "baseline_source": bmeta["source"],
                         "baseline_samples": bmeta["baseline_available_points"], "baseline_credibility": cred}
            if not use_wide and (not col or col not in clean.columns):
                deg.append({"analysis": f"{key}_contribution", "reason": f"数据中未提供{label}字段"})
                dims[key] = {"available": False, "reason": f"未提供{label}字段", **base_meta}; continue
            if sem.get("type") == "cumulative_counter":
                dims[key] = {"available": False, "reason": "累计计数器不支持维度分解", **base_meta}; continue
            if not eidx:
                dims[key] = {"available": False, "reason": "事件窗口无有效数据", **base_meta}; continue
            if use_wide:
                exp = engine.expected_by_category(eidx, None, wide_cols=wide_cols)
                rows = clean.iloc[eidx]
                wsums = {}
                for c in wide_cols:
                    vv = pd.to_numeric(rows[c], errors="coerce")
                    if vv.notna().any(): wsums[_device_name(c)] = float(vv.sum())
                res = _contributions(mv.iloc[eidx], None, exp, direction, wide_event_sums=wsums)
            else:
                exp = engine.expected_by_category(eidx, str(col), None)
                res = _contributions(mv.iloc[eidx], clean[str(col)].iloc[eidx], exp, direction)
            res.update(base_meta); dims[key] = res
            if res.get("available") and res.get("items"):
                top = res["items"][0]
                facts.append(f"{label}维度 Top1 为 {top['name']}，事件窗值 {top['event_value']:.4g}，同相位基线值 {top['baseline_value_scaled']:.4g}，贡献度 {top['contribution']:.2%}；Top1 占比 {res['top1_share']:.2%}。")
                infs.append(f"{label}维度增量集中度为 {'单点主导' if res['concentration'] == 'single_dominant' else '分散'}（Top1={res['top1_share']:.2%}, HHI={res['hhi']:.3f}）。")
                if key == "device":
                    if res["concentration"] == "single_dominant":
                        hyps.append({"hypothesis": f"流量变化主要由单一设备 {top['name']} 贡献，可能与单设备批量传输或异常会话有关。",
                                     "supporting_evidence": f"{label} Top1 占比 {res['top1_share']:.2%}，贡献度 {top['contribution']:.2%}。",
                                     "missing_evidence": "设备角色、业务类型与同期设备日志。",
                                     "suggested_next_steps": "核对该设备的业务归属与事件时段的任务记录。"})
                    else:
                        hyps.append({"hypothesis": "流量变化分散在多个设备，可能是多点共同增长或共用服务/链路变化。",
                                     "supporting_evidence": f"{label} Top1 占比 {res['top1_share']:.2%}，HHI={res['hhi']:.3f}。",
                                     "missing_evidence": "各设备的业务归属与共用服务/链路拓扑。",
                                     "suggested_next_steps": "排查多设备共用的网关/服务。"})
                if key == "src_ip" and res["concentration"] == "single_dominant":
                    hyps.append({"hypothesis": f"源地址集中在 {top['name']}，可能与单一源发起的高流量会话有关。",
                                 "supporting_evidence": f"源地址 Top1 占比 {res['top1_share']:.2%}。",
                                 "missing_evidence": "该地址的会话明细与访问对象。", "suggested_next_steps": "核查该源地址在事件时段的会话与目的分布。"})
                if key == "protocol" and top["contribution"] >= 0.6:
                    hyps.append({"hypothesis": f"协议结构变化：{top['name']} 贡献主要增量，可能与相关业务或会话类型变化有关。",
                                 "supporting_evidence": f"协议 {top['name']} 贡献度 {top['contribution']:.2%}。",
                                 "missing_evidence": "协议对应的应用层业务与会话日志。", "suggested_next_steps": "核查该协议相关业务活动。"})
        conn_out = {"available": False, "reason": "未提供活跃连接数字段"}
        conn_col = fm.get("connections")
        if conn_col and conn_col in clean.columns:
            ck = "__connections__"
            if ck not in vals_cache: vals_cache[ck] = pd.to_numeric(clean[conn_col], errors="coerce").astype(float)
            cv = vals_cache[ck]; ce = get_engine(ck, cv); cidx = np.where(emask & cv.notna().to_numpy())[0].tolist()
            if cidx:
                ec = cv.to_numpy(dtype=float)[cidx]; csum, cmeta = ce.total(cidx)
                cm, cb = float(np.nanmean(ec)), (float(csum / len(cidx)) if csum is not None else None)
                rc = (cm / cb) if cb not in (None, 0) else None
                conn_out = {"available": True, "event_mean": safe_float(cm), "baseline_mean": safe_float(cb), "ratio": safe_float(rc),
                            "baseline_source": cmeta["source"], "baseline_samples": cmeta["baseline_available_points"], "baseline_credibility": cmeta["credibility"]}
                facts.append(f"活跃连接数事件窗均值 {cm:.4g}，同相位历史基线均值 {cb:.4g}，" + (f"倍数 {rc:.2f}（基线可信性 {cmeta['credibility']}）。" if rc is not None else "基线均值为 0。"))
                if rc is not None and rc > 1.5:
                    hyps.append({"hypothesis": "活跃连接数显著上升，流量增长可能与并发会话/连接数增加有关。", "supporting_evidence": f"连接数倍数为 {rc:.2f}。", "missing_evidence": "会话级明细与新建连接速率。", "suggested_next_steps": "核查事件时段的连接建立情况。"})
                elif rc is not None and rc < 1.2 and (total["ratio"] or 1.0) > 1.5:
                    hyps.append({"hypothesis": "连接数未同步增长而流量上升，可能来自单连接吞吐提升或长连接大流量传输。", "supporting_evidence": f"连接数倍数 {rc:.2f}，流量倍数 {total['ratio']:.2f}。", "missing_evidence": "单连接流量分布与传输时长。", "suggested_next_steps": "核查是否存在大文件传输或长连接会话。"})
        if conn_col is None:
            deg.append({"analysis": "active_connections", "reason": "数据中未提供活跃连接数字段"})
        related = []
        for other in events:
            if other is ev or other.get("event_id") == ev.get("event_id"): continue
            s2, e2 = pd.Timestamp(other["start_time"]), pd.Timestamp(other["end_time"])
            gap = (s2 - end).total_seconds()
            if gap < 0: gap = (start - e2).total_seconds()
            if gap <= max(2 * interval, 1.0):
                related.append({"event_id": other["event_id"], "gap_seconds": float(gap)})
        if related:
            facts.append("该事件与以下事件在时间上相邻或重叠：" + "、".join(f"{r['event_id']}（间隔 {r['gap_seconds']:.0f}s）" for r in related))
        result["events"][ev["event_id"]] = {"event_id": ev["event_id"], "metric": metric, "anomaly_type": ev["anomaly_type"],
            "start_time": ev["start_time"], "end_time": ev["end_time"], "total": total, "baseline": bmeta,
            "dimensions": dims, "connections": conn_out, "temporal": {"related_events": related},
            "observed_facts": facts, "statistical_inferences": infs, "hypotheses_to_verify": hyps, "degraded_analyses": deg}
        result["summary"]["events_analyzed"] += 1
        if any(d.get("available") for d in dims.values()): result["summary"]["events_with_dimension_analysis"] += 1
    atomic_write_json(out / "root_cause.json", result)
    return result
