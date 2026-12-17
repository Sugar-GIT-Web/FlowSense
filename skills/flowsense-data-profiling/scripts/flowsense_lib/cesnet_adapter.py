"""CESNET-TimeSeries24 institution-level real dataset adapter."""
from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .common import atomic_write_json, now_iso, to_iso

LICENSE = "CC BY 4.0"
DOI = "10.5281/zenodo.13382427"
PAPER_DOI = "10.1038/s41597-025-04603-x"
DOWNLOAD_URL = "https://zenodo.org/records/13382427"
CITATION = ("Koumar, J., Hynek, K., Cejka, T. et al. CESNET-TimeSeries24: Time Series Dataset for "
            "Network Traffic Anomaly Detection and Forecasting. Sci Data 12, 338 (2025). "
            "https://doi.org/10.1038/s41597-025-04603-x")
ARCHIVE_MD5 = "ab3e15fb8dc9b7120ddb2318795b6812"
GRAN_INTERVAL = {"10m": 600.0, "1h": 3600.0, "1d": 86400.0}
TIME_FILES = {"10m": "times_10_minutes.csv", "1h": "times_1_hour.csv", "1d": "times_1_day.csv"}
FIELD_DESCRIPTIONS = {
    "n_bytes": "interval byte volume (bytes/interval)",
    "n_packets": "packet count (packets/interval)",
    "n_flows": "IP flow records count (NOT active connections/sessions)",
    "n_dest_ip": "unique destination IP count",
    "n_dest_asn": "unique destination ASN count",
    "n_dest_port": "unique destination port count",
    "tcp_udp_ratio_packets": "TCP packet share in [0,1]",
    "tcp_udp_ratio_bytes": "TCP byte share in [0,1]",
    "dir_ratio_packets": "outbound packet share in [0,1]",
    "dir_ratio_bytes": "outbound byte share in [0,1]",
    "avg_duration": "average IP flow duration",
    "avg_ttl": "average TTL",
}


def load_times(times_tar: str | Path, out_dir: str | Path | None = None) -> dict[str, pd.DataFrame]:
    '''Read official time-index CSV files from times.tar.gz; optionally save extracted copies.'''
    out = Path(out_dir) if out_dir else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    result: dict[str, pd.DataFrame] = {}
    with tarfile.open(str(times_tar), "r:gz") as tf:
        members = {m.name.split("/")[-1]: m for m in tf.getmembers() if m.isfile()}
        for gran, fname in TIME_FILES.items():
            if fname not in members:
                continue
            df = pd.read_csv(io.BytesIO(tf.extractfile(members[fname]).read()))
            if "time" in df.columns:
                dt = pd.to_datetime(df["time"], utc=True, errors="coerce")
                df["time_utc"] = dt.dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")
            result[gran] = df
            if out:
                df.to_csv(out / fname, index=False, encoding="utf-8-sig")
    return result


def list_archive_members(archive: str | Path) -> dict[str, Any]:
    '''Inspect CESNET institutions archive member layout without extracting raw files.'''
    gran_files: dict[str, list[str]] = {"10m": [], "1h": [], "1d": []}
    other = []
    with tarfile.open(str(archive), "r:gz") as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            n = m.name.replace("\\", "/")
            low = n.lower()
            if "identifiers.csv" in low:
                other.append(n)
            elif "/agg_10_minutes/" in low and low.endswith(".csv"):
                gran_files["10m"].append(n)
            elif "/agg_1_hour/" in low and low.endswith(".csv"):
                gran_files["1h"].append(n)
            elif "/agg_1_day/" in low and low.endswith(".csv"):
                gran_files["1d"].append(n)
    return {"10m_count": len(gran_files["10m"]), "1h_count": len(gran_files["1h"]), "1d_count": len(gran_files["1d"]),
            "samples": {k: v[:3] for k, v in gran_files.items()}, "other": other[:10]}


def _find_members(archive: str | Path, gran: str) -> dict[str, tarfile.TarInfo]:
    token = {"10m": "/agg_10_minutes/", "1h": "/agg_1_hour/", "1d": "/agg_1_day/"}[gran]
    out: dict[str, tarfile.TarInfo] = {}
    with tarfile.open(str(archive), "r:gz") as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            n = m.name.replace("\\", "/")
            if token in n.lower() and n.lower().endswith(".csv"):
                stem = Path(n).stem
                out[stem] = m
    return out


