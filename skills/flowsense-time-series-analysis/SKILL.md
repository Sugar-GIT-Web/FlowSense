---
name: flowsense-time-series-analysis
description: 当需要分析网络流量的时间变化规律与统计特征（重采样、单位换算、趋势、日/周周期、分布形态、稳健季节性基线）时使用，通常在数据体检之后、异常检测之前调用。
---

# FlowSense 时序特征分析

## 目标

基于 `profile.json` 与 `clean.csv` 产出 `metrics.json`：统一时间网格、各指标统计特征、周期强度、单位换算口径，以及**因果稳健的季节性基线**（预期值、正常区间上下界）。

## 工作流

### 1. 执行分析

通过 `flowsense_py` 调用 `skill=flowsense-time-series-analysis`, `script=analyze.py`, `args=["--run-dir", <run_dir>]`；可选 `--metric <列名>` 只分析指定指标，`--config <cfg.json>` 覆盖参数。

### 2. 读取并解释结果

读取 `metrics.json`，向用户说明：

- `metrics.<列>.stats`：样本数、缺失、零值数、均值/中位数/标准差/分位数/偏度/峰度；
- `metrics.<列>.periodicity.phase_variance_explained`：日/周相位解释的方差比例（越高周期性越强），`autocorr_lag_day` / `autocorr_lag_week`；
- `metrics.<列>.baseline`：季节性基线方法与覆盖率（`expected_coverage`）；
- `unit_conversion`：累计计数差分、字节/区间转 Mbps、包数转 pps 的公式。

### 3. 决策规则

- `expected_coverage < 0.3`（历史不足）→ 检测阶段季节性检测器自动降级，仅依靠滚动统计与稳健统计，并在报告中说明。
- 累计计数器（`analysis_transform` 为差分）→ 所有结论基于“每区间增量”，口径需在报告中写明。
- 多指标时分别给出结论，不合并量纲不同的指标。
- 可向用户提示“该数据周期性较强/弱，建议采用何种基线”。

## 输出要求

- 必须产出 `metrics.json`（含 `timestamps`、`series`、`baseline`、`metrics`、`peak_phases`、`unit_conversion`）。
- 汇报数字直接取自 `metrics.json`，注明指标名、时间范围、单位与统计口径。
