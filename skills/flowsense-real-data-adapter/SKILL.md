---
name: flowsense-real-data-adapter
description: 当需要接入 CESNET-TimeSeries24 机构级真实网络流量数据集、按10分钟或1小时粒度转换并保留字段物理语义与来源元数据时使用。支持原始CSV结构解析、缺失/缺口/异常格式处理、确定性机构选择与字段标准化。
---

# FlowSense 真实数据集适配（CESNET-TimeSeries24）

## 目标

将 CESNET-TimeSeries24 `institutions.tar.gz` 中的机构级时间序列转换为 FlowSense 可分析的 `data.csv + metadata.json`，保留原始文件不变、保留字段物理含义和来源引用，不把 `n_flows`（IP flow 记录数）当作活跃连接数。

## 工作流

1. 原始归档由用户在授权下下载到独立真实数据目录（不打包进专家发布包）。
2. 通过 `flowsense_py` 调用 `cesnet_adapter.py`（或独立运行）：
   - `--action members --archive <institutions.tar.gz>` 检查归档目录结构；
   - `--action scan --archive ... --times-tar times.tar.gz --gran 1h --scan-out <metadata>/scan_institutions_1h.json` 扫描 1 小时粒度机构完整性与流量规模；
   - `--action scan --archive ... --times-tar times.tar.gz --gran 10m --scan-out <metadata>/scan_institutions_10m.json` 扫描 10 分钟粒度完整性（用于双粒度资格校验）；
   - `--action select --scan-in <1h扫描> --scan-10m-in <10m扫描> --selected-out ... --n 5 --days 30` 按双粒度完整性（跨度≥30天、完整度≥98%、最大缺口≤2h）+ 1h `median_bytes` 流量规模等频分层确定性选取机构（不依据检测效果）；
   - `--action convert --archive ... --times-tar ... --selection-in ... --out-root <processed> --granularities 10m,1h --days 30` 输出标准化 CSV 与 metadata。
3. 标准字段：
   - `timestamp`：来自官方 `times_10_minutes.csv` / `times_1_hour.csv`，统一为 UTC ISO 时间（10 分钟官方时间带 +02:00 偏移，转换后为 UTC）；
   - `traffic_bytes` ← `n_bytes`（区间字节数）；`packets` ← `n_packets`；`flow_records` ← `n_flows`（IP flow 记录数，非活跃连接数）；
   - 其他字段保留真实含义并标准化：`dest_asn_sum/avg/std` ← `sum/average/std_n_dest_asn`，`dest_port_sum/avg/std` ← `sum/average/std_n_dest_ports`，`dest_ip_sum/avg/std` ← `sum/average/std_n_dest_ip`，以及 `tcp_udp_ratio_packets/bytes`、`dir_ratio_packets/bytes`、`avg_flow_duration`（`avg_duration`）、`avg_ttl`。
4. 缺失值不虚构填充；负值、非法比例置为空并记录；时间缺口由 profiling 质量检查单列（如官方 1h 数据在 DST 切换处存在的单小时缺口）；metadata 记录原始列映射、语义、行数、丢弃/重复/负值/越界比例/缺失/缺口统计、实际采样间隔、Mbps/pps 换算公式、机构 ID、时间窗口、许可与引用信息。
5. 选机构时 1h 与 10m 扫描均须满足完整性要求（避免 10m 原始数据缺失机构混入）；首轮按 1h 选的机构若 10m 不完整应被剔除并重新按同一规则选取。

## 输出要求

- 每个机构每个粒度独立目录：`data.csv`、`metadata.json`；总清单位于 `manifest.json`。
- 报告示例：标明来源 CESNET-TimeSeries24、机构 ID、粒度、时间窗口、记录数、缺失与缺口；无真实标签时仅汇报检测数量、告警率、一致性、分布、耗时与典型案例，禁止虚构攻击类型或准确率。
