---
name: flowsense-data-profiling
description: 当用户提供或上传 CSV/Excel 网络流量数据、需要识别字段、判断指标语义（累计计数/区间流量/瞬时速率/包数/连接数）、检查缺失值/重复值/乱序/时间缺口与数据质量时使用。
---

# FlowSense 数据接入与体检

## 目标

把用户提供的 CSV/Excel 网络流量文件转换为统一的 `profile.json` 与 `clean.csv`，为后续时序分析、异常检测与溯源提供可信输入。

## 工作流

### 1. 确定输入与运行目录

- 输入文件路径来自用户上传或会话中明确给出的路径；运行目录 `--out-dir` 必须是用户工作区内的显式路径（如会话工作区下的 `flowsense_runs/<dataset_id>`）。
- 通过 `flowsense_py` 调用，参数：`skill=flowsense-data-profiling`, `script=profile.py`, `args=["--input", <file>, "--out-dir", <run_dir>]`，可选 `--config <cfg.json>`、`--dataset-id <id>`。

### 2. 读取并理解体检结果

读取 `profile.json`，重点检查：

- `field_mapping`：时间戳、设备、源/目的 IP、端口、协议、连接数、链路容量列是否识别正确；有歧义时向用户确认，不猜测。
- `metric_semantics`：每个指标列的类型与单位。`cumulative_counter` 表示累计计数器，后续分析会先一阶差分；`rate` 保持原单位；`interval_volume` 为区间字节数；`packet_count` / `connection_count` 为离散计数。
- `quality`：`missing`、`duplicates`、`time_order_violations`、`gaps`、`invalid_values`、`quality_score`、`issues`。
- `has_device / has_src_ip / has_dst_ip / has_protocol / has_connections / has_capacity`：决定溯源阶段能做哪些维度分析。
- 宽表多设备数据（多个 `device_*` 列，如 `device_core_sw_01`）会在 `field_mapping.device_columns` 列出，`has_device=true`，不作为普通流量指标参与检测，而由溯源阶段按设备列计算贡献度。

### 3. 决策规则

- 未识别到时间戳列或无数值指标列 → 脚本返回 `success=false`，停止并向用户说明缺少什么。
- `quality_score < 0.6` → 先向用户说明主要质量问题，给出“清洗后继续 / 仅分析可靠区间 / 补充数据”三个选项。
- 存在时间缺口 → 缺口会在检测阶段作为 `data_gap` 事件单列，不当作流量骤降。
- 无链路容量列 → 后续不得计算或表述“带宽利用率”。
- 负值或非数值单元格 → 脚本已置为空值并计入 `invalid_values`，需在结论中提示。

## 输出要求

- 必须产出 `profile.json` 与 `clean.csv`；回报用户时给出：行数、时间范围、采样间隔、识别出的指标及其语义、质量评分与问题清单。
- 所有数字直接引用 `profile.json` 字段，不得改写或估算。