def _pick_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    lower = {str(c).lower(): str(c) for c in df.columns}
    for c in candidates:
        if c.lower() in lower:
            return lower[c.lower()]
    return None


def scan_institutions(archive: str | Path, times: dict[str, pd.DataFrame], gran: str = "1h",
                      max_files: int | None = None) -> list[dict[str, Any]]:
    '''Scan every institution CSV of a granularity; collect quality and traffic scale stats.'''
    interval = GRAN_INTERVAL[gran]
    tdf = times[gran][["id_time", "time_utc"]].copy()
    tmap = dict(zip(tdf["id_time"].astype(int), tdf["time_utc"]))
    rows: list[dict[str, Any]] = []
    with tarfile.open(str(archive), "r:gz") as tf:
        members = []
        token = {"10m": "/agg_10_minutes/", "1h": "/agg_1_hour/", "1d": "/agg_1_day/"}[gran]
        for m in tf.getmembers():
            n = m.name.replace("\\", "/")
            if m.isfile() and token in n.lower() and n.lower().endswith(".csv"):
                members.append((Path(n).stem, n, m))
        # Keep archive order (streaming-friendly for gzip tar); do not re-sort by stem.
        if max_files:
            members = members[:max_files]
        for stem, name, m in members:
            try:
                df = pd.read_csv(io.BytesIO(tf.extractfile(m).read()))
            except Exception as exc:  # noqa: BLE001
                rows.append({"institution_id": stem, "error": str(exc)[:120]})
                continue
            cols = [str(c) for c in df.columns]
            id_col = _pick_col(df, ["id_time"])
            bytes_col = _pick_col(df, ["n_bytes", "sum_n_bytes"])
            flows_col = _pick_col(df, ["n_flows", "sum_n_flows", "avg_n_flows"])
            pkts_col = _pick_col(df, ["n_packets", "sum_n_packets"])
            ts = pd.to_datetime(df[id_col].astype(int).map(tmap), utc=True, errors="coerce") if id_col else pd.Series(pd.NaT, index=df.index)
            ts = ts.dropna().sort_values()
            if len(ts) >= 2:
                diffs = ts.diff().dropna().dt.total_seconds()
                span_days = float((ts.iloc[-1] - ts.iloc[0]).total_seconds() / 86400.0)
                max_gap = float(diffs.max())
                expected = int(round(span_days * 86400 / interval)) + 1
                completeness = float(len(ts) / max(expected, 1))
            else:
                span_days = 0.0; max_gap = 0.0; completeness = 0.0
            bvals = pd.to_numeric(df[bytes_col], errors="coerce").dropna() if bytes_col else pd.Series(dtype=float)
            fvals = pd.to_numeric(df[flows_col], errors="coerce").dropna() if flows_col else pd.Series(dtype=float)
            rows.append({
                "institution_id": stem,
                "file": name,
                "rows_raw": int(len(df)),
                "rows_valid_time": int(len(ts)),
                "time_start": ts.iloc[0].isoformat() if len(ts) else None,
                "time_end": ts.iloc[-1].isoformat() if len(ts) else None,
                "span_days": round(span_days, 3),
                "max_gap_seconds": round(max_gap, 1),
                "completeness": round(completeness, 5),
                "missing_ratio": round(max(0.0, 1.0 - completeness), 5),
                "median_bytes": float(bvals.median()) if len(bvals) else None,
                "mean_bytes": float(bvals.mean()) if len(bvals) else None,
                "p95_bytes": float(bvals.quantile(0.95)) if len(bvals) else None,
                "median_flows": float(fvals.median()) if len(fvals) else None,
                "columns": cols,
            })
    return rows


