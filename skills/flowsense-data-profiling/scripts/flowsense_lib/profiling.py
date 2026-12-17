"""Stage 1: data ingest, field mapping, metric semantics and quality profiling."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .common import atomic_write_json, now_iso, parse_timestamp, safe_float, sha256_file
from .common import read_json, to_iso

TS_ALIASES = {
    "timestamp", "time", "ts", "datetime", "datetimestamp", "datetime_utc", "date_time",
    "date", "采集时间", "时间戳", "时间", "日期", "采样时间",
}
SRC_IP_ALIASES = {"src_ip", "sourceip", "srcip", "source", "src", "源ip", "源地址", "源ip地址"}
DST_IP_ALIASES = {"dst_ip", "destip", "dstip", "destination", "dest", "dst", "目的ip", "目的地址", "目的ip地址"}
SRC_PORT_ALIASES = {"src_port", "sourceport", "sport", "源端口"}
DST_PORT_ALIASES = {"dst_port", "destport", "dport", "目的端口"}
PROTOCOL_ALIASES = {"protocol", "proto", "协议", "网络协议"}
DEVICE_ALIASES = {"device", "device_id", "deviceid", "host", "hostname", "node", "设备", "设备id", "设备名称", "主机"}
CONN_ALIASES = {"connections", "connection", "conn", "sessions", "session", "flows", "active_conn", "活跃连接", "连接数", "会话数"}
CAPACITY_ALIASES = {"capacity", "link_capacity", "link_capacity_mbps", "bandwidth_capacity", "链路容量", "容量"}
ID_ALIASES = {"id", "row_id", "index", "no", "序号"}


def _norm(name: str) -> str:
    return re.sub(r"[\s_\-\(\)（）\[\]【】]", "", str(name).strip().lower())


def _matches(name: str, aliases: set[str]) -> bool:
    return _norm(name) in {_norm(a) for a in aliases}


def _first_col(columns: list[str], aliases: set[str]) -> str | None:
    for c in columns:
        if _matches(c, aliases):
            return c
    return None


def _find_by_substring(columns: list[str], tokens: tuple[str, ...]) -> str | None:
    for c in columns:
        low = _norm(c)
        if any(t in low for t in tokens):
            return c
    return None


def load_table(path: str | Path) -> pd.DataFrame:
    """Load a CSV or Excel table into a DataFrame."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"输入文件不存在: {p}")
    suffix = p.suffix.lower()
    if suffix in {".xlsx", ".xlsm", ".xls"}:
        return pd.read_excel(p)
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030", "latin-1"):
        try:
            return pd.read_csv(p, encoding=enc)
        except (UnicodeDecodeError, pd.errors.ParserError):
            continue
    return pd.read_csv(p, encoding="utf-8", encoding_errors="replace")


def _parse_ratio(series: pd.Series) -> float:
    parsed = parse_timestamp(series)
    if len(parsed) == 0:
        return 0.0
    return float(parsed.notna().mean())


TS_NAME_TOKENS = ("time", "date", "epoch", "unix", "时间", "日期")
MIN_PLAUSIBLE_YEAR = 1990
MAX_PLAUSIBLE_YEAR = 2100


def _time_like_name(column: str) -> bool:
    low = _norm(column)
    if low in {_norm(a) for a in TS_ALIASES}:
        return True
    # Avoid short token 'ts' substring (e.g. 'packets' ends with 'ts').
    return any(tok in low for tok in TS_NAME_TOKENS if tok != "unix") or low in {"unix", "unixtime", "epochtime", "timestampms", "timestamps", "timestampus", "timestampns"}


def _plausible_parsed_timestamps(parsed: pd.Series) -> tuple[bool, float, int, int]:
    """Check parsed timestamps have a plausible calendar range and high coverage."""
    valid = parsed.dropna()
    if len(valid) == 0:
        return False, 0.0, 0, 0
    years = valid.dt.year
    in_range = ((years >= MIN_PLAUSIBLE_YEAR) & (years <= MAX_PLAUSIBLE_YEAR)).mean()
    return bool(in_range >= 0.99), float(in_range), int(years.min()), int(years.max())


