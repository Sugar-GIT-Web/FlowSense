"""FlowSense session state and execution trace tool."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard


def _workspace_roots(kwargs):
    roots = []
    env_ws = os.environ.get("FLOWSENSE_WORKSPACE", "")
    for part in env_ws.split(os.pathsep):
        if part.strip():
            roots.append(Path(part.strip()))
    for key in ("workspace", "workspace_dir", "work_dir"):
        if kwargs.get(key):
            roots.append(Path(str(kwargs[key])))
    session = kwargs.get("session")
    if session is not None:
        for name in ("get_workspace", "get_workspace_dir"):
            fn = getattr(session, name, None)
            if callable(fn):
                try:
                    ws = fn()
                except Exception:
                    ws = None
                if ws:
                    roots.append(Path(str(ws)))
    if not roots:
        roots.append(Path.home())
    out = []
    for r in roots:
        try:
            p = r.expanduser().resolve()
            if p not in out:
                out.append(p)
        except OSError:
            continue
    return out


def _is_within(path, roots):
    try:
        p = Path(str(path)).expanduser().resolve()
    except OSError:
        return False
    for root in roots:
        try:
            p.relative_to(root)
            return True
        except ValueError:
            continue
    return False


class FlowSenseState(Tool):
    """Maintains session-scoped analysis state: datasets, plan, artifacts and trace."""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="flowsense_state",
                name="flowsense_state",
                description=(
                    "读写 FlowSense 会话分析状态：登记数据集与运行目录、保存任务计划、"
                    "登记工件、记录执行追踪（计划/决策/调整原因），或查询当前状态。"
                    "action 取值：init_dataset / set_plan / register_artifact / record_trace / get_state。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["init_dataset", "set_plan", "register_artifact", "record_trace", "get_state"],
                            "description": "操作类型",
                        },
                        "state_dir": {"type": "string", "description": "状态目录（显式路径，位于用户工作区）"},
                        "input_file": {"type": "string", "description": "init_dataset：用户数据文件路径"},
                        "run_dir": {"type": "string", "description": "init_dataset：本次分析运行目录"},
                        "dataset_id": {"type": "string", "description": "数据集标识（可选）"},
                        "plan": {"type": "object", "description": "set_plan：analysis_plan 对象"},
                        "artifact": {"type": "object", "description": "register_artifact：{kind, path, note}"},
                        "trace": {"type": "object", "description": "record_trace：{step, event_type, action, inputs, output, rationale}"},
                        "reason": {"type": "string", "description": "可选：调整或记录原因"},
                    },
                    "required": ["action"],
                },
            )
        )

    @staticmethod
    def _now() -> str:
        return datetime.now().astimezone().isoformat(timespec="seconds")

    @staticmethod
    def _atomic_json(path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        os.replace(tmp, path)

    def _resolve_root(self, inputs: dict[str, Any], kwargs: dict[str, Any]) -> Path:
        if inputs.get("state_dir"):
            roots = _workspace_roots(kwargs)
            p = Path(str(inputs["state_dir"])).expanduser().resolve()
            if not _is_within(p, roots):
                raise ValueError(f"state_dir 不允许位于允许工作区之外: {inputs['state_dir']}")
            return p
        session = kwargs.get("session")
        sid = None
        if session is not None and hasattr(session, "get_session_id"):
            try:
                sid = str(session.get_session_id())
            except Exception:  # noqa: BLE001
                sid = None
        for getter in ("get_workspace",):
            fn = getattr(self, getter, None)
            if callable(fn):
                try:
                    ws = fn()
                    if ws:
                        return Path(str(ws)) / (sid or "default")
                except Exception:  # noqa: BLE001
                    pass
        if session is not None and hasattr(session, "get_workspace"):
            try:
                ws = session.get_workspace()
                if ws:
                    return Path(str(ws)) / (sid or "default")
            except Exception:  # noqa: BLE001
                pass
        raise ValueError("未提供 state_dir，且当前会话未配置可用工作区；请显式传入 state_dir")

    def _load(self, root: Path) -> dict[str, Any]:
        f = root / "state.json"
        if f.exists():
            try:
                return json.loads(f.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass
        return {
            "datasets": {},
            "current_dataset": None,
            "plan": None,
            "plan_history": [],
            "artifacts": [],
            "created_at": self._now(),
            "updated_at": self._now(),
        }

    def _append_trace(self, root: Path, entry: dict[str, Any]) -> None:
        root.mkdir(parents=True, exist_ok=True)
        with open(root / "run_trace.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    async def invoke(self, inputs, **kwargs):
        try:
            inputs = inputs or {}
            action = inputs.get("action")
            if not action:
                return {"success": False, "error": "缺少 action 参数"}
            root = self._resolve_root(inputs, kwargs)
            state = self._load(root)
            now = self._now()

            if action == "init_dataset":
                if not inputs.get("input_file") or not inputs.get("run_dir"):
                    return {"success": False, "error": "init_dataset 需要 input_file 与 run_dir"}
                ds_id = inputs.get("dataset_id") or Path(str(inputs["run_dir"])).name
                state["datasets"][ds_id] = {
                    "dataset_id": ds_id,
                    "input_file": str(inputs["input_file"]),
                    "run_dir": str(inputs["run_dir"]),
                    "registered_at": now,
                }
                state["current_dataset"] = ds_id
                state["updated_at"] = now
                self._atomic_json(root / "state.json", state)
                self._append_trace(root, {"ts": now, "event_type": "dataset", "dataset_id": ds_id, "input_file": str(inputs["input_file"]), "run_dir": str(inputs["run_dir"])})
                return {"success": True, "result": {"dataset_id": ds_id, "state": state}}

            if action == "set_plan":
                if "plan" not in inputs:
                    return {"success": False, "error": "set_plan 需要 plan 对象"}
                state["plan_history"].append({"ts": now, "plan": state.get("plan"), "reason": inputs.get("reason", "")})
                state["plan"] = inputs["plan"]
                state["updated_at"] = now
                self._atomic_json(root / "state.json", state)
                self._append_trace(root, {"ts": now, "event_type": "plan", "plan": inputs["plan"], "reason": inputs.get("reason", "")})
                return {"success": True, "result": {"plan_saved": True, "revisions": len(state["plan_history"])}}

            if action == "register_artifact":
                art = inputs.get("artifact")
                if not isinstance(art, dict) or not art.get("path"):
                    return {"success": False, "error": "register_artifact 需要 artifact 对象且包含 path"}
                p = Path(str(art["path"]))
                rec = {
                    "kind": art.get("kind"),
                    "path": str(p),
                    "exists": p.exists(),
                    "size_bytes": p.stat().st_size if p.exists() and p.is_file() else None,
                    "note": art.get("note", ""),
                    "registered_at": now,
                }
                state["artifacts"].append(rec)
                state["updated_at"] = now
                self._atomic_json(root / "state.json", state)
                self._append_trace(root, {"ts": now, "event_type": "artifact", **rec})
                return {"success": True, "result": rec}

            if action == "record_trace":
                trace = inputs.get("trace") or {}
                if not isinstance(trace, dict):
                    return {"success": False, "error": "record_trace 需要 trace 对象"}
                entry = {"ts": now, **trace}
                if inputs.get("reason"):
                    entry["reason"] = inputs["reason"]
                self._append_trace(root, entry)
                state["updated_at"] = now
                self._atomic_json(root / "state.json", state)
                return {"success": True, "result": {"recorded": True, "trace_file": str((root / "run_trace.jsonl").resolve())}}

            if action == "get_state":
                return {"success": True, "result": state}

            return {"success": False, "error": f"未知 action: {action}"}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": f"状态操作失败: {exc}"}

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
