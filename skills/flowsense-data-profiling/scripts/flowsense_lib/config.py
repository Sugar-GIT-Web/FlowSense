"""Default configuration for FlowSense analysis stages.

All thresholds are configurable: a JSON file passed with ``--config``
overrides any subset of the values below; the effective configuration is
written to ``run_meta.json`` by the orchestrating scripts.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "detection": {
        "rolling_z": {"window": 48, "z": 3.0, "min_periods": 12},
        "mad": {"k": 3.5, "min_periods": 12},
        "seasonal": {"band": 3.5, "min_phase_history": 1},
        "ewma": {"lambda": 0.2, "L": 3.0},
        "cusum": {"k": 0.5, "h": 5.0, "min_run": 3},
        "iforest": {
            "n_trees": 100,
            "sample_size": 256,
            "contamination": 0.005,
            "seed": 42,
        },
        "fixed_threshold": {"upper": None, "lower": None},
        "sustained_min_run": 4,
        "level_shift_min_run": 24,
        "spike_max_run": 3,
        "merge_gap": 1,
        "warmup_points": 12,
        "min_relative_deviation": 0.35,
    },
    "weights": {
        "fixed_threshold": 0.8,
        "rolling_z": 1.0,
        "mad": 1.0,
        "seasonal": 1.2,
        "ewma": 1.0,
        "cusum": 1.0,
        "iforest": 1.0,
    },
    "validation": {
        "min_score": 0.5,
        "high_score": 0.75,
        "sensitivity_factors": [0.8, 1.2],
        "peak_phase_top_quantile": 0.75,
        "short_event_max_points": 6,
        "short_event_min_ratio": 1.6,
        "business_peak_max_ratio": 2.0,
        "business_peak_max_points": 2,
        "business_peak_types": ["spike", "sustained_high", "point_outlier", "periodic_anomaly"],
        "weak_single_point_max_score": 0.75,
        "drop_min_ratio": 1.7,
    },
    "aggregation": {
        "enabled": True, "correlation_threshold": 0.3,
        "require_same_direction": True, "require_temporal_overlap": True,
        "severity_rank": {"high": 3, "medium": 2, "low": 1},
    },
    "root_cause": {
        "baseline_buffer_points": 2, "min_phase_samples": 3, "min_baseline_points": 10,
        "phase_definition": "weekend_time_of_day -> time_of_day -> global_median",
    },
    "budget": {
        "max_tool_calls": 30,
        "max_script_runs": 15,
        "max_retries": 2,
        "max_investigations": 2,
        "max_plan_revisions": 3,
    },
}


def merge_config(overrides: dict[str, Any] | None) -> dict[str, Any]:
    """Recursively merge user overrides into a copy of the defaults."""
    cfg = deepcopy(DEFAULT_CONFIG)
    if not overrides:
        return cfg
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key] = merge_config_inner(cfg[key], value)
        else:
            cfg[key] = value
    return cfg


def merge_config_inner(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Merge nested dict ``extra`` into ``base`` in place and return it."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge_config_inner(base[key], value)
        else:
            base[key] = value
    return base
