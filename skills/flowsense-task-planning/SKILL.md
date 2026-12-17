---
name: flowsense-task-planning
description: 当用户提出任何网络流量分析请求（全面分析、指定时间段、指定指标、异常事件调查、多算法对比、异常原因分析、历史结果追问、数据质量检查、报告生成与导出）时，在读取数据体检结果后调用，用于生成结构化分析计划、选择检测方法并登记状态。
---

# FlowSense 结构化任务规划与动态方法选择

## 目标

基于用户自然语言意图、数据规模、采样间隔、历史周期覆盖率、字段完整性与数据质量，生成可追溯的 `analysis_plan.json`，包含任务目标、任务模式、拟调用技能与顺序、检测方法选择依据、预期产物与局限说明。

## 工作流

1. 若尚未体检，先通过 `flowsense_py` 调用 `flowsense-data-profiling/profile.py`。
2. 调用 `flowsense_py`：`skill=flowsense-task-planning`, `script=plan.py`，参数：
   - `--run-dir <run_dir>`
   - `--task-mode auto`（或显式模式：`full_analysis / time_range_analysis / metric_analysis / incident_investigation / algorithm_comparison / root_cause_analysis / history_followup / data_quality_check / report_export`）
   - `--user-intent "<用户原话摘要>"`；可选 `--goal "<目标>"`、`--metrics <a,b>`、`--causal`、`--start-time/--end-time`。
3. 将生成的 `analysis_plan.json` 对象通过 `flowsense_state` 的 `set_plan` 保存（计划变更时带 `reason` 记录修订历史），避免 `state.json` 中 `plan` 为空。
4. 后续执行按计划中的 `skills_sequence` 依次调用；需要动态调整时重新运行 `plan.py`（如时间序列分析后获得周期覆盖率），并通过 `flowsense_state.set_plan` 记录修订原因。
5. 执行 `detect.py` 时传入 `--method-plan <run_dir>/analysis_plan.json` 应用动态方法选择；对照实验（`algorithm_comparison`）使用完整六算法模式。

## 方法选择规则（确定性校验）

- 序列 `<30` 点：停用全部统计/学习类检测器，仅保留用户显式固定阈值（若配置），并在 `limitations` 中明确说明数据过短。
- 周期历史不足（跨度 `<7` 天、基线覆盖率 `<0.3` 或相位方差解释率 `<0.2`）：停用 `seasonal`。
- 序列 `<200` 点或 `--causal`：停用 `iforest`。
- 偏度绝对值 `>1`：提高对 `mad` 稳健统计的采信并在选择依据中记录。
- 未配置固定阈值：停用 `fixed_threshold`。
- 完整六算法对照模式（`algorithm_comparison`）保留全部算法，不因动态规则裁剪（仍标注数据局限）。

## 输出要求

- 必须产出 `analysis_plan.json`，字段包括：`task_mode`、`task_goal`、`data_assessment`、`detection_methods`（enabled/disabled/rationale）、`skills_sequence`、`selection_basis`、`expected_artifacts`、`limitations`、`reuse_existing`。
- 向用户简要说明任务模式、选择的检测方法及停用原因、数据局限和预计产物；不得编造未计算的结果。