def select_institutions(scan: list[dict[str, Any]], n: int = 5, min_days: float = 30.0,
                        min_completeness: float = 0.98, max_gap_seconds: float = 7200.0,
                        interval_seconds: float = 3600.0,
                        scan_aux_10m: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    '''Deterministic selection by data completeness + traffic scale strata (never by detection results).'''
    max_gap = max(float(max_gap_seconds), 2.0 * interval_seconds)
    aux_map: dict[str, dict[str, Any]] = {}
    if scan_aux_10m:
        aux_map = {str(r.get("institution_id")): r for r in scan_aux_10m if not r.get("error")}

    def _aux_ok(inst: str) -> bool:
        if not scan_aux_10m:
            return True
        a = aux_map.get(inst)
        if not a:
            return False
        return (float(a.get("span_days") or 0) >= min_days
                and float(a.get("completeness") or 0) >= min_completeness
                and float(a.get("max_gap_seconds") or 0) <= max(max_gap_seconds, 2.0 * 600.0))

    eligible = [r for r in scan if not r.get("error") and float(r.get("span_days") or 0) >= min_days
                and float(r.get("completeness") or 0) >= min_completeness
                and float(r.get("max_gap_seconds") or 0) <= max_gap
                and r.get("median_bytes") is not None and np.isfinite(float(r["median_bytes"]))
                and _aux_ok(str(r.get("institution_id")))]
    eligible.sort(key=lambda r: (float(r["median_bytes"]), str(r["institution_id"])))
    rule = {
        "min_days": min_days, "min_completeness": min_completeness, "max_gap_seconds": max_gap,
        "traffic_scale_metric": "median n_bytes per interval from 1h scan",
        "strata": f"{n} equal-count quantile strata of eligible institutions sorted by median_bytes; pick institution closest to stratum median (log scale), tie-break institution_id",
        "dual_granularity_required": bool(scan_aux_10m),
        "aux_granularity_rule": ("both 1h and 10m scans must satisfy span>=min_days, completeness>=min_completeness, "
                                 "max_gap<=max_gap_seconds; 10m aux scan used for eligibility only, 1h median_bytes used for strata")
        if scan_aux_10m else None,
        "selection_inputs_exclude_detection_results": True,
    }
    if not eligible:
        return {"rule": rule, "eligible_count": 0, "selected": [], "candidate_table": []}
    selected: list[dict[str, Any]] = []
    used: set[str] = set()
    # equal-count strata via rank
    e = len(eligible)
    for k in range(n):
        lo = int(round(k * e / n)); hi = int(round((k + 1) * e / n))
        group = eligible[lo:hi] if hi > lo else []
        if not group:
            continue
        vals = np.log10([max(float(x["median_bytes"]), 1.0) for x in group])
        med = float(np.median(vals))
        best = min(group, key=lambda r: (abs(float(np.log10(max(float(r["median_bytes"]), 1.0))) - med), str(r["institution_id"])))
        if str(best["institution_id"]) in used:
            continue
        used.add(str(best["institution_id"]))
        item = dict(best)
        item["stratum"] = k + 1
        item["stratum_size"] = len(group)
        item["stratum_median_bytes"] = float(10 ** med)
        selected.append(item)
    for r in eligible:
        if len(selected) >= n:
            break
        if str(r["institution_id"]) not in used:
            item = dict(r); item["stratum"] = "fill"; item["stratum_size"] = 0; item["stratum_median_bytes"] = None
            selected.append(item); used.add(str(r["institution_id"]))
    return {"rule": rule, "eligible_count": e, "scan_total": len(scan), "selected": selected,
            "candidate_table": [{k: r.get(k) for k in ("institution_id", "span_days", "completeness", "max_gap_seconds", "median_bytes", "mean_bytes", "median_flows")} for r in eligible[:200]]}


_CANON = {
    "n_bytes": ("traffic_bytes", "bytes/interval"),
    "n_packets": ("packets", "packets/interval"),
    "n_flows": ("flow_records", "IP flow records/interval (NOT active connections)"),
    "sum_n_bytes": ("traffic_bytes_sum", "sum bytes/interval"),
    "sum_n_packets": ("packets_sum", "sum packets/interval"),
    "sum_n_flows": ("flow_records_sum", "sum IP flow records (NOT connections)"),
    "avg_n_bytes": ("traffic_bytes_avg", "avg bytes per sub-interval"),
    "avg_n_packets": ("packets_avg", "avg packets per sub-interval"),
    "avg_n_flows": ("flow_records_avg", "avg IP flow records (NOT connections)"),
    "std_n_flows": ("flow_records_std", "std IP flow records"),
    "n_dest_ip": ("dest_ip_count", "unique destination IP count"),
    "n_dest_asn": ("dest_asn_count", "unique destination ASN count"),
    "n_dest_port": ("dest_port_count", "unique destination port count"),
    "sum_n_dest_ip": ("dest_ip_sum", "sum unique destination IP count"),
    "avg_n_dest_ip": ("dest_ip_avg", "avg unique destination IP count"),
    "average_n_dest_ip": ("dest_ip_avg", "average unique destination IP count"),
    "std_n_dest_ip": ("dest_ip_std", "std unique destination IP count"),
    "sum_n_dest_asn": ("dest_asn_sum", "sum unique destination ASN count"),
    "avg_n_dest_asn": ("dest_asn_avg", "avg unique destination ASN count"),
    "average_n_dest_asn": ("dest_asn_avg", "average unique destination ASN count"),
    "std_n_dest_asn": ("dest_asn_std", "std unique destination ASN count"),
    "sum_n_dest_port": ("dest_port_sum", "sum unique destination port count"),
    "sum_n_dest_ports": ("dest_port_sum", "sum unique destination port count"),
    "average_n_dest_ports": ("dest_port_avg", "average unique destination port count"),
    "std_n_dest_ports": ("dest_port_std", "std unique destination port count"),
    "avg_n_dest_port": ("dest_port_avg", "avg unique destination port count"),
    "std_n_dest_port": ("dest_port_std", "std unique destination port count"),
    "tcp_udp_ratio_packets": ("tcp_udp_ratio_packets", "TCP packet ratio [0,1]"),
    "tcp_udp_ratio_bytes": ("tcp_udp_ratio_bytes", "TCP byte ratio [0,1]"),
    "dir_ratio_packets": ("dir_ratio_packets", "outbound packet ratio [0,1]"),
    "dir_ratio_bytes": ("dir_ratio_bytes", "outbound byte ratio [0,1]"),
    "avg_duration": ("avg_flow_duration", "average IP flow duration"),
    "avg_ttl": ("avg_ttl", "average TTL"),
}
_RATIO_COLS = {"tcp_udp_ratio_packets", "tcp_udp_ratio_bytes", "dir_ratio_packets", "dir_ratio_bytes"}
_COUNT_COLS = {"traffic_bytes", "packets", "flow_records", "traffic_bytes_sum", "packets_sum", "flow_records_sum",
               "traffic_bytes_avg", "packets_avg", "flow_records_avg", "flow_records_std",
               "dest_ip_count", "dest_asn_count", "dest_port_count", "dest_ip_sum", "dest_asn_sum", "dest_port_sum",
               "dest_ip_avg", "dest_asn_avg", "dest_port_avg", "dest_ip_std", "dest_asn_std", "dest_port_std",
               "avg_flow_duration", "avg_ttl"}


def convert_institution_csv(raw_df: pd.DataFrame, times_df: pd.DataFrame, *, institution_id: str,
                            granularity: str, days: float = 30.0, window_start: str | None = None,
                            extra_meta: dict[str, Any] | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    '''Standardize one CESNET institution CSV (10-minute or 1-hour) for FlowSense.'''
    interval = GRAN_INTERVAL[granularity]
    df = raw_df.copy()
    df.columns = [str(c) for c in df.columns]
    id_col = _pick_col(df, ["id_time"])
    time_map = {}
    if "id_time" in times_df.columns and "time_utc" in times_df.columns:
        time_map = dict(zip(times_df["id_time"].astype(int), times_df["time_utc"]))
    if id_col:
        ts = pd.to_datetime(df[id_col].astype(int).map(time_map), utc=True, errors="coerce")
    elif "time" in df.columns:
        ts = pd.to_datetime(df["time"], utc=True, errors="coerce")
    else:
        raise ValueError("CESNET CSV缺少 id_time/time 字段")
    work = pd.DataFrame({"timestamp": ts})
    col_map: dict[str, str] = {}
    semantics: dict[str, str] = {}
    for orig in df.columns:
        key = str(orig).strip()
        low = key.lower()
        if low in ("id_time", "time"):
            continue
        canon, desc = _CANON.get(low, (re.sub(r"[^0-9a-zA-Z_]+", "_", low), "original CESNET metric"))
        # Never let flow-count columns be named like connections/sessions.
        if "flows" in canon or "flow" in canon and canon not in ("flow_records", "flow_records_sum", "flow_records_avg", "flow_records_std", "avg_flow_duration"):
            canon = canon.replace("flows", "flow_records")
        if canon in work.columns:
            canon = f"{canon}_{len(work.columns)}"
        work[canon] = pd.to_numeric(df[key], errors="coerce")
        col_map[orig] = canon
        semantics[canon] = desc
    rows_raw = int(len(work))
    dropped_invalid_time = int(work["timestamp"].isna().sum())
    work = work[work["timestamp"].notna()].copy()
    work = work.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    dup_mask = work["timestamp"].duplicated(keep="first")
    duplicates_removed = int(dup_mask.sum())
    work = work[~dup_mask].reset_index(drop=True)
    negative_replaced: dict[str, int] = {}
    ratio_invalid: dict[str, int] = {}
    missing_counts: dict[str, int] = {}
    for c in list(work.columns):
        if c == "timestamp":
            continue
        s = pd.to_numeric(work[c], errors="coerce")
        neg = int((s < 0).sum())
        if neg:
            negative_replaced[c] = neg
            s = s.mask(s < 0, np.nan)
        if c in _RATIO_COLS:
            bad = int(((s < 0) | (s > 1)).sum())
            if bad:
                ratio_invalid[c] = bad
                s = s.mask((s < 0) | (s > 1), np.nan)
        work[c] = s
        missing_counts[c] = int(s.isna().sum())
    # Choose first deterministic >=days contiguous window with acceptable gaps.
    min_ts = work["timestamp"].iloc[0] if len(work) else None
    selected_start = pd.Timestamp(window_start, tz="UTC") if window_start else (min_ts.floor("D") if min_ts is not None else None)
    best_window = None
    if selected_start is not None and len(work):
        max_start = work["timestamp"].iloc[-1] - pd.Timedelta(days=days)
        cand = selected_start
        for _ in range(400):
            if cand > max_start:
                break
            seg = work[(work["timestamp"] >= cand) & (work["timestamp"] <= cand + pd.Timedelta(days=days))].copy()
            if len(seg) >= 2:
                diffs = seg["timestamp"].diff().dropna().dt.total_seconds()
                expected = int(round(days * 86400 / interval)) + 1
                if float(diffs.max()) <= max(2.0 * interval, 2 * interval * 1.5) and len(seg) >= int(expected * 0.98):
                    best_window = (cand, cand + pd.Timedelta(days=days), seg)
                    break
            cand = cand + pd.Timedelta(days=1)
        if best_window is None:
            end = selected_start + pd.Timedelta(days=days)
            seg = work[(work["timestamp"] >= selected_start) & (work["timestamp"] <= end)].copy()
            best_window = (selected_start, end, seg)
    if best_window is None:
        out = work.copy()
        win_start = win_end = None
    else:
        win_start, win_end, out = best_window
    out.insert(1, "institution_id", f"INST_{institution_id}")
    # ensure no columns accidentally classified as connection counts by FlowSense
    out = out.reset_index(drop=True)
    if len(out) >= 2:
        diffs = out["timestamp"].diff().dropna().dt.total_seconds()
        interval_actual = float(diffs.median())
        gaps = int((diffs > 1.5 * interval_actual).sum())
        max_gap = float(diffs.max())
    else:
        interval_actual = interval; gaps = 0; max_gap = 0.0
    meta = {
        "dataset_id": f"cesnet_{institution_id}_{granularity}_{(win_start.strftime('%Y%m%d') if win_start is not None else 'unknown')}",
        "source_dataset": "CESNET-TimeSeries24",
        "source_level": "institutions",
        "institution_id": str(institution_id),
        "institution_id_column_value": f"INST_{institution_id}",
        "granularity": granularity,
        "interval_seconds": interval,
        "source_timezone": "UTC (official times_* CSV converted to UTC ISO)",
        "unit_formulas": {"traffic_bytes": "Bytes per aggregation interval", "mbps": f"traffic_bytes * 8 / {interval:g} / 1e6",
                          "pps": f"packets / {interval:g}", "flow_records": "IP flow records per interval (NOT active connections)"},
        "field_mapping": col_map,
        "field_semantics": semantics,
        "license": LICENSE, "doi": DOI, "paper_doi": PAPER_DOI, "citation": CITATION,
        "download_url": DOWNLOAD_URL, "archive_md5_expected": ARCHIVE_MD5,
        "source_member": (extra_meta or {}).get("source_member"),
        "window_start": win_start.isoformat() if win_start is not None else None,
        "window_end": win_end.isoformat() if win_end is not None else None,
        "time_range": {"start": out["timestamp"].iloc[0].isoformat() if len(out) else None,
                       "end": out["timestamp"].iloc[-1].isoformat() if len(out) else None},
        "rows_raw": rows_raw, "rows_out": int(len(out)),
        "preprocessing": {
            "dropped_invalid_time": dropped_invalid_time,
            "duplicates_removed": duplicates_removed,
            "negative_values_replaced_nan": negative_replaced,
            "ratio_out_of_range_replaced_nan": ratio_invalid,
            "missing_counts": missing_counts,
            "gaps_count": int(gaps),
            "max_gap_seconds": round(float(max_gap), 1),
            "actual_median_interval_seconds": interval_actual,
            "missing_values_filled": False,
            "notes": "原始缺失值保留为空值（不虚构填充）；时间缺口由 FlowSense profile 质量检查单列；负值与越界比例置为空并记录。",
        },
        "selection": (extra_meta or {}).get("selection"),
        "generated_at": now_iso(),
    }
    return out, meta


def export_selected_datasets(archive: str | Path, times: dict[str, pd.DataFrame], selection: dict[str, Any],
                             out_root: str | Path, granularities: list[str] | None = None, days: float = 30.0,
                             window_start: str | None = None) -> dict[str, Any]:
    '''Convert selected institutions at requested granularities; writes CSV + metadata.json + manifest.'''
    out_root = Path(out_root); out_root.mkdir(parents=True, exist_ok=True)
    granularities = granularities or ["10m", "1h"]
    selected = selection.get("selected", [])
    archive_hash = hashlib.sha256(Path(archive).read_bytes()).hexdigest() if False else None
    outputs = []
    wanted: dict[tuple[str, str], dict[str, Any]] = {}
    for item in selected:
        inst = str(item["institution_id"])
        for gran in granularities:
            wanted[(gran, inst)] = item
    found: set[tuple[str, str]] = set()
    token_map = {"10m": "/agg_10_minutes/", "1h": "/agg_1_hour/", "1d": "/agg_1_day/"}
    with tarfile.open(str(archive), "r:gz") as tf:
        # Single streaming pass over the gzip tar; only selected members are read.
        for member in tf.getmembers():
            name = member.name.replace("\\", "/")
            if not member.isfile() or not name.lower().endswith(".csv"):
                continue
            low = name.lower()
            gran = next((g for g, tok in token_map.items() if tok in low and g in granularities), None)
            if gran is None:
                continue
            stem = Path(name).stem
            key = (gran, stem)
            if key not in wanted or key in found:
                continue
            found.add(key)
            item = wanted[key]
            raw = pd.read_csv(io.BytesIO(tf.extractfile(member).read()))
            out_df, meta = convert_institution_csv(raw, times[gran], institution_id=stem, granularity=gran, days=days,
                                                   window_start=window_start,
                                                   extra_meta={"source_member": name, "selection": item})
            ds_dir = out_root / meta["dataset_id"]
            ds_dir.mkdir(parents=True, exist_ok=True)
            csv_path = ds_dir / "data.csv"
            out_df.to_csv(csv_path, index=False, encoding="utf-8-sig")
            meta["csv"] = str(csv_path.resolve())
            meta["csv_sha256"] = hashlib.sha256(csv_path.read_bytes()).hexdigest()
            meta["archive_path"] = str(Path(archive).resolve())
            atomic_write_json(ds_dir / "metadata.json", meta)
            outputs.append({"dataset_id": meta["dataset_id"], "institution_id": stem, "granularity": gran,
                            "dir": str(ds_dir.resolve()), "rows": meta["rows_out"],
                            "window_start": meta["window_start"], "window_end": meta["window_end"],
                            "interval_seconds": meta["interval_seconds"], "gaps_count": meta["preprocessing"]["gaps_count"],
                            "missing_total": int(sum(meta["preprocessing"]["missing_counts"].values()))})
    for (gran, inst), item in wanted.items():
        if (gran, inst) not in found:
            outputs.append({"institution_id": inst, "granularity": gran, "error": "member not found"})
    manifest = {"generated_at": now_iso(), "dataset": "CESNET-TimeSeries24", "level": "institutions",
                "license": LICENSE, "doi": DOI, "paper_doi": PAPER_DOI, "citation": CITATION, "download_url": DOWNLOAD_URL,
                "archive_md5_expected": ARCHIVE_MD5, "selection_rule": selection.get("rule"),
                "selected_institutions": [{k: it.get(k) for k in ("institution_id", "stratum", "median_bytes", "mean_bytes", "median_flows", "span_days", "completeness")} for it in selected],
                "datasets": outputs}
    atomic_write_json(out_root / "manifest.json", manifest)
    return manifest
