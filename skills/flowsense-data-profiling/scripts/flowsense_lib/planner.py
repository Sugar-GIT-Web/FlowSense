"""Structured task planning and deterministic detection-method selection."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import atomic_write_json, merge_config, now_iso, read_json

TASK_MODES = [
    "full_analysis", "time_range_analysis", "metric_analysis", "incident_investigation",
    "algorithm_comparison", "root_cause_analysis", "history_followup", "data_quality_check", "report_export",
]
MODE_LABELS = {
    "full_analysis": "全面流量分析", "time_range_analysis": "指定时间段分析", "metric_analysis": "指定指标分析",
    "incident_investigation": "异常事件调查", "algorithm_comparison": "多算法对比",
    "root_cause_analysis": "异常原因分析", "history_followup": "历史结果追问",
    "data_quality_check": "数据质量检查", "report_export": "报告生成与导出",
}

_MODE_KEYWORDS = [
    ("report_export", ("导出", "报告", "html", "HTML", "截图", "打印")),
    ("data_quality_check", ("质量", "缺失", "重复", "乱序", "异常值", "字段识别", "数据检查")),
    ("algorithm_comparison", ("对比", "比较", "换一种算法", "多算法", "算法对比", "消融")),
    ("root_cause_analysis", ("原因", "溯源", "来源", "哪个设备", "涉及哪些设备", "为什么", "根因")),
    ("incident_investigation", ("调查", "这个事件", "异常事件", "事件详情", "看看事件")),
    ("history_followup", ("刚刚", "上次", "上一次", "之前", "继续", "这个事件", "刚才")),
    ("metric_analysis", ("指标", "traffic_bytes", "packets", "connections", "包数", "连接数", "流量字节")),
    ("time_range_analysis", ("只看", "时间段", "凌晨", "上午", "下午", "晚上", "到", "之间", "区间", "指定时间")),
    ("full_analysis", ("全面", "完整", "整体", "全部", "全量", "所有指标")),
]


def infer_task_mode(text: str, explicit: str | None = None) -> tuple[str, list[str]]:
    if explicit and explicit in TASK_MODES:
        return explicit, [f"用户显式指定任务模式: {explicit}"]
    t = str(text or "")
    analysis_words = ("分析", "检测", "诊断", "排查", "评估", "体检", "异常")
    has_analysis_intent = any(w in t for w in analysis_words)
    hits: list[tuple[int, str, str]] = []
    ignored_report = False
    for mode, kws in _MODE_KEYWORDS:
        for kw in kws:
            pos = t.find(kw)
            if pos >= 0:
                if mode == "report_export" and has_analysis_intent:
                    # "全面分析并生成报告"等完整分析意图不能被报告导出关键词抢占。
                    ignored_report = True
                    break
                hits.append((pos, mode, kw))
                break
    if not hits:
        if ignored_report:
            return "full_analysis", ["检测到分析/检测意图，忽略报告导出关键词，按全面流量分析执行"]
        return "full_analysis", ["未检测到明确模式关键词，默认按全面流量分析执行"]
    order = {m: i for i, (m, _kws) in enumerate(_MODE_KEYWORDS)}
    chosen = min(hits, key=lambda h: order.get(h[1], 99))
    reasons = [f"intent keyword match: '{chosen[2]}' -> {chosen[1]}"]
    if ignored_report:
        reasons.append("同时检测到分析/检测意图，未采用 report_export")
    return chosen[1], reasons


def _data_facts(run_dir: Path, profile: dict[str, Any], metrics_doc: dict[str, Any] | None) -> dict[str, Any]:
    rows = int(profile.get("rows_clean") or 0)
    interval = float(profile.get("interval_seconds") or 0)
    tr = profile.get("time_range") or {}
    span_days = 0.0
    try:
        if tr.get("span_seconds"):
            span_days = float(tr["span_seconds"]) / 86400.0
    except (TypeError, ValueError):
        span_days = 0.0
    coverage: dict[str, float | None] = {}
    phase_var: dict[str, float | None] = {}
    skew: dict[str, float | None] = {}
    if metrics_doc:
        for m, md in (metrics_doc.get("metrics") or {}).items():
            stats = md.get("stats") or {}
            per = md.get("periodicity") or {}
            coverage[m] = (md.get("baseline") or {}).get("expected_coverage")
            phase_var[m] = per.get("phase_variance_explained")
            skew[m] = stats.get("skew")
    return {
        "rows_clean": rows, "interval_seconds": interval, "span_days": round(span_days, 3),
        "quality_score": (profile.get("quality") or {}).get("quality_score"),
        "quality_issues": (profile.get("quality") or {}).get("issues", []),
        "fields": {k: bool(profile.get("has_" + k)) for k in ("device", "src_ip", "dst_ip", "protocol", "connections", "capacity")},
        "metrics": list(profile.get("metric_columns") or []),
        "baseline_coverage": coverage, "phase_variance_explained": phase_var, "skewness": skew,
        "reusable_artifacts": {f: (run_dir / f).exists() for f in ("profile.json", "metrics.json", "detections.json", "validation.json", "events_final.json", "events_incidents.json", "root_cause.json", "report.html")},
    }


def _select_methods(facts: dict[str, Any], cfg: dict[str, Any], mode: str, causal: bool) -> dict[str, Any]:
    det_cfg = cfg.get("detection", {})
    n = int(facts["rows_clean"])
    span = float(facts["span_days"])
    cov_vals = [v for v in (facts.get("baseline_coverage") or {}).values() if isinstance(v, (int, float))]
    phase_vals = [v for v in (facts.get("phase_variance_explained") or {}).values() if isinstance(v, (int, float))]
    max_cov = max(cov_vals) if cov_vals else None
    max_phase = max(phase_vals) if phase_vals else None
    fx = det_cfg.get("fixed_threshold", {})
    fx_enabled = fx.get("upper") is not None or fx.get("lower") is not None
    limitations: list[str] = []
    rationale: list[str] = []
    disabled: list[dict[str, str]] = []

    full_mode = mode == "algorithm_comparison"
    enabled: list[str] = []
    if full_mode:
        enabled = ["rolling_z", "mad", "seasonal", "ewma", "cusum", "iforest"]
        if fx_enabled:
            enabled.append("fixed_threshold")
        if causal:
            enabled = [x for x in enabled if x != "iforest"]
            disabled.append({"detector": "iforest", "reason": "causal 模式跳过全局拟合的 Isolation Forest"})
        rationale.append("多算法对比模式：启用完整六算法组合用于对照/消融实验")
        if n < 30:
            limitations.append(f"序列仅 {n} 个采样点（<30），即使算法对比也仅作探索性参考")
        return {"mode": "full_algorithm_benchmark", "enabled_detectors": enabled, "disabled_detectors": disabled,
                "rationale": rationale, "limitations": limitations}

    if n < 30:
        limitations.append(f"序列仅 {n} 个采样点（<30），统计检测不可靠；建议仅执行数据质量检查或补充数据后重跑")
        if fx_enabled:
            enabled.append("fixed_threshold")
        for d in ("rolling_z", "mad", "seasonal", "ewma", "cusum", "iforest"):
            disabled.append({"detector": d, "reason": "序列过短（<30 点），无法建立可靠统计基线"})
        rationale.append("数据过短：停用全部统计/机器学习检测器，仅保留用户显式固定阈值（若已配置）")
        return {"mode": "auto_selected", "enabled_detectors": enabled, "disabled_detectors": disabled,
                "rationale": rationale, "limitations": limitations}

    enabled.extend(["rolling_z", "mad", "ewma", "cusum"])
    rationale.append(f"序列长度 {n} 点、跨度 {span:.1f} 天：滚动统计与持续偏移类算法适用")
    if span < 7 or max_cov is None:
        disabled.append({"detector": "seasonal", "reason": "历史周期覆盖不足（跨度<7天或缺少 metrics 基线覆盖率），无法建立可靠同相位基线"})
        if span < 7:
            limitations.append("数据跨度不足 7 天，周期规律估计不稳定")
    elif max_cov is not None and max_cov < 0.3:
        disabled.append({"detector": "seasonal", "reason": f"季节基线覆盖率 {max_cov:.2f} < 0.3（历史周期不足）"})
        limitations.append("周期历史覆盖率不足，已停用季节性检测器")
    elif max_phase is not None and max_phase < 0.2:
        disabled.append({"detector": "seasonal", "reason": f"相位方差解释率 {max_phase:.2f} < 0.2（周期特征弱）"})
        rationale.append("周期特征弱，以滚动统计与稳健统计为主")
    else:
        enabled.append("seasonal")
        rationale.append(f"周期历史可用（覆盖率≥0.3，相位解释率 {max_phase if max_phase is not None else 'n/a'}），启用季节性检测器")

    if n < 200:
        disabled.append({"detector": "iforest", "reason": f"序列长度 {n} < 200，Isolation Forest 样本不足"})
    elif causal:
        disabled.append({"detector": "iforest", "reason": "causal 模式跳过全局拟合的 Isolation Forest"})
    else:
        enabled.append("iforest")
        rationale.append("序列长度≥200 且非因果模式，启用 Isolation Forest 辅助检测复杂模式")
    if fx_enabled:
        enabled.append("fixed_threshold")
        rationale.append("用户配置了固定阈值，启用 fixed_threshold")
    else:
        disabled.append({"detector": "fixed_threshold", "reason": "未配置固定阈值"})
    skew_vals = [abs(v) for v in (facts.get("skewness") or {}).values() if isinstance(v, (int, float))]
    if skew_vals and max(skew_vals) > 1:
        rationale.append(f"指标偏度绝对值最高 {max(skew_vals):.2f}（>1），提高对 MAD 稳健统计结论的采信")
    q = facts.get("quality_score")
    if q is not None and q < 0.6:
        limitations.append(f"数据质量评分 {q:.2f} < 0.6，结论可靠性下降，建议先确认质量问题")
    fields = facts.get("fields") or {}
    dim_fields = {"device": "设备", "src_ip": "源IP", "dst_ip": "目的IP", "protocol": "协议"}
    available_dims = [label for k, label in dim_fields.items() if fields.get(k)]
    missing_dims = [label for k, label in dim_fields.items() if not fields.get(k)]
    if not available_dims:
        limitations.append("缺少设备/IP/协议字段，溯源维度将降级为总量与时间关联")
    elif missing_dims:
        limitations.append(f"部分溯源字段缺失（缺少：{'、'.join(missing_dims)}；可用：{'、'.join(available_dims)}），缺失维度将降级为总量与时间关联")
    # All entity dimensions available -> no misleading field-missing limitation.
    if not fields.get("connections"):
        limitations.append("缺少活跃连接数字段，无法分析连接数变化")
    return {"mode": "auto_selected", "enabled_detectors": enabled, "disabled_detectors": disabled,
            "rationale": rationale, "limitations": limitations}


def _skills_sequence(mode: str, selected_metrics: list[str] | None, reuse: dict[str, bool]) -> list[dict[str, Any]]:
    def step(order, skill, script, purpose):
        return {"order": order, "skill": skill, "script": script, "purpose": purpose}
    if mode == "data_quality_check":
        return [step(1, "flowsense-data-profiling", "profile.py", "数据体检与字段/质量检查"),
                step(2, "flowsense-visualization-report", "selfcheck.py", "结果一致性自检")]
    if mode == "report_export":
        seq = [step(1, "flowsense-visualization-report", "build_report.py", "生成 Markdown/HTML/PNG 报告"),
               step(2, "flowsense-visualization-report", "selfcheck.py", "报告关键数字与事件一致性自检"),
               step(3, "flowsense-visualization-report", "paper_figures.py", "导出论文级图片（可选）"),
               step(4, "flowsense-evaluation", "run_metrics.py", "汇总运行日志与性能统计")]
        return seq
    if mode == "history_followup":
        return [step(1, "flowsense-root-cause-analysis", "root_cause.py", "复用/补充事件溯源"),
                step(2, "flowsense-visualization-report", "selfcheck.py", "校验历史结果一致性"),
                step(3, "flowsense-evaluation", "run_metrics.py", "记录本轮追问统计")]
    if mode in ("incident_investigation", "root_cause_analysis"):
        seq = []
        if not reuse.get("root_cause.json"):
            seq += [step(1, "flowsense-result-validation", "validate.py", "确认事件表与聚合事件（若已有可复用）"),
                    step(2, "flowsense-root-cause-analysis", "root_cause.py", "同相位历史基线溯源分析")]
        else:
            seq.append(step(1, "flowsense-root-cause-analysis", "root_cause.py", "复用已有结果并按需补充溯源"))
        seq += [step(len(seq) + 1, "flowsense-visualization-report", "selfcheck.py", "事件/聚合/溯源一致性自检"),
                step(len(seq) + 2, "flowsense-evaluation", "run_metrics.py", "记录事件调查运行统计")]
        return seq
    seq = [step(1, "flowsense-data-profiling", "profile.py", "数据接入、字段识别与质量体检"),
           step(2, "flowsense-time-series-analysis", "analyze.py", "时序统计、周期分析与稳健基线"),
           step(3, "flowsense-anomaly-detection", "detect.py", "按动态方法计划执行异常检测"),
           step(4, "flowsense-result-validation", "validate.py", "一致性评分、过滤与跨指标事件聚合"),
           step(5, "flowsense-root-cause-analysis", "root_cause.py", "逐采样点同相位基线贡献度溯源"),
           step(6, "flowsense-visualization-report", "build_report.py", "生成交互式 HTML/Markdown 报告"),
           step(7, "flowsense-visualization-report", "selfcheck.py", "报告/事件/聚合/数据一致性自检"),
           step(8, "flowsense-evaluation", "run_metrics.py", "汇总脚本耗时、工具调用与运行日志")]
    if mode == "algorithm_comparison":
        seq.append(step(9, "flowsense-evaluation", "evaluate.py", "对比不同算法/融合结果与指标"))
    return seq


def build_plan(run_dir: str | Path, out_dir: str | Path | None = None, *, task_mode: str = "auto",
               user_intent: str = "", goal: str | None = None, metrics: list[str] | None = None,
               causal: bool = False, config: dict[str, Any] | None = None,
               requested_time_range: dict[str, str] | None = None) -> dict[str, Any]:
    run = Path(run_dir)
    out = Path(out_dir) if out_dir else run
    out.mkdir(parents=True, exist_ok=True)
    profile_path = run / "profile.json"
    if not profile_path.exists():
        raise FileNotFoundError(f"缺少 profile.json：{profile_path}")
    profile = read_json(profile_path)
    metrics_doc = read_json(run / "metrics.json") if (run / "metrics.json").exists() else None
    cfg = config if config else merge_config(None)
    mode, mode_reasons = infer_task_mode(user_intent, None if task_mode in ("auto", "", None) else task_mode)
    facts = _data_facts(run, profile, metrics_doc)
    selected_metrics = [m for m in (metrics or []) if m]
    explicit_metric_scope = bool(selected_metrics)
    if not selected_metrics and mode == "metric_analysis":
        for m in facts["metrics"]:
            if m in (user_intent or ""):
                selected_metrics.append(m)
        explicit_metric_scope = bool(selected_metrics)
    # Actual detection metric filter: only explicit request/metric_analysis matched metric is restricted;
    # full_analysis/other modes keep None so detect.py applies its normal semantics filter to all metrics.
    metrics_filter = list(selected_metrics) if (explicit_metric_scope or (mode == "metric_analysis" and selected_metrics)) else None
    methods = _select_methods(facts, cfg, mode, causal)
    limitations = list(methods.get("limitations", []))
    if mode == "metric_analysis" and not selected_metrics:
        limitations.append("未在意图中识别具体指标，默认分析全部流量指标；请向用户确认或显式传入 --metrics")
    if requested_time_range:
        limitations.append(f"已记录用户指定时间段 {requested_time_range}；检测阶段默认分析全序列，报告阶段按时间筛选展示")
    reuse = facts["reusable_artifacts"]
    sequence = _skills_sequence(mode, selected_metrics, reuse)
    expected = ["profile.json", "clean.csv"]
    if mode not in ("data_quality_check",):
        expected += ["metrics.json", "detections.json", "validation.json", "events_final.json", "events_final.csv", "events_incidents.json", "root_cause.json", "report.md", "report.html", "trace.json", "selfcheck.json"]
    if "run_metrics.py" in [s["script"] for s in sequence]:
        expected += ["run_log.json", "run_log.csv"]
    if mode == "report_export":
        expected += ["paper_figures/figures_manifest.json"]
    plan = {
        "plan_version": "2.0",
        "task_mode": mode,
        "task_mode_label": MODE_LABELS.get(mode, mode),
        "task_goal": goal or f"执行{MODE_LABELS.get(mode, mode)}：{user_intent[:120] if user_intent else '按数据特征自动分析'}",
        "user_intent": user_intent,
        "dataset_id": profile.get("dataset_id"),
        "created_at": now_iso(),
        "mode_reasons": mode_reasons,
        "data_assessment": facts,
        "selected_metrics": selected_metrics or facts["metrics"],
        "metrics_filter": metrics_filter,
        "requested_time_range": requested_time_range or None,
        "detection_methods": methods,
        "skills_sequence": sequence,
        "selection_basis": mode_reasons + methods["rationale"] + [
            f"数据规模：{facts['rows_clean']} 行，采样间隔 {facts['interval_seconds']} 秒，跨度 {facts['span_days']} 天",
            f"数据质量评分：{facts['quality_score']}；可用字段：{ {k: v for k, v in facts['fields'].items() if v} }",
        ],
        "expected_artifacts": list(dict.fromkeys(expected)),
        "limitations": limitations,
        "reuse_existing": reuse,
        "stop_conditions": ["达到 persona 预算上限（工具/脚本/重试/二次调查）时停止并汇报已完成部分",
                            "关键依赖缺失或数据无法解析时停止并说明所需补充信息",
                            "检测无异常时仍输出数据质量与基线结论，不编造事件"],
    }
    atomic_write_json(out / "analysis_plan.json", plan)
    return plan
