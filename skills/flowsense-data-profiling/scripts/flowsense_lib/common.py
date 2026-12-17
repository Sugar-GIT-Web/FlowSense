"""Shared utilities for FlowSense skill scripts."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import merge_config


def now_iso() -> str:
    """Return the current local time as an ISO string with offset."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def json_default(value: Any) -> Any:
    """Convert numpy / pandas scalar objects to JSON-serialisable values."""
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        f = float(value)
        return None if np.isnan(f) or np.isinf(f) else f
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    return str(value)


def read_json(path: str | Path) -> Any:
    """Read a UTF-8 JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def atomic_write_json(path: str | Path, data: Any) -> Path:
    """Atomically write ``data`` as UTF-8 JSON and return the path."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=json_default)
    os.replace(tmp, p)
    return p


def load_config(config_path: str | None) -> dict[str, Any]:
    """Load configuration overrides from a JSON file if provided."""
    overrides = read_json(config_path) if config_path else None
    return merge_config(overrides)


def sha256_file(path: str | Path) -> str:
    """Return the SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def local_tz() -> Any:
    """Return the local timezone object of the running machine."""
    return datetime.now().astimezone().tzinfo


def parse_timestamp(series: pd.Series) -> pd.Series:
    """Parse timestamp-like values to timezone-aware timestamps.

    Naive timestamps are localised to the local timezone; numeric epochs are
    interpreted as seconds, microseconds or milliseconds based on magnitude.
    """
    if pd.api.types.is_numeric_dtype(series):
        valid = series.dropna().abs()
        med = float(valid.median()) if len(valid) else 0.0
        if med > 1e17:
            unit = "ns"
        elif med > 1e14:
            unit = "us"
        elif med > 1e11:
            unit = "ms"
        else:
            unit = "s"
        return pd.to_datetime(series, unit=unit, utc=True, errors="coerce").dt.tz_convert(
            local_tz()
        )
    text = series.astype("string")
    try:
        out = pd.to_datetime(text, errors="coerce", format="mixed")
    except (ValueError, TypeError):
        out = pd.to_datetime(text, errors="coerce", format="mixed", utc=True)
    if out.isna().all() and len(text.dropna()) > 0:
        try:
            out = pd.to_datetime(text, errors="coerce", dayfirst=True, format="mixed")
        except (ValueError, TypeError):
            pass
    if getattr(out.dt, "tz", None) is None:
        return out.dt.tz_localize(local_tz())
    return out.dt.tz_convert(local_tz())


def to_iso(value: Any) -> str | None:
    """Format a timestamp as ISO-8601 string with timezone offset."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    ts = pd.Timestamp(value)
    if pd.isna(ts):
        return None
    return ts.isoformat()


def safe_float(value: Any) -> float | None:
    """Convert to a finite float or return ``None``."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if np.isnan(f) or np.isinf(f):
        return None
    return f


def clean_array(values: Any) -> list[float | None]:
    """Convert an array to a JSON-friendly list with ``None`` for NaN/inf."""
    arr = np.asarray(values, dtype=float)
    return [None if (np.isnan(v) or np.isinf(v)) else float(v) for v in arr]


def fmt_num(value: Any, nd: int = 2) -> str:
    """Format a number for Markdown tables."""
    f = safe_float(value)
    if f is None:
        return "-"
    if abs(f) >= 1000:
        return f"{f:,.{nd}f}"
    return f"{f:.{min(nd, 4)}f}".rstrip("0").rstrip(".") or "0"
