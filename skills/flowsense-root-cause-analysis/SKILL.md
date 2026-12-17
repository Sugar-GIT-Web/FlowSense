---
name: flowsense-root-cause-analysis
description: 当需要解释异常来源（异常时段与正常时段对比、设备/源地址/目的地址/协议贡献度、活跃连接数变化、单设备与多设备区分、事件间时间关联），或用户追问“为什么出现这个异常”时使用。
---

# FlowSense 异常溯源

## 目标

仅使用数据集中实际存在的字段，对最终异常事件做来源拆解，产出 `root_cause.json`，并严格区分**观测事实 / 统计推断 / 待验证假设**。

## 可执行的分析项（字段不足自动降级）

| 分析 | 所需字段 | 产出 |
|---|---|---|
| 异常窗 vs 正常窗总量对比 | 时间戳 + 指标 | 事件窗均值、基线窗均值、差值、倍数 |
| 设备贡献度 | `device` / 主机名 | Top-K 贡献度、Top1 占比、HHI、单点主导/分散 |
| 源/目的地址贡献度 | `src_ip` / `dst_ip` | 同上 |
| 协议变化 | `protocol` | 各协议贡献度与占比 |
| 活跃连接数变化 | `connections` 或可聚合连接字段 | 事件均值 vs 基线均值、倍数 |
| 单设备 vs 多设备 | 设备/IP 维度结果 | `concentration=single_dominant`（Top1≥0.7）或 `dispersed` |
| 业务高峰区分 | 周期基线 + 峰值时段 | 由验证技能统一判别（`business_peaks`） |
| 事件时间关联 | 事件表 | 时间相邻或重叠事件列表 `related_events` |
| 可能原因与验证项 | 上述结果 | `hypotheses_to_verify`（含支持证据、缺失证据、建议下一步） |

## 工作流

### 1. 执行溯源

通过 `flowsense_py` 调用 `skill=flowsense-root-cause-analysis`, `script=root_cause.py`, `args=["--run-dir", <run_dir>]`。

### 2. 解读结果

读取 `root_cause.json`：

- `events.<event_id>.observed_facts`：直接来自数据的计数/差值/占比，可作为“观测事实”向用户陈述；
- `events.<event_id>.statistical_inferences`：贡献度、集中度等统计推断，需说明方法；
- `events.<event_id>.hypotheses_to_verify`：待验证假设，必须完整保留 `supporting_evidence`、`missing_evidence`、`suggested_next_steps`；
- `events.<event_id>.degraded_analyses`：因字段缺失未执行的分析，报告“局限说明”中逐条列出。

### 3. 决策规则

- 数据无设备/IP/协议字段 → 只汇报总量对比与时间关联，明确说明溯源维度不可用，不得虚构设备、协议或故障原因。
- `concentration=single_dominant` → 可提出“单设备/单源主导”的统计推断与假设；`dispersed` → 提出“多点共同变化”假设。
- 统计异常不等于故障或攻击；涉及故障、攻击的表述只能写入 `hypotheses_to_verify`，并给出建议核查项。

## 同相位历史基线说明（长事件修正）

- 逐采样点同相位历史中位数基线：优先 工作日/周末+HH:MM，其次 HH:MM，不足时全局稳健中位数兜底。
- 排除所有已识别异常区间（保留/过滤/业务高峰/数据缺口）及前后缓冲点（默认 2 点）。
- `root_cause.json` 每个事件输出 `baseline`：`method`、`phase_definition`、`buffer_points`、`baseline_available_points`、`event_points`、`primary_phase_points`、`fallback_time_of_day_points`、`global_fallback_points`、`source`、`credibility` 与 `credibility_notes`；维度结果附带 `baseline_source`、`baseline_samples`、`baseline_credibility`。
- 宽表多设备列（`device_*`）按各设备列计算贡献度与集中度；样本不足必须说明降级与低可信性。

## 输出要求

- 向用户呈现溯源结论时，按“观测事实 / 统计推断 / 待验证假设 / 降级说明”四块分别列出。
- 所有数字取自 `root_cause.json`，注明事件 ID 与时间窗。