def detect_timestamp_column(df: pd.DataFrame) -> str | None:
    """Pick the most plausible timestamp column.

    Ordinary numeric metric columns (traffic_bytes/packets/etc.) are never
    interpreted as epoch timestamps unless the column name is explicitly
    time-like (timestamp/time/ts/epoch/...). Parsed dates must fall in a
    plausible calendar range (1990-2100). Returns None when no reliable
    timestamp column exists, so profiling can fail clearly instead of
    fabricating a 1970-based time axis.
    """
    best: tuple[float, str] | None = None
    time_aliases = {_norm(a) for a in TS_ALIASES}
    for c in df.columns:
        series = df[c]
        numeric = bool(pd.api.types.is_numeric_dtype(series))
        time_name = _time_like_name(c)
        if numeric and not time_name:
            continue
        parsed = parse_timestamp(series)
        ratio = float(parsed.notna().mean()) if len(parsed) else 0.0
        if ratio < 0.8:
            continue
        ok_range, range_ratio, ymin, ymax = _plausible_parsed_timestamps(parsed)
        if not ok_range:
            continue
        if numeric:
            # Only time-named numeric epoch-like field with plausible magnitude.
            valid_abs = pd.to_numeric(series, errors="coerce").dropna().abs()
            med = float(valid_abs.median()) if len(valid_abs) else 0.0
            if not (1e8 <= med <= 2.5e18):
                continue
        else:
            # Non-time-named string column must look like a date string, not a plain number/id.
            if not time_name:
                txt = series.dropna().astype(str).head(50)
                if not txt.str.contains(r"[-/:年月日]", regex=True).any():
                    continue
        score = ratio + (0.5 if _norm(c) in time_aliases else 0.0)
        score += 0.2 if time_name else 0.0
        if best is None or score > best[0]:
            best = (score, c)
    return best[1] if best else None


def classify_metric(column: str, series: pd.Series) -> dict[str, Any]:
    """Classify the semantic type and unit of a numeric metric column."""
    low = _norm(column)
    valid = series.dropna()
    n = len(valid)
    if n == 0:
        return {"type": "unknown", "unit": "", "note": "列全为空"}

    # Ratio/share columns must be checked before packet/byte token rules
    # (e.g. tcp_udp_ratio_packets contains "packet" but is a [0,1] ratio).
    # Match whole words only: avoid matching "ratio" inside "duration".
    raw_low = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(column)).lower()
    has_ratio_word = bool(re.search(r"(^|[^a-z])ratio([^a-z]|$)", raw_low)) or bool(
        re.search(r"(^|[^a-z])(share|percent|pct)([^a-z]|$)", raw_low))
    has_cn_ratio = any(t in str(column) for t in ("比例", "占比", "使用率"))
    if has_ratio_word or has_cn_ratio:
        vmin = safe_float(valid.min())
        vmax = safe_float(valid.max())
        if vmax is not None and vmax <= 1.05 and (vmin is None or vmin >= -0.05):
            unit = "ratio [0,1]"
        elif vmax is not None and vmax <= 100.5 and (vmin is None or vmin >= -0.5):
            unit = "percent [0,100]"
        else:
            unit = "ratio/proportion"
        return {"type": "ratio", "unit": unit, "note": "比例/占比指标（取值范围 0~1 或 0~100%，不是包数或字节量）",
                "value_min": vmin, "value_max": vmax}

    if any(t in low for t in ("pps", "每秒包")):
        return {"type": "packet_rate", "unit": "pps", "note": "每秒数据包数量"}
    if any(t in low for t in ("pkts", "packet", "包数", "报文数")):
        return {"type": "packet_count", "unit": "packets/interval", "note": "采样区间内的数据包数量"}
    if any(t in low for t in ("gbps", "gbps")):
        return {"type": "rate", "unit": "Gbps", "note": "瞬时速率（Gbps）"}
    if "mbps" in low:
        return {"type": "rate", "unit": "Mbps", "note": "瞬时速率（Mbps）"}
    if "kbps" in low:
        return {"type": "rate", "unit": "Kbps", "note": "瞬时速率（Kbps）"}
    if "bps" in low:
        return {"type": "rate", "unit": "bps", "note": "瞬时速率（bps）"}
    if any(t in low for t in ("速率", "rate")):
        unit = "Mbps" if "mbps" in low else ""
        return {"type": "rate", "unit": unit or "unit-as-given", "note": "速率指标（保持原单位）"}
    if any(t in low for t in ("conn", "session", "活跃连接", "连接数", "会话数", "flows")):
        return {"type": "connection_count", "unit": "count", "note": "活跃连接/会话数量"}

    diffs = valid.diff().dropna()
    mono_ratio = float((diffs >= 0).mean()) if len(diffs) else 0.0
    if n >= 10 and mono_ratio >= 0.95 and valid.median() > 0:
        return {
            "type": "cumulative_counter",
            "unit": "bytes (cumulative)",
            "note": "单调非降，按累计计数器处理（分析时一阶差分）",
            "monotonic_ratio": round(mono_ratio, 4),
        }
    if any(t in low for t in ("bytes", "byte", "octets", "字节", "流量", "volume", "rx", "tx")):
        return {"type": "interval_volume", "unit": "bytes/interval", "note": "采样区间内的流量体积"}
    return {"type": "unknown_numeric", "unit": "unit-as-given", "note": "未识别的数值字段，按原值参与分析"}


