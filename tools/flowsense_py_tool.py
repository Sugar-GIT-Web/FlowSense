"""FlowSense controlled Python script runner (whitelisted scripts, validated paths)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

SKILL_SCRIPTS = {
    "flowsense-task-planning": ("plan.py",),
    "flowsense-real-data-adapter": ("cesnet_adapter.py",),
    "flowsense-data-profiling": ("profile.py",),
    "flowsense-time-series-analysis": ("analyze.py",),
    "flowsense-anomaly-detection": ("detect.py",),
    "flowsense-result-validation": ("validate.py",),
    "flowsense-root-cause-analysis": ("root_cause.py",),
    "flowsense-visualization-report": ("build_report.py", "selfcheck.py", "paper_figures.py"),
    "flowsense-evaluation": ("generate_synthetic.py", "evaluate.py", "run_regression.py", "run_metrics.py", "inject_anomalies.py"),
}
CORE_STAGES = ("profile.py", "analyze.py", "detect.py", "validate.py", "root_cause.py", "build_report.py")
_PY_NAMES = {"python", "python3", "python.exe", "python3.exe"}
_OUT_FLAGS = {"--out-dir", "--run-dir", "--out", "-o"}
_PROBE = 'import importlib.util,json,sys;print(json.dumps({"numpy":importlib.util.find_spec("numpy") is not None,"pandas":importlib.util.find_spec("pandas") is not None,"matplotlib":importlib.util.find_spec("matplotlib") is not None,"executable":sys.executable}))'
_CACHE: dict[str, dict[str, Any]] = {}


def _norm(p): return os.path.normcase(os.path.realpath(str(p)))


def _roots(kwargs):
    roots = []
    for part in os.environ.get("FLOWSENSE_WORKSPACE", "").split(os.pathsep):
        if part.strip(): roots.append(Path(part.strip()))
    for k in ("workspace", "workspace_dir", "work_dir"):
        if kwargs.get(k): roots.append(Path(str(kwargs[k])))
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


def _probe(path, timeout=10):
    key = _norm(path)
    if key in _CACHE: return dict(_CACHE[key])
    info = {"path": path, "ok": False, "core_ready": False, "error": None, "numpy": False, "pandas": False, "matplotlib": False}
    if Path(path).is_file():
        try:
            env = dict(os.environ); env.setdefault("PYTHONIOENCODING", "utf-8"); env.setdefault("PYTHONUTF8", "1"); env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
            p = subprocess.run([path, "-c", _PROBE], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
            if p.returncode == 0 and p.stdout.strip():
                d = json.loads(p.stdout.strip().splitlines()[-1])
                info.update({"ok": True, "numpy": bool(d.get("numpy")), "pandas": bool(d.get("pandas")),
                             "matplotlib": bool(d.get("matplotlib")), "executable": d.get("executable", path)})
                info["core_ready"] = bool(info["numpy"] and info["pandas"])
            else:
                info["error"] = (p.stderr or p.stdout or "probe failed").strip()[-200:]
        except Exception as exc:
            info["error"] = str(exc)[:200]
    _CACHE[key] = dict(info); return info


class FlowSensePy(Tool):
    """Runs whitelisted FlowSense skill scripts and returns structured results."""
    def __init__(self):
        super().__init__(ToolCard(
            id="flowsense_py", name="flowsense_py",
            description="执行 FlowSense 技能内白名单 Python 脚本，显式传入 args 与 run_dir，返回退出码、解析结果与产物清单。",
            input_params={"type": "object", "properties": {
                "skill": {"type": "string"}, "script": {"type": "string"},
                "args": {"type": "array", "items": {"type": "string"}, "description": "脚本参数；输出路径须位于允许工作区内"},
                "run_dir": {"type": "string", "description": "运行目录（必须位于用户工作区内）"},
                "timeout": {"type": "integer", "description": "超时秒数，默认 300，范围 1-3600"},
                "python": {"type": "string", "description": "可选：显式指定含 numpy/pandas 的 Python 可执行文件"}},
                "required": ["skill", "script", "args", "run_dir"]}))

    @staticmethod
    def _skills_root():
        return (Path(__file__).resolve().parents[1] / "skills").resolve()

    @staticmethod
    def _python_candidates():
        out, seen = [], set()
        def add(c):
            if not c: return
            try: p = Path(str(c)).expanduser()
            except OSError: return
            if not p.is_file() or p.name.lower() not in _PY_NAMES: return
            k = _norm(p)
            if k not in seen: seen.add(k); out.append(str(p.resolve()))
        add(os.environ.get("FLOWSENSE_PYTHON"))
        for key, sub in (("CONDA_PREFIX", ("Scripts/python.exe" if os.name == "nt" else "bin/python")),
                         ("VIRTUAL_ENV", ("Scripts/python.exe" if os.name == "nt" else "bin/python"))):
            if os.environ.get(key): add(Path(os.environ[key]) / sub)
        add(sys.executable)
        for n in ("python", "python3"): add(shutil.which(n))
        return out

    @staticmethod
    def _pick_python(inputs):
        explicit = inputs.get("python")
        if explicit:
            p = Path(str(explicit)).expanduser()
            if not p.is_file() or p.name.lower() not in _PY_NAMES:
                return None, f"python 参数必须是合法的 Python 可执行文件: {explicit}"
            info = _probe(str(p.resolve()))
            if not info.get("ok"): return None, f"指定解释器不可用: {info.get('error')}"
            if not info.get("core_ready"): return None, "指定解释器缺少核心依赖 numpy/pandas，请安装 requirements.txt 后重试"
            return str(p.resolve()), None
        checked = []
        for c in FlowSensePy._python_candidates():
            info = _probe(c); checked.append(info)
            if info.get("core_ready"): return c, None
        detail = "; ".join(f"{Path(c['path']).name}:ok={c['ok']},core={c['core_ready']}" for c in checked[:5])
        return None, "未找到满足核心依赖(numpy/pandas)的 Python 解释器。请设置 FLOWSENSE_PYTHON 或安装 requirements.txt。" + (f" 候选: {detail}" if detail else "")

    @staticmethod
    def _validate_args(args, run_dir, roots):
        if not isinstance(args, list) or len(args) > 200:
            raise ValueError("args 必须为不超过 200 项的字符串数组")
        for a in args:
            if not isinstance(a, str) or "\x00" in a or len(a) > 4000:
                raise ValueError("args 中存在非法参数")
        for i, a in enumerate(args):
            if a in _OUT_FLAGS:
                if i + 1 >= len(args): raise ValueError(f"参数 {a} 缺少路径值")
                raw = args[i + 1]; p = Path(raw).expanduser()
                target = p.resolve() if p.is_absolute() else (run_dir / p).resolve()
                if not _inside(target, roots):
                    raise ValueError(f"输出路径越界（不在允许工作区内）: {a} {raw}")

    def _list_artifacts(self, run_dir):
        out = []; root = run_dir.resolve()
        for p in sorted(run_dir.rglob("*")):
            try:
                if not p.is_file(): continue
                p.resolve().relative_to(root)
            except (OSError, ValueError):
                continue
            out.append({"path": str(p), "size_bytes": p.stat().st_size})
            if len(out) >= 80: break
        return out

    @staticmethod
    def _parse_json(stdout):
        text = stdout.strip()
        if not text: return None
        try: return json.loads(text)
        except json.JSONDecodeError: pass
        s, e = text.find("{"), text.rfind("}")
        if s >= 0 and e > s:
            try: return json.loads(text[s:e + 1])
            except json.JSONDecodeError: return None
        return None

    async def invoke(self, inputs, **kwargs):
        try:
            inputs = inputs or {}; kwargs = kwargs or {}
            skill, script = str(inputs.get("skill", "")), str(inputs.get("script", ""))
            args, run_dir_raw = inputs.get("args") or [], inputs.get("run_dir")
            if not skill or not script or not run_dir_raw:
                return {"success": False, "error": "缺少 skill / script / run_dir 参数"}
            if skill not in SKILL_SCRIPTS or script not in SKILL_SCRIPTS[skill]:
                return {"success": False, "error": f"脚本不在白名单中: {skill}/{script}"}
            skills_root = self._skills_root()
            script_path = (skills_root / skill / "scripts" / script).resolve()
            try: script_path.relative_to(skills_root)
            except ValueError: return {"success": False, "error": "脚本路径越界"}
            if not script_path.is_file(): return {"success": False, "error": f"脚本不存在: {script}"}
            roots = _roots(kwargs)
            run_dir = Path(str(run_dir_raw)).expanduser().resolve()
            if not _inside(run_dir, roots):
                return {"success": False, "error": f"run_dir 不允许位于工作区之外: {run_dir_raw}"}
            try: self._validate_args(args, run_dir, roots)
            except ValueError as exc: return {"success": False, "error": str(exc)}
            try: run_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc: return {"success": False, "error": f"无法创建运行目录: {exc}"}
            python, err = self._pick_python(inputs)
            if not python: return {"success": False, "error": err or "未找到可用的 Python 解释器"}
            try: timeout = int(inputs.get("timeout") or 300)
            except (TypeError, ValueError): timeout = 300
            timeout = max(1, min(timeout, 3600))
            env = dict(os.environ); env.setdefault("PYTHONIOENCODING", "utf-8"); env.setdefault("PYTHONUTF8", "1")
            started = datetime.now().astimezone()
            proc = subprocess.run([python, str(script_path), *args], cwd=str(run_dir), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout, env=env)
            parsed = self._parse_json(proc.stdout or "")
            record = {"ts": started.isoformat(timespec="seconds"), "skill": skill, "script": script, "args": args,
                      "python": python, "run_dir": str(run_dir), "returncode": proc.returncode,
                      "seconds": round((datetime.now().astimezone() - started).total_seconds(), 2)}
            with open(run_dir / "py_calls.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            artifacts = self._list_artifacts(run_dir)
            success = proc.returncode == 0 and not (isinstance(parsed, dict) and parsed.get("success") is False)
            result = {"skill": skill, "script": script, "returncode": proc.returncode, "seconds": record["seconds"],
                      "parsed": parsed, "stdout_tail": (proc.stdout or "")[-1500:], "stderr_tail": (proc.stderr or "")[-1500:],
                      "artifacts": artifacts}
            if not success:
                return {"success": False, "error": (proc.stderr or proc.stdout or "脚本执行失败")[-600:], "result": result}
            return {"success": True, "result": result}
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "脚本执行超时，可适当提高 timeout 或缩小分析范围"}
        except Exception as exc:
            return {"success": False, "error": f"脚本执行失败: {exc}"}

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
