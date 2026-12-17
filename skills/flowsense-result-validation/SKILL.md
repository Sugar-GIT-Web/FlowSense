---
name: flowsense-result-validation
description: 当检测完成后需要交叉验证、计算多算法一致性评分、做阈值敏感性检验、区分正常业务高峰与异常、过滤低支持度告警并输出最终异常事件表时使用。
---

# FlowSense 结果交叉验证

## 目标

对 `detections.json` 的候选事件计算证据支持度、阈值稳定性与业务高峰判别，产出 `validation.json`、`events_final.json` 与 `events_final.csv`。

## 一致性评分定义（非概率）

对事件 e，设 D 为当前数据条件下可用的检测器集合，s_d ∈ {0,1} 表示检测器 d 是否在事件区间命中：

```
evidence_support_score(e) = Σ_{d∈D} w_d · s_d(e) / Σ_{d∈D} w_d
```

默认权重：`seasonal=1.2`，`rolling_z/mad/ewma/cusum/iforest=1.0`，`fixed_threshold=0.8`。分级：≥0.75 高，0.5–0.75 中，<0.5 低。**该分数是加权证据支持度，不是概率校准值，报告中必须称“算法一致性评分”。**

## 工作流

### 1. 执行验证

通过 `flowsense_py` 调用 `skill=flowsense-result-validation`, `script=validate.py`, `args=["--run-dir", <run_dir>]`，可选 `--config`。

### 2. 读取结果并解释

- `kept`（`events_final.json → events`）：通过验证的最终异常事件；
- `filtered_out`：一致性评分低于 `validation.min_score`（默认 0.5）的候选；
- `business_peaks`：位于历史高峰时段、未命中季节基线且偏离较小的告警，判为正常业务高峰，不进入异常表；
- `data_gaps`：数据缺口，单独列出，不计入统计异常；
- 每个事件的 `threshold_stability`：阈值缩放 0.8× 与 1.2× 时检测器仍命中的比例。

### 3. 冲突升级规则（动态二次调查）

当出现以下情况时，不要直接下结论，应发起调查并把原因写入执行记录：

- 可用检测器中支持与反对比例接近（`evidence_support_score` 在 0.4–0.6 之间）→ 建议换时间粒度重算（重跑分析/检测，或查看同位历史），或在下一轮对话中说明需要哪些补充指标；
- 事件被判定为 `business_peak` 但用户认为是异常 → 请用户确认该时段是否有业务变更，不要擅自恢复；
- 多个事件的 `data_quality_related=true` 占比高 → 优先报告数据质量问题。

## 跨指标事件聚合（网络事件 INC 编号）

- 聚合发生在验证过滤之后，保留全部原始指标级事件及事件 ID，仅增加 `incident_id`。
- 条件：时间闭区间重叠、变化方向一致、异常类型兼容、指标相关性绝对值 >= 0.3；仅相邻不重叠或性质不同不合并。
- 输出 `events_incidents.json`（counts/method/metric_correlations/incidents/event_incident_map）、`events_incidents.csv`、`events_incident_map.csv`；`events_final.json` 同步含 `incidents`、`incident_counts`、`incident_method`。

## 输出要求

- 向用户展示：保留事件数、过滤数、业务高峰数、缺口数；每个保留事件的评分、稳定性、命中检测器。
- 只能引用 `events_final.json` 与 `validation.json` 中的字段值。
