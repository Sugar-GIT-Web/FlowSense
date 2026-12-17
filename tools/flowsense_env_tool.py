"""FlowSense environment check tool (portable, no hard-coded local paths)."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

_PY_NAMES = {"python", "python3", "python.exe", "python3.exe"}
_PROBE_CODE = r"""
import importlib.util, json, platform, sys
pkgs = ["numpy","pandas","matplotlib","openpyxl","xlsxwriter","scipy","sklearn","statsmodels","plotly","pyarrow","ruptures"]
print(json.dumps({"executable": sys.executable, "version": platform.python_version(),
 "packages": {m: importlib.util.find_spec(m) is not None for m in pkgs}}, ensure_ascii=True))
"""
_CACHE: dict[str, dict[str, Any]] = {}


def _norm(p): return os.path.normcase(os.path.realpath(str(p)))


def _candidates(explicit=None):
    out, seen = [], set()
    def add(c):
        if not c: return
        try: p = Path(str(c)).expanduser()
        except OSError: return
        if not p.is_file() or p.name.lower() not in _PY_NAMES: return
        k = _norm(p)
        if k not in seen: seen.add(k); out.append(str(p.resolve()))
    add(os.environ.get("FLOWSENSE_PYTHON")); add(explicit)
    for env_key, sub in (("CONDA_PREFIX", ("Scripts/python.exe" if os.name == "nt" else "bin/python")),
                         ("VIRTUAL_ENV", ("Scripts/python.exe" if os.name == "nt" else "bin/python"))):
        if os.environ.get(env_key): add(Path(os.environ[env_key]) / sub)
    add(sys.executable)
    for n in ("python", "python3"): add(shutil.which(n))
    return out


def _probe(path, timeout=15):
    key = _norm(path)
    if key in _CACHE: return dict(_CACHE[key])
    res = {"path": path, "exists": Path(path).is_file(), "ok": False, "error": None,
           "packages": {}, "core_ready": False, "visualization_ready": False}
    if res["exists"]:
        try:
            env = dict(os.environ); env.setdefault("PYTHONIOENCODING", "utf-8"); env.setdefault("PYTHONUTF8", "1")
            p = subprocess.run([path, "-c", _PROBE_CODE], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, env=env)
            if p.returncode == 0 and p.stdout.strip():
                d = json.loads(p.stdout.strip().splitlines()[-1])
                res.update({"ok": True, "executable": d.get("executable", path), "version": d.get("version"),
                            "packages": d.get("packages", {})})
                pk = res["packages"]
                res["core_ready"] = bool(pk.get("numpy") and pk.get("pandas"))
                res["visualization_ready"] = bool(pk.get("matplotlib"))
            else:
                res["error"] = (p.stderr or p.stdout or "probe failed").strip()[-200:]
        except Exception as exc:
            res["error"] = str(exc)[:200]
    _CACHE[key] = dict(res); return dict(res)


def _roots(inputs, kwargs):
    roots = []
    for part in os.environ.get("FLOWSENSE_WORKSPACE", "").split(os.pathsep):
        if part.strip(): roots.append(Path(part.strip()))
    for k in ("workspace", "workspace_dir", "work_dir"):
        if kwargs.get(k): roots.append(Path(str(kwargs[k])))
    if inputs.get("workspace"): roots.append(Path(str(inputs["workspace"])))
    s = kwargs.get("session")
    if s is not None:
        for n in ("get_workspace", "get_workspace_dir"):
            fn = getattr(s, n, None)
            if callable(fn):
                try: ws = fn()
                except Exception: ws = None
                if ws: roots.append(Path(str(ws)))
    if not roots: roots.append(Path.home())
    out = []
    for r in roots:
        try:
            p = r.expanduser().resolve()
            if p not in out: out.append(p)
        except OSError: pass
    return out


def _inside(path, roots):
    try: p = Path(str(path)).expanduser().resolve()
    except OSError: return False
    for r in roots:
        try: p.relative_to(r); return True
        except ValueError: continue
    return False


def _fonts():
    try:
        from matplotlib import font_manager
        names = {f.name for f in font_manager.fontManager.ttflist}
        c = [x for x in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC") if x in names]
        return {"available": bool(c), "cjk_fonts": c}
    except Exception as exc:
        return {"available": False, "error": str(exc)[:120]}


class FlowSenseEnv(Tool):
    """Checks Python dependencies, fonts and available FlowSense algorithms."""
    def __init__(self):
        super().__init__(ToolCard(
            id="flowsense_env", name="flowsense_env",
            description="检查 FlowSense 分析所需的 Python 依赖、中文字体与各检测算法可用性，可选写入 env_check.json。",
            input_params={"type": "object", "properties": {
                "out_dir": {"type": "string", "description": "可选：写入 env_check.json 的工作区目录"},
                "python": {"type": "string", "description": "可选：额外探测的 Python 解释器路径"}}, "required": []}))

    async def invoke(self, inputs, **kwargs):
        try:
            inputs = inputs or {}; kwargs = kwargs or {}
            cands = _candidates(inputs.get("python")) or [sys.executable]
            details, seen = [], set()
            for c in cands:
                k = _norm(c)
                if k not in seen:
                    seen.add(k); details.append(_probe(c))
            details.sort(key=lambda d: 0 if d.get("core_ready") and d.get("visualization_ready") else (1 if d.get("core_ready") else (2 if d.get("ok") else 3)))
            rec = next((d for d in details if d.get("core_ready")), details[0] if details else {"path": sys.executable, "ok": False, "packages": {}, "version": platform.python_version()})
            pk = rec.get("packages", {}) or {}
            core = bool(pk.get("numpy") and pk.get("pandas"))
            algos = {
                "fixed_threshold": {"available": True, "requires": []},
                **{a: {"available": core, "requires": ["numpy", "pandas"]} for a in ("rolling_z", "mad", "seasonal", "ewma", "cusum")},
                "iforest": {"available": core, "requires": ["numpy", "pandas"], "implementation": "builtin_deterministic"},
                "stl_decomposition": {"available": bool(pk.get("statsmodels")), "requires": ["statsmodels"], "optional": True},
                "lof": {"available": bool(pk.get("sklearn")), "requires": ["sklearn"], "optional": True},
                "pelt_changepoint": {"available": bool(pk.get("ruptures")), "requires": ["ruptures"], "optional": True},
            }
            missing_core = [m for m in ("numpy", "pandas") if not pk.get(m)]
            missing_png = [] if pk.get("matplotlib") else ["matplotlib"]
            paths = [d["path"] for d in details if d.get("core_ready") and d.get("visualization_ready")]
            paths += [d["path"] for d in details if d.get("core_ready") and d["path"] not in paths]
            paths += [d["path"] for d in details if d.get("ok") and d["path"] not in paths]
            result = {
                "python": {"version": rec.get("version") or platform.python_version(), "executable": rec.get("path") or sys.executable},
                "recommended_python": rec.get("path") or sys.executable,
                "selected_interpreter": {"path": rec.get("path"), "version": rec.get("version"), "core_ready": bool(rec.get("core_ready")), "visualization_ready": bool(rec.get("visualization_ready"))},
                "packages": pk, "core_ready": core, "visualization_ready": bool(pk.get("matplotlib")),
                "missing_core_packages": missing_core, "missing_optional_for_png": missing_png,
                "install_hint": "pip install -r requirements.txt" if (missing_core or missing_png) else None,
                "html_report": {"available": True, "engine": "builtin_svg_js_offline", "external_dependencies": []},
                "cjk_font": _fonts(), "algorithms": algos, "script_interpreters": paths or [rec.get("path") or sys.executable],
                "interpreter_details": details,
                "notes": ["解释器按 FLOWSENSE_PYTHON / CONDA_PREFIX / VIRTUAL_ENV / sys.executable / PATH 顺序发现", "无本机硬编码解释器路径"],
            }
            written = None
            if inputs.get("out_dir"):
                if not _inside(inputs["out_dir"], _roots(inputs, kwargs)):
                    return {"success": False, "error": f"out_dir 不允许写入工作区之外: {inputs['out_dir']}"}
                d = Path(str(inputs["out_dir"])).expanduser().resolve(); d.mkdir(parents=True, exist_ok=True)
                f = d / "env_check.json"; tmp = f.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"); os.replace(tmp, f)
                written = str(f)
            return {"success": True, "result": {"env_check_path": written, **result}}
        except Exception as exc:
            return {"success": False, "error": f"环境检查失败: {exc}"}

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
