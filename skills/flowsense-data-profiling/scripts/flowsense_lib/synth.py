"""Synthetic network traffic dataset generator (12 scenarios, configurable seed)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .common import atomic_write_json, now_iso

SCENARIOS = [
    "s1_normal", "s2_spikes", "s3_drops", "s4_sustained", "s5_periodic", "s6_level_shift",
    "s7_data_quality", "s8_mixed", "s9_business_peak", "s10_sweep", "s11_cumulative", "s12_short",
]
ENTITY_SCENARIOS = ["s13_single_device_spike", "s14_multi_device_growth", "s15_single_device_drop",
                    "s16_protocol_anomaly", "s17_multi_source_mixed", "s18_normal_device_peak"]
SCENARIOS = SCENARIOS + ENTITY_SCENARIOS
DEVICE_SPECS = [("device_core_sw_01", "core_sw_01", "10.0.1.11"), ("device_agg_sw_02", "agg_sw_02", "10.0.1.12"),
                ("device_edge_router_03", "edge_router_03", "10.0.1.13"), ("device_wifi_controller_04", "wifi_controller_04", "10.0.1.14"),
                ("device_nat_gw_05", "nat_gw_05", "10.0.1.15")]
DEVICE_NAMES = [x[1] for x in DEVICE_SPECS]
DEVICE_SRC_IP = {x[1]: x[2] for x in DEVICE_SPECS}
ENTITY_PROTOCOLS = ["HTTPS", "HTTP", "DNS", "QUIC", "SSH"]
ENTITY_PROTO_SHARE = [0.45, 0.20, 0.12, 0.13, 0.10]
PROTO_DST_IP = {"HTTPS": "172.16.0.10", "HTTP": "172.16.0.20", "DNS": "172.16.0.30", "QUIC": "172.16.0.40", "SSH": "172.16.0.50"}
ENTITY_BASE_WEIGHTS = np.array([0.40, 0.25, 0.17, 0.11, 0.07])
SCENARIO_LABELS = {"s13_single_device_spike": "S13 单设备流量突增", "s14_multi_device_growth": "S14 多设备同步流量增长",
                   "s15_single_device_drop": "S15 单设备流量下降", "s16_protocol_anomaly": "S16 特定协议流量异常",
                   "s17_multi_source_mixed": "S17 多源混合异常", "s18_normal_device_peak": "S18 正常设备业务高峰"}


def _base_curve(ts: pd.DatetimeIndex, rng: np.random.Generator, level: float = 1.0e6, noise: float = 0.07,
                amp_day: float = 0.42, amp_week: float = 0.16, amp_hour: float = 0.0) -> np.ndarray:
    hour = ts.hour.to_numpy() + ts.minute.to_numpy() / 60.0
    dow = ts.weekday.to_numpy()
    day = 1.0 + amp_day * np.sin(2 * np.pi * (hour - 8.0) / 24.0)
    week = np.where(dow < 5, 1.0 + amp_week * 0.5, 1.0 - amp_week * 0.5)
    micro = 1.0 + amp_hour * np.sin(2 * np.pi * hour / 1.5 + rng.uniform(0, 2 * np.pi))
    log_noise = rng.normal(0.0, noise, size=len(ts))
    return level * day * week * micro * np.exp(log_noise)


def _make_df(ts: pd.DatetimeIndex, values: np.ndarray, rng: np.random.Generator, with_records: bool = True) -> pd.DataFrame:
    df = pd.DataFrame({"timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"), "traffic_bytes": np.round(values, 2)})
    pkt_size = np.clip(rng.normal(800.0, 40.0, size=len(ts)), 500.0, 1200.0)
    df["packets"] = np.round(values / pkt_size, 0)
    df["connections"] = np.round(np.maximum(5, values / 1.0e6 * rng.uniform(95, 125, size=len(ts))), 0)
    if with_records:
        devices = ["core-sw-01", "agg-sw-02", "edge-router-03", "wifi-controller-04", "nat-gw-05"]
        protos = ["HTTPS", "HTTP", "DNS", "QUIC", "SSH"]
        total = df["traffic_bytes"].to_numpy()
        main_dev = rng.integers(0, 3, size=len(ts))
        shares = np.full((len(ts), len(devices)), 0.0)
        for i in range(len(ts)):
            shares[i, main_dev[i]] = rng.uniform(0.55, 0.75)
            rest = 1.0 - shares[i, main_dev[i]]
            w = rng.dirichlet(np.ones(len(devices) - 1))
            shares[i, np.arange(len(devices)) != main_dev[i]] = rest * w
        for j, d in enumerate(devices):
            df[f"dev_{j}"] = np.round(total * shares[:, j], 2)
        df["src_ip"] = [f"10.0.{int(rng.integers(0, 6))}.{int(rng.integers(2, 60))}" for _ in range(len(ts))]
        df["dst_ip"] = [f"172.16.{int(rng.integers(0, 12))}.{int(rng.integers(2, 200))}" for _ in range(len(ts))]
        pcol = rng.choice(protos, size=len(ts), p=[0.45, 0.2, 0.12, 0.13, 0.10])
        df["protocol"] = pcol
    return df


def _truth_event(ts: pd.DatetimeIndex, i0: int, i1: int, atype: str, metric: str = "traffic_bytes", **extra: Any) -> dict[str, Any]:
    ev = {
        "start_time": ts[i0].isoformat(),
        "end_time": ts[i1].isoformat(),
        "start_index": int(i0),
        "end_index": int(i1),
        "anomaly_type": atype,
        "metric": metric,
    }
    ev.update(extra)
    return ev


def _window(ts: pd.DatetimeIndex, day: int, hour: int, minutes: int) -> tuple[int, int]:
    start = ts[0].normalize() + pd.Timedelta(days=day, hours=hour)
    end = start + pd.Timedelta(minutes=minutes)
    idx = np.where((ts >= start) & (ts <= end))[0]
    if len(idx) == 0:
        return 0, 0
    return int(idx[0]), int(idx[-1])


def _entity_truth(ts, i0, i1, atype, *, direction, factor, source_dimension, source_entity, source_entities, affected_devices, true_contributions, injection=None):
    return _truth_event(ts, i0, i1, atype, metric="traffic_bytes", factor=factor, direction=direction,
                        source_dimension=source_dimension, source_entity=source_entity, source_entities=source_entities,
                        affected_devices=affected_devices, true_contributions=true_contributions,
                        affected_entities=[{"dimension": d, "name": n, "true_contribution": v} for d, mp in true_contributions.items() for n, v in mp.items()],
                        injection=injection or {})


def generate_entity_scenario(scenario, seed, out_dir, days=30, interval_minutes=5):
    """Generate S13-S18 with explicit device/IP/protocol attribution and ground truth."""
    if scenario not in ENTITY_SCENARIOS:
        raise ValueError(f"未知实体场景: {scenario}")
    rng = np.random.default_rng(seed)
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    interval = interval_minutes * 60
    n = int(days * 86400 / interval) + 1
    ts = pd.date_range("2026-03-01 00:00:00", periods=n, freq=pd.Timedelta(minutes=interval_minutes))
    total = _base_curve(ts, rng)
    w = np.exp(rng.normal(0.0, 0.04, size=(n, len(DEVICE_SPECS)))) * ENTITY_BASE_WEIGHTS[None, :]
    w = w / w.sum(axis=1, keepdims=True)
    dev = total[:, None] * w
    proto = rng.choice(ENTITY_PROTOCOLS, size=n, p=ENTITY_PROTO_SHARE).astype(str)
    truth = []; normal_patterns = []
    if scenario == "s13_single_device_spike":
        i0, i1 = _window(ts, 2, 10, 10); dev[i0:i1 + 1, 0] += total[i0:i1 + 1] * 3.0
        truth.append(_entity_truth(ts, i0, i1, "spike", direction="high", factor=2.2, source_dimension="device", source_entity=DEVICE_NAMES[0], source_entities=[{"dimension": "device", "name": DEVICE_NAMES[0]}], affected_devices=[DEVICE_NAMES[0]], true_contributions={"device": {DEVICE_NAMES[0]: 1.0}}, injection={"device_extra_factor": 3.0}))
    elif scenario == "s14_multi_device_growth":
        i0, i1 = _window(ts, 8, 14, 120); extra = total[i0:i1 + 1] * 2.0
        for j, wj in enumerate([0.5, 0.3, 0.2]):
            dev[i0:i1 + 1, j] += extra * wj
        truth.append(_entity_truth(ts, i0, i1, "sustained_high", direction="high", factor=3.0, source_dimension="device", source_entity=DEVICE_NAMES[0], source_entities=[{"dimension": "device", "name": DEVICE_NAMES[j]} for j in range(3)], affected_devices=DEVICE_NAMES[:3], true_contributions={"device": {DEVICE_NAMES[0]: 0.5, DEVICE_NAMES[1]: 0.3, DEVICE_NAMES[2]: 0.2}}, injection={"device_extra_factor": 2.0, "weights": [0.5, 0.3, 0.2]}))
    elif scenario == "s15_single_device_drop":
        i0, i1 = _window(ts, 14, 8, 20); dev[i0:i1 + 1, 0] *= 0.05
        truth.append(_entity_truth(ts, i0, i1, "drop", direction="low", factor=0.05, source_dimension="device", source_entity=DEVICE_NAMES[0], source_entities=[{"dimension": "device", "name": DEVICE_NAMES[0]}], affected_devices=[DEVICE_NAMES[0]], true_contributions={"device": {DEVICE_NAMES[0]: 1.0}}, injection={"device_scale_factor": 0.05}))
    elif scenario == "s16_protocol_anomaly":
        i0, i1 = _window(ts, 11, 9, 10); dev[i0:i1 + 1, :] *= 3.0; proto[i0:i1 + 1] = "QUIC"
        truth.append(_entity_truth(ts, i0, i1, "spike", direction="high", factor=3.0, source_dimension="protocol", source_entity="QUIC", source_entities=[{"dimension": "protocol", "name": "QUIC"}], affected_devices=[], true_contributions={"protocol": {"QUIC": 1.0}}, injection={"protocol_override": "QUIC", "global_scale_factor": 3.0}))
    elif scenario == "s17_multi_source_mixed":
        i0, i1 = _window(ts, 18, 15, 60); extra = total[i0:i1 + 1] * 1.8
        dev[i0:i1 + 1, 0] += extra * 0.6; dev[i0:i1 + 1, 1] += extra * 0.4; proto[i0:i1 + 1] = "DNS"
        truth.append(_entity_truth(ts, i0, i1, "sustained_high", direction="high", factor=2.8, source_dimension="mixed", source_entity=DEVICE_NAMES[0], source_entities=[{"dimension": "device", "name": DEVICE_NAMES[0]}, {"dimension": "device", "name": DEVICE_NAMES[1]}, {"dimension": "protocol", "name": "DNS"}], affected_devices=[DEVICE_NAMES[0], DEVICE_NAMES[1]], true_contributions={"device": {DEVICE_NAMES[0]: 0.6, DEVICE_NAMES[1]: 0.4}, "protocol": {"DNS": 1.0}}, injection={"device_extra_factor": 1.8, "device_weights": [0.6, 0.4], "protocol_override": "DNS"}))
    elif scenario == "s18_normal_device_peak":
        hour = ts.hour.to_numpy(); dow = ts.weekday.to_numpy(); mask = (dow < 5) & (hour >= 14) & (hour < 17)
        dev[mask, 1] *= 1.6
        normal_patterns.append({"dimension": "device", "name": DEVICE_NAMES[1], "pattern": "工作日 14:00-17:00 正常业务高峰", "expected_behavior": "normal_business_peak"})
    dev_cols = {col: np.round(np.maximum(dev[:, j], 0.0), 2) for j, (col, _name, _ip) in enumerate(DEVICE_SPECS)}
    total_out = np.round(sum(v.astype(float) for v in dev_cols.values()), 2)
    pkt_size = np.clip(rng.normal(800.0, 40.0, size=n), 500.0, 1200.0)
    packets = np.round(total_out / pkt_size, 0)
    connections = np.round(np.maximum(5, total_out / 1.0e6 * rng.uniform(95, 125, size=n)), 0)
    primary_idx = np.argmax(np.column_stack([dev_cols[c] for c in dev_cols]), axis=1)
    src_ip = [DEVICE_SRC_IP[DEVICE_NAMES[int(i)]] for i in primary_idx]
    dst_ip = [PROTO_DST_IP.get(p, "172.16.0.99") for p in proto]
    df = pd.DataFrame({"timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"), "traffic_bytes": total_out, "packets": packets, "connections": connections})
    for col, _name, _ip in DEVICE_SPECS:
        df[col] = dev_cols[col]
    df["src_ip"] = src_ip; df["dst_ip"] = dst_ip; df["protocol"] = proto
    df.to_csv(out / "data.csv", index=False, encoding="utf-8-sig")
    truth_doc = {"scenario": scenario, "scenario_label": SCENARIO_LABELS.get(scenario, scenario), "schema_version": 2, "seed": seed, "interval_seconds": interval, "points": n, "total_points": n, "generated_at": now_iso(), "csv": "data.csv", "entities": {"devices": DEVICE_NAMES, "device_columns": {col: name for col, name, _ip in DEVICE_SPECS}, "device_src_ips": {name: ip for _col, name, ip in DEVICE_SPECS}, "protocols": ENTITY_PROTOCOLS}, "events": truth, "normal_patterns": normal_patterns, "total_consistency": {"rule": "traffic_bytes == sum(device_* columns)", "max_abs_error": float(np.max(np.abs(total_out - sum(v.astype(float) for v in dev_cols.values())))) if n else 0.0}}
    atomic_write_json(out / "truth.json", truth_doc)
    return truth_doc


def generate(scenario: str, seed: int, out_dir: str | Path, days: int = 30, interval_minutes: int = 5) -> dict[str, Any]:
    """Generate one synthetic scenario directory with data.csv and truth.json."""
    if scenario not in SCENARIOS:
        raise ValueError(f"未知场景: {scenario}")
    if scenario in ENTITY_SCENARIOS:
        return generate_entity_scenario(scenario, seed, out_dir, days=days, interval_minutes=interval_minutes)
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    interval = interval_minutes * 60
    if scenario == "s12_short":
        days = 2
        interval_minutes = 60
        interval = 3600
    n = int(days * 86400 / interval) + 1
    ts = pd.date_range("2026-03-01 00:00:00", periods=n, freq=pd.Timedelta(minutes=interval_minutes))
    values = _base_curve(ts, rng)
    truth: list[dict[str, Any]] = []
    record_mode = scenario not in {"s11_cumulative"}

    if scenario == "s2_spikes":
        for day, hour, minutes, factor in ((3, 9, 10, 5.0), (8, 15, 5, 3.2), (19, 21, 15, 7.5), (25, 11, 10, 4.0)):
            i0, i1 = _window(ts, day, hour, minutes)
            values[i0 : i1 + 1] *= factor
            truth.append(_truth_event(ts, i0, i1, "spike", factor=factor))
    elif scenario == "s3_drops":
        for day, hour, minutes, factor in ((4, 10, 10, 0.1), (12, 3, 15, 0.05), (22, 16, 5, 0.2)):
            i0, i1 = _window(ts, day, hour, minutes)
            values[i0 : i1 + 1] *= factor
            truth.append(_truth_event(ts, i0, i1, "drop", factor=factor))
    elif scenario == "s4_sustained":
        for day, hour, minutes, factor in ((6, 13, 120, 1.8), (17, 9, 180, 2.2), (24, 19, 90, 1.7)):
            i0, i1 = _window(ts, day, hour, minutes)
            values[i0 : i1 + 1] *= factor
            truth.append(_truth_event(ts, i0, i1, "sustained_high", factor=factor))
    elif scenario == "s5_periodic":
        base_day = ts[0].normalize()
        for wk in (2, 3, 4):
            day = wk * 7 + 2
            if day >= days:
                continue
            i0, i1 = _window(ts, day, 10, 60)
            values[i0 : i1 + 1] *= 2.4
            truth.append(_truth_event(ts, i0, i1, "periodic_anomaly", factor=2.4))
    elif scenario == "s6_level_shift":
        i0, i1 = _window(ts, 15, 0, 6 * 1440)
        values[i0 : min(i1 + 1, n)] *= 1.45
        truth.append(_truth_event(ts, i0, min(i1, n - 1), "level_shift", factor=1.45))
    elif scenario == "s7_data_quality":
        i0, i1 = _window(ts, 5, 14, 10)
        values[i0 : i1 + 1] *= 4.5
        truth.append(_truth_event(ts, i0, i1, "spike", factor=4.5))
    elif scenario == "s8_mixed":
        i0, i1 = _window(ts, 2, 10, 10)
        values[i0 : i1 + 1] *= 4.0
        truth.append(_truth_event(ts, i0, i1, "spike", factor=4.0))
        i0, i1 = _window(ts, 7, 2, 15)
        values[i0 : i1 + 1] *= 0.12
        truth.append(_truth_event(ts, i0, i1, "drop", factor=0.12))
        i0, i1 = _window(ts, 13, 12, 120)
        values[i0 : i1 + 1] *= 1.9
        truth.append(_truth_event(ts, i0, i1, "sustained_high", factor=1.9))
        i0, i1 = _window(ts, 20, 8, 10)
        values[i0 : i1 + 1] *= 5.5
        truth.append(_truth_event(ts, i0, i1, "spike", factor=5.5))
        i0, i1 = _window(ts, 26, 0, 3 * 1440)
        values[i0 : min(i1 + 1, n)] *= 1.4
        truth.append(_truth_event(ts, i0, min(i1, n - 1), "level_shift", factor=1.4))
    elif scenario == "s9_business_peak":
        hour = ts.hour.to_numpy()
        dow = ts.weekday.to_numpy()
        mask = (dow < 5) & (hour >= 14) & (hour < 17)
        values[mask] *= 1.35
    elif scenario == "s10_sweep":
        for k, (factor, minutes) in enumerate(((1.6, 10), (2.2, 15), (3.5, 10), (5.0, 30), (2.8, 5))):
            day = 3 + k * 5
            i0, i1 = _window(ts, day, 10, minutes)
            values[i0 : i1 + 1] *= factor
            truth.append(_truth_event(ts, i0, i1, "spike", factor=factor, strength="moderate" if factor < 2.5 else "strong"))
    elif scenario == "s11_cumulative":
        i0, i1 = _window(ts, 9, 11, 15)
        values[i0 : i1 + 1] *= 5.0
        truth.append(_truth_event(ts, i0, i1, "spike", metric="in_octets", factor=5.0))
        cum = np.cumsum(values)
        df = pd.DataFrame({
            "timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"),
            "in_octets": np.round(cum, 0),
            "out_octets": np.round(np.cumsum(values * 0.6), 0),
            "pkts": np.round(values / 800, 0),
        })
        df.to_csv(out / "data.csv", index=False, encoding="utf-8-sig")
        truth_doc = {"scenario": scenario, "seed": seed, "interval_seconds": interval, "points": n,
                     "total_points": n, "generated_at": now_iso(), "events": truth, "csv": "data.csv"}
        atomic_write_json(out / "truth.json", truth_doc)
        return truth_doc
    elif scenario == "s12_short":
        i0, i1 = _window(ts, 1, 10, 120)
        values[i0 : i1 + 1] *= 3.2
        truth.append(_truth_event(ts, i0, i1, "spike", factor=3.2))

    df = _make_df(ts, values, rng, with_records=record_mode)
    if scenario == "s7_data_quality":
        df = df.drop(index=df.index[1200:1212]).reset_index(drop=True)
        dup = df.iloc[2400:2405].copy()
        df = pd.concat([df, dup], ignore_index=True)
        df["traffic_bytes"] = pd.to_numeric(df["traffic_bytes"], errors="coerce")
        df.loc[df.sample(frac=0.002, random_state=seed).index, "traffic_bytes"] = -1
        order = rng.permutation(len(df))
        df = df.iloc[order].reset_index(drop=True)
    df.to_csv(out / "data.csv", index=False, encoding="utf-8-sig")
    truth_doc = {
        "scenario": scenario, "seed": seed, "interval_seconds": interval, "points": n,
        "total_points": n, "generated_at": now_iso(), "events": truth, "csv": "data.csv",
    }
    atomic_write_json(out / "truth.json", truth_doc)
    return truth_doc
