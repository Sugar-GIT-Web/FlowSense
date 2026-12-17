---
name: flowsense-evaluation
description: 当需要生成可控合成数据集、评估异常检测效果（事件级/点级 Precision、Recall、F1、误报率、类型准确率）、运行回归测试或设计对照与消融实验时使用。
---

# FlowSense 数据集与自动化评估

## 目标

提供可重复的评估机制：12 类合成场景（固定种子）、统一事件匹配规则、脚本级回归命令，以及 A–F 对照实验协议说明。

## 脚本

| 脚本 | 作用 | 调用示例（通过 flowsense_py） |
|---|---|---|
| `generate_synthetic.py` | 生成合成数据集（`data.csv` + `truth.json`） | `--out-dir <dir> --scenarios s1_normal,s2_spikes --seeds 1000,2000` |
| `evaluate.py` | 统一评价接口：事件/点级、溯源、聚合、半合成 | `--truth <truth.json> --events <events_final.json> [--root-cause <root_cause.json>] [--background-events <背景 events_final.json>] [--incidents <events_incidents.json>] [--out <eval.json>]` |
| `run_regression.py` | 对数据根目录下全部场景依次跑 6 个阶段脚本并汇总 | `--data-root <数据根目录> --out-dir <回归输出目录>` |
| `inject_anomalies.py` | 在真实背景流量独立副本上注入半合成异常并生成 truth.json | `--input <背景 data.csv> --out-dir <目录> --types spike,drop,sustained_high,level_shift,periodic_anomaly,mixed --count-per-type 1 --strength 2.0 --duration-minutes 240 --seed 2026 --granularity 1h` |

## 合成场景（含 S13-S18 实体级溯源验证）

基础 12 场景保持不变。新增：
- `s13_single_device_spike`（S13 单设备流量突增）
- `s14_multi_device_growth`（S14 多设备同步流量增长）
- `s15_single_device_drop`（S15 单设备流量下降）
- `s16_protocol_anomaly`（S16 特定协议流量异常）
- `s17_multi_source_mixed`（S17 多源混合异常）
- `s18_normal_device_peak`（S18 正常设备业务高峰，真值事件为空）

场景具有明确设备/IP/协议归属，`traffic_bytes` 等于各 `device_*` 列之和；`truth.json` 记录异常时间、类型、来源实体、受影响设备与真实贡献度，支持种子复现；检测阶段禁止读取真值。

## 溯源贡献度评估

`evaluate.py --root-cause <root_cause.json>` 输出 `attribution`：`top1_hit_rate`、`top3_primary_hit_rate`、`top3_full_hit_rate`、`top3_mean_recall`、`contribution_mae`、`contribution_max_error`，按真值维度分别评估；保留未匹配真值与失败案例，不修改真值。

## 合成场景

`s1_normal`（纯正常）、`s2_spikes`、`s3_drops`、`s4_sustained`、`s5_periodic`、`s6_level_shift`、`s7_data_quality`（缺失/重复/乱序/负值）、`s8_mixed`（多异常叠加）、`s9_business_peak`（正常业务高峰负样本）、`s10_sweep`（强度与持续时间梯度）、`s11_cumulative`（累计计数器 + 不同单位）、`s12_short`（低样本短序列）。

种子分离：调参使用 1000–1099，最终测试使用 2000–2099；检测脚本不读取 `truth.json`。

## 评估规则（`evaluate.py` 已实现）