def _split_columns(df: pd.DataFrame) -> dict[str, Any]:
    columns = [str(c) for c in df.columns]
    wide_device_cols = [c for c in columns if re.match(r"^device[_-]", str(c), re.IGNORECASE) and not _matches(c, DEVICE_ALIASES)]
    if len(wide_device_cols) < 2:
        wide_device_cols = []
    mapping: dict[str, Any] = {
        "timestamp": detect_timestamp_column(df),
        "device": _first_col(columns, DEVICE_ALIASES),
        "device_columns": wide_device_cols,
        "src_ip": _first_col(columns, SRC_IP_ALIASES),
        "dst_ip": _first_col(columns, DST_IP_ALIASES),
        "src_port": _first_col(columns, SRC_PORT_ALIASES),
        "dst_port": _first_col(columns, DST_PORT_ALIASES),
        "protocol": _first_col(columns, PROTOCOL_ALIASES),
        "connections": _first_col(columns, CONN_ALIASES),
        "capacity": _first_col(columns, CAPACITY_ALIASES),
    }
    if mapping["connections"] is None:
        mapping["connections"] = _find_by_substring(
            [c for c in columns if c != mapping["timestamp"]], ("conn", "session", "连接数", "会话数")
        )
    if mapping["device"] is None and not wide_device_cols:
        mapping["device"] = _find_by_substring([c for c in columns if c != mapping["timestamp"] and c not in wide_device_cols], ("device", "host", "设备"))
    reserved = {v for k, v in mapping.items() if k != "device_columns" and v is not None and k not in {"connections", "capacity"}}
    reserved.update(wide_device_cols)
    metrics: list[str] = []
    for c in columns:
        if c in reserved or _matches(c, ID_ALIASES):
            continue
        if c in {mapping["connections"], mapping["capacity"]}:
            continue
        if c == mapping["timestamp"]:
            continue
        coerced = pd.to_numeric(df[c], errors="coerce")
        if coerced.notna().mean() >= 0.8:
            metrics.append(c)
    return {"field_mapping": mapping, "metric_columns": metrics}


def _gap_list(ts: pd.Series, interval_seconds: float) -> list[dict[str, Any]]:
    if len(ts) < 2:
        return []
    diffs = ts.diff().dt.total_seconds()
    med = float(interval_seconds) if interval_seconds > 0 else float(diffs.median())
    gaps = []
    idx = np.where(diffs.to_numpy() > 1.5 * med)[0]
    for i in idx:
        if i == 0 or i >= len(ts):
            continue
        prev_t = ts.iloc[i - 1]
        cur_t = ts.iloc[i]
        missing_points = max(int(round(diffs.iloc[i] / med)) - 1, 0)
        gaps.append(
            {
                "start": to_iso(prev_t),
                "end": to_iso(cur_t),
                "missing_points": missing_points,
                "duration_seconds": float(diffs.iloc[i] - med),
            }
        )
    return gaps


