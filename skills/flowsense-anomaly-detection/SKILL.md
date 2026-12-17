---
name: flowsense-anomaly-detection
description: 当需要对网络流量时序执行异常检测（突增、骤降、持续高负载、周期异常、水平漂移、数据缺口），或需要按数据特点自动选择检测算法、调整参数后重算时使用。
---

# FlowSense 异常检测

## 目标

在 `metrics.json` 基础上运行确定性检测算法，输出 `detections.json`（每个检测器的参数与命中点数、按事件合并后的异常事件表）。

## 核心算法（全部为 numpy/pandas 确定性实现）

| 检测器 | 适用场景 | 主要参数（`config.detection`） |
|---|---|---|
| `rolling_z` | 局部突增/骤降 | `rolling_z.window=48`, `z=3.0` |
| `mad` | 偏态、抗离群 | `mad.k=3.5`, `mad.window=288` |
| `seasonal` | 强周期数据的同位历史基线 | `seasonal.band=3.5`, `min_phase_history=2` |
| `ewma` | 持续偏移 | `ewma.lambda=0.2`, `L=3.0` |
| `cusum` | 持续高负载 | `cusum.k=0.5`, `h=5.0` |
| `iforest` | 多变量/复杂模式 | `iforest.n_trees=100`, `sample_size=256`, `contamination=0.02` |
| `fixed_threshold` | 用户给定绝对阈值（默认未配置，不可用） | `fixed_threshold.upper/lower` |

## 工作流

### 1. 选择算法与参数（自主决策）

读取 `metrics.json` 中的 `stats`、`periodicity`、`baseline` 与 `profile.json` 的 `field_mapping`，按下列规则确定运行参数：

- 周期性弱（`phase_variance_explained < 0.2`）或 `expected_coverage < 0.3` → 以 `rolling_z + mad` 为主，`seasonal` 自动不可用；
- 偏度绝对值 > 1 或疑似离群严重 → 提高对 `mad` 结论的采信；
- 用户要求“持续高负载/缓慢变化” → 关注 `ewma + cusum`；
- 用户给定绝对阈值 → 通过 `--config` 传入 `detection.fixed_threshold`；
- 多指标可指定 `--metrics a,b` 只检测关注指标；
- 在线因果场景（回放/防泄漏实验）→ 加 `--causal`（跳过全局 Isolation Forest，其余特征均为历史窗口）。

### 2. 执行

通过 `flowsense_py` 调用 `skill=flowsense-anomaly-detection`, `script=detect.py`, `args=["--run-dir", <run_dir>]`，可选 `--causal`、`--metrics`、`--config`。

### 3. 解读事件

事件类型判定规则：向下偏离为 `drop`；向上偏离且点数 ≤ `spike_max_run` 为 `spike`；持续点数 ≥ `level_shift_min_run` 且偏离倍数 < 2.5 为 `level_shift`；持续点数 ≥ `sustained_min_run` 为 `sustained_high`；其余归为 `periodic_anomaly` 或 `spike`。重叠告警按 `merge_gap` 合并，主类型按证据强度，次要类型写入 `secondary_types`。

### 4. 调整与重算

- 若某数据条件下“几乎所有点都被标记”（单检测器命中率 > 15%）→ 说明阈值过松或数据剧烈波动，读取 `detections.json` 中的参数，适度收紧阈值（如 `z` 3.0→3.5）后重算一次，并记录调整原因。
- 若用户反馈漏检某时间段 → 用 `--metrics` 或更严格参数复算，并对比两次事件表差异。

## 输出要求

- 必须产出 `detections.json`；向用户汇报各检测器可用性与命中点数、事件列表（ID、类型、起止时间、命中检测器、偏离倍数）。
- 所有阈值参数必须来自 `config_used`，不得口头编造参数。

## P2 动态方法计划

- 支持 `--method-plan <run_dir>/analysis_plan.json` 或 `--methods a,b` 按计划启用检测器；未传时保持原有全部可用六算法模式用于对照。
- 停用的检测器在 `detections.json` 中标记 `available=false` 与 `skipped_reason`，`enabled_methods` 记录实际启用列表；验证阶段的阈值敏感性重算使用相同启用集合。
- 序列过短、周期历史不足、Isolation Forest 样本不足或无固定阈值时，按 `flowsense-task-planning/SKILL.md` 规则停用并在报告中说明局限。