- **事件级一对一匹配**：时间重叠或边界间隔 ≤ max(2 个采样间隔, 真值区间 10%) 视为时间匹配，按 IoU 降序贪心一对一匹配；
- 同类型且间隔 ≤ 1 个采样点的重复告警合并后再计 FP；
- 事件级 Precision / Recall / F1、类型准确率（精确与兼容两种口径）；
- 点级 Precision / Recall / F1 与正常样本误报率（`point_fpr`）；
- 真值未匹配计 FN，预测未匹配计 FP。
- **无真实异常场景**（如 `s1_normal`、`s9_business_peak`、`s18_normal_device_peak`）：输出 `no_anomaly_scenario=true`，单独报告 `false_alarm_events`、`false_alarms_per_day`、`point_fpr`；未定义的 `event_precision/event_recall/event_f1/point_*` 记为 `null`，不得强行记为 1。
- **事件聚合指标**：`aggregation_metrics` 输出 `events_before`、`incidents_after`、`reduction`、`reduction_ratio`、`multi_event_incidents`、`avg_events_per_incident`、`max_events_in_incident`；CLI 传入 `--incidents <events_incidents.json>` 时输出 `aggregation`。
- **半合成评价**：传入 `--background-events <背景运行 events_final.json>` 时输出 `semi_synthetic`：注入事件 TP/FN/召回与分类召回；未匹配注入真值的告警区分 `background_carried_unmatched_alerts`（与背景已有告警时间重叠）与 `new_unmatched_alerts`（新增未匹配，可能包含注入引发的连锁告警或误报，不直接当作误报）；同时报告背景告警数、注入后告警数。
- **溯源指标**：`evaluate.py --root-cause <root_cause.json>` 输出 `attribution`，含 Top-1/Top-3 命中率、Top-3 平均召回、贡献度 MAE/最大误差；无真实标签或维度不可用时返回 `null` 或降级说明，不虚构。

## P3 半合成注入与正式实验准备

- `inject_anomalies.py` 只在独立副本上修改 `traffic_bytes/packets/flow_records`，保留未修改的 `background.csv`，输出 `data.csv` 与 `truth.json`（含源/注入后 SHA256、时间区间、类型、强度、持续时间、受影响指标与注入增量）。`mixed` 展开为 `spike/drop/sustained_high/periodic_anomaly` 与 `level_shift` 的组合；持久型 `level_shift` 最后调度，避免占用后续注入窗口。
- 检测、验证与溯源脚本禁止读取 `truth.json`；`truth.json` 仅在评价阶段传给 `evaluate.py`。
- 正式实验划分规范（见项目 `flowsense_p3_validation/experiments/experiment_protocol.md` 与 `formal_experiment_config.json`）：合成场景开发种子 1000–1002、验证种子 1020–1022，独立测试种子 2000–2099 冻结保留不得用于调参；真实数据每个机构 30 天窗口按时间划分 第 1–18 天开发 / 第 19–24 天验证 / 第 25–30 天独立测试（本轮未执行最终测试）。统一评价接口须覆盖单算法、融合、动态方法、消融、噪声、强度、时间、聚合与归因；无异常场景按 FPR/每日误报数单独评价。

## 对照与消融实验协议（A–F）

| 组 | 配置 | 说明 |
|---|---|---|
| A | 固定阈值算法 | 阈值在调参集选定后冻结 |
| B | 单一统计算法 | Rolling Z / MAD 二选一，按调参集选择后冻结 |
| C | Isolation Forest | 固定参数 |
| D | 固定多算法融合 | 固定检测器组合 + 固定权重一致性评分，无自适应 |
| E | Agent + Tools | 大模型自主选择算法与参数，无 Skills 知识、无动态验证 |
| F | FlowSense 完整方案 | Agent + Tools + Skills + 动态验证与溯源 |

统一指标：事件级 P/R/F1、类型准确率、点级 F1、正常误报率、平均分析时间、工具调用次数、Token 消耗（平台可获取时）、任务完成率、重复运行稳定性（3 次一致率）。

## 注意

- `run_regression.py` 是**脚本级回归测试**，只评估脚本层算法；Agent 层的端到端实验必须在真实对话中运行并单独记录，不得用脚本结果替代。
- 如实报告实验结果，不预设 Agent 方案一定优于传统算法。
- 公开数据集（CESNET-TimeSeries24、MAWILab、CIC-IDS2017 等）的适配说明见 `references/public_datasets.md`，下载与预处理按用户授权另行执行。

## P2 运行日志与性能统计

- 任务结束调用 `run_metrics.py --run-dir <run_dir> [--state-dir <state_dir>] [--task-type ...] [--agent-wall-seconds <实测值>] [--model-name <平台真实模型名>] [--token-usage <平台真实值>]`。
- 输出 `run_log.json` 与 `run_log.csv`，区分 `script_seconds_total`（脚本执行）与 `agent_wall_seconds`（Agent 端到端，仅实测提供时记录）；Token/模型/端到端耗时平台未提供时标记不可用，不估算。