def profile_data(
    input_path: str | Path,
    out_dir: str | Path,
    dataset_id: str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run data profiling and write ``profile.json`` and ``clean.csv``."""
    p = Path(input_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    raw = load_table(p)
    raw.columns = [str(c) for c in raw.columns]
    rows_raw = int(len(raw))
    issues: list[str] = []

    split = _split_columns(raw)
    fm = split["field_mapping"]
    metric_cols: list[str] = split["metric_columns"]
    if fm["timestamp"] is None:
        raise ValueError("未能识别时间戳列；请确认数据中包含时间列（如 timestamp/time/时间）")

    ts = parse_timestamp(raw[fm["timestamp"]])
    naive_count = int(ts.isna().sum())
    if naive_count:
        issues.append(f"{naive_count} 行时间戳无法解析，已剔除")

    work = raw.copy()
    work["__ts__"] = ts
    work = work[work["__ts__"].notna()].copy()

    metric_semantics: dict[str, Any] = {}
    for c in metric_cols:
        coerced = pd.to_numeric(work[c], errors="coerce")
        non_numeric = int((work[c].notna() & coerced.isna()).sum())
        work[c] = coerced
        info = classify_metric(c, coerced)
        info["non_numeric_values"] = non_numeric
        info["negative_values"] = int((coerced < 0).sum())
        info["missing_values"] = int(coerced.isna().sum())
        metric_semantics[c] = info
        if non_numeric:
            issues.append(f"列 {c} 有 {non_numeric} 个非数值单元格，已置为空值")
        if info["negative_values"]:
            issues.append(f"列 {c} 有 {info['negative_values']} 个负值，请确认口径")

    if "connections" in fm and fm["connections"] not in metric_cols and fm["connections"]:
        conn_col = fm["connections"]
        if conn_col in work.columns:
            coerced = pd.to_numeric(work[conn_col], errors="coerce")
            if coerced.notna().mean() >= 0.8:
                work[conn_col] = coerced
                cinfo = classify_metric(conn_col, coerced)
                cinfo["missing_values"] = int(coerced.isna().sum())
                cinfo["non_numeric_values"] = 0
                cinfo["negative_values"] = int((coerced < 0).sum())
                metric_semantics[conn_col] = cinfo
                metric_cols.append(conn_col)
    if not metric_cols:
        raise ValueError("未发现可分析的数值型流量指标列")

    dup_mask_full = work.duplicated(subset=["__ts__"], keep="first")
    duplicates = int(dup_mask_full.sum())
    if duplicates:
        issues.append(f"{duplicates} 行具有重复时间戳，保留首条")
    work = work[~dup_mask_full].copy()

    work = work.sort_values("__ts__", kind="mergesort").reset_index(drop=True)
    order_violations = 0
    raw_ts_order = parse_timestamp(raw[fm["timestamp"]]).dropna()
    if len(raw_ts_order) >= 2:
        d = raw_ts_order.diff().dropna().dt.total_seconds()
        order_violations = int((d < 0).sum())
        if order_violations:
            issues.append(f"原始数据存在 {order_violations} 处时间乱序，已按时间重排")

    diffs = work["__ts__"].diff().dropna().dt.total_seconds()
    interval_seconds = float(diffs.median()) if len(diffs) else 0.0
    if len(diffs) and (diffs % interval_seconds).abs().max() > 1e-6:
        issues.append("采样间隔不完全均匀，已按中位间隔识别")
    gaps = _gap_list(work["__ts__"], interval_seconds)
    if gaps:
        issues.append(f"发现 {len(gaps)} 处时间缺口，共缺失 {sum(g['missing_points'] for g in gaps)} 个采样点")
    # Non-uniform timestamp diagnostics (small phase drift vs true gaps); analysis aligns within tolerance.
    ts_diffs = work["__ts__"].diff().dropna().dt.total_seconds()
    timestamp_diagnostics = {"interval_seconds": interval_seconds, "irregular_intervals": [],
                             "small_drift_count": 0, "irregular_interval_count": 0, "max_phase_drift_seconds": 0.0}
    if interval_seconds > 0 and len(ts_diffs):
        tol = max(1.0, 0.15 * interval_seconds)
        for pos, dv in enumerate(ts_diffs.to_numpy(), start=1):
            nearest = round(float(dv) / interval_seconds)
            residual = float(dv) - nearest * interval_seconds
            if abs(residual) > max(1e-6, 0.02 * interval_seconds):
                kind = "small_drift" if abs(residual) <= tol else "irregular"
                if kind == "small_drift":
                    timestamp_diagnostics["small_drift_count"] += 1
                else:
                    timestamp_diagnostics["irregular_interval_count"] += 1
                timestamp_diagnostics["max_phase_drift_seconds"] = max(timestamp_diagnostics["max_phase_drift_seconds"], round(abs(residual), 3))
                if len(timestamp_diagnostics["irregular_intervals"]) < 20:
                    idx_cur = int(pos)
                    timestamp_diagnostics["irregular_intervals"].append({
                        "index": idx_cur,
                        "prev_time": to_iso(work["__ts__"].iloc[max(0, idx_cur - 1)]),
                        "current_time": to_iso(work["__ts__"].iloc[idx_cur]) if idx_cur < len(work) else None,
                        "delta_seconds": round(float(dv), 3),
                        "nearest_multiple": int(nearest),
                        "residual_seconds": round(residual, 3),
                        "kind": kind,
                    })

    time_range = {
        "start": to_iso(work["__ts__"].iloc[0]) if len(work) else None,
        "end": to_iso(work["__ts__"].iloc[-1]) if len(work) else None,
        "span_seconds": float((work["__ts__"].iloc[-1] - work["__ts__"].iloc[0]).total_seconds())
        if len(work) > 1
        else 0.0,
    }

    total_cells = max(len(work) * len(metric_cols), 1)
    missing_total = sum(metric_semantics[c].get("missing_values", 0) for c in metric_cols)
    invalid_total = sum(metric_semantics[c].get("non_numeric_values", 0) for c in metric_cols)
    missing_ratio = missing_total / total_cells
    dup_ratio = duplicates / max(rows_raw, 1)
    order_ratio = order_violations / max(rows_raw, 1)
    gap_ratio = (
        sum(g["missing_points"] for g in gaps) / max(len(work) + sum(g["missing_points"] for g in gaps), 1)
        if gaps
        else 0.0
    )
    invalid_ratio = invalid_total / total_cells
    quality_score = float(
        max(0.0, min(1.0, 1.0 - 0.4 * missing_ratio - 0.2 * dup_ratio - 0.1 * order_ratio - 0.2 * gap_ratio - 0.1 * invalid_ratio))
    )
    if quality_score < 0.8:
        issues.append(f"数据质量评分较低（{quality_score:.2f}），结论可靠性下降")

    if dataset_id is None:
        dataset_id = f"{p.stem}_{sha256_file(p)[:8]}"

    clean = pd.DataFrame({"timestamp": work["__ts__"].map(to_iso)})
    for c in work.columns:
        if c in {"__ts__", fm["timestamp"]} and c != "__ts__":
            if c not in metric_cols and c != fm["timestamp"]:
                clean[c] = work[c].astype(str).where(work[c].notna(), "")
            continue
        if c != "__ts__":
            clean[c] = work[c].astype(str).where(work[c].notna(), "") if c not in metric_cols else work[c]
    for c in metric_cols:
        if c not in clean.columns:
            clean[c] = work[c]
    clean_path = out / "clean.csv"
    clean.to_csv(clean_path, index=False, encoding="utf-8-sig")

    profile: dict[str, Any] = {
        "dataset_id": dataset_id,
        "generated_at": now_iso(),
        "file": str(p.resolve()),
        "file_sha256": sha256_file(p),
        "format": p.suffix.lower().lstrip("."),
        "rows_raw": rows_raw,
        "rows_clean": int(len(clean)),
        "columns_original": [str(c) for c in raw.columns],
        "field_mapping": fm,
        "metric_columns": metric_cols,
        "metric_semantics": metric_semantics,
        "time_range": time_range,
        "interval_seconds": interval_seconds,
        "has_capacity": bool(fm.get("capacity")),
        "has_device": bool(fm.get("device") or fm.get("device_columns")),
        "has_src_ip": bool(fm.get("src_ip")),
        "has_dst_ip": bool(fm.get("dst_ip")),
        "has_protocol": bool(fm.get("protocol")),
        "has_connections": bool(fm.get("connections")),
        "quality": {
            "missing": {c: metric_semantics[c]["missing_values"] for c in metric_cols},
            "duplicates": duplicates,
            "time_order_violations": order_violations,
            "gaps": gaps,
            "invalid_values": {"non_numeric": invalid_total},
            "timestamp_diagnostics": timestamp_diagnostics,
            "quality_score": round(quality_score, 4),
            "issues": issues,
        },
        "clean_file": str(clean_path.resolve()),
    }
    atomic_write_json(out / "profile.json", profile)
    return profile


def load_clean(profile_or_dir: str | Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load ``clean.csv`` and ``profile.json`` from a run directory."""
    d = Path(profile_or_dir)
    if d.is_dir():
        profile_path = d / "profile.json"
    else:
        profile_path = d
        d = d.parent
    profile = read_json(profile_path)
    df = pd.read_csv(d / "clean.csv", encoding="utf-8-sig")
    df["timestamp"] = parse_timestamp(df["timestamp"])
    return df, profile


def metric_meta(profile: dict[str, Any], metric: str) -> dict[str, Any]:
    """Return semantics metadata of a metric column."""
    return profile.get("metric_semantics", {}).get(metric, {"type": "unknown_numeric", "unit": ""})


def capacity_info(profile: dict[str, Any], clean: pd.DataFrame) -> float | None:
    """Return the link capacity in Mbps if the user provided it, else None."""
    cap_col = profile.get("field_mapping", {}).get("capacity")
    if not cap_col or cap_col not in clean.columns:
        return None
    vals = pd.to_numeric(clean[cap_col], errors="coerce").dropna()
    if len(vals) == 0:
        return None
    return safe_float(vals.median())
