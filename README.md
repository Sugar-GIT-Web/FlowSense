# FlowSense —— 网络流量异常检测与智能分析专家

FlowSense 是 WorkSwarm 原生单智能体专家，面向网络流量数据体检、时序分析、多算法异常检测、交叉验证与事件聚合、同相位基线异常溯源、交互式可视化报告与自动化评估。

## 环境依赖

Python >= 3.10；核心依赖见 `requirements.txt`：`numpy`、`pandas`、`matplotlib`（PNG 图必需）、`openpyxl`（Excel 输入可选）。FlowSense 工具不会自动安装依赖，请由部署者执行 `pip install -r requirements.txt`。

## 解释器与工作区配置

不硬编码任何本机解释器路径。发现顺序：`FLOWSENSE_PYTHON` 环境变量 → 工具 `python` 参数 → `CONDA_PREFIX`/`VIRTUAL_ENV` → `sys.executable` → `PATH` 中 `python`/`python3`。`flowsense_env` 探测候选解释器依赖并返回 `recommended_python`。推荐设置：

```bash
FLOWSENSE_PYTHON=/path/to/python-with-deps
FLOWSENSE_WORKSPACE=/path/to/user/workspace
```

## 工具与安全边界

| 工具 | 说明 |
|---|---|
| `flowsense_env` | 检查 Python 依赖、字体与算法可用性 |
| `flowsense_state` | 维护数据集、计划、工件与执行追踪状态 |
| `flowsense_py` | 按白名单执行技能脚本并返回结果与产物 |

- 仅执行白名单技能脚本；拒绝路径穿越与非白名单脚本；
- `run_dir` 与 `--out-dir/--out/--run-dir` 输出路径必须位于会话工作区/`FLOWSENSE_WORKSPACE` 内（未配置时回退用户主目录）；
- 输入文件保持只读可访问，合法上传文件可正常分析；
- 解释器须为合法 Python 可执行文件并通过 `numpy/pandas` 依赖探测；工具不联网、不自动装包、不执行命令字符串。

## 技能

`flowsense-data-profiling`、`flowsense-time-series-analysis`、`flowsense-anomaly-detection`、`flowsense-result-validation`、`flowsense-root-cause-analysis`、`flowsense-visualization-report`、`flowsense-evaluation`、`flowsense-task-planning`、`flowsense-real-data-adapter`。

## 说明

- 所有数值结论由技能脚本计算并写入工件，报告数字可回溯到工件字段与 `trace.json`。
- 公开数据集不随包分发；下载与使用需遵守许可与用户授权。
- 发布包不包含缓存、临时文件、密钥或个人实验数据。
## P2 新增能力

- 新增 `flowsense-task-planning` 技能：9 类任务模式识别、结构化 `analysis_plan.json`、动态检测方法选择（`detect.py --method-plan`）与完整六算法对照模式。
- 新增 `selfcheck.py`（报告/事件/聚合/数据一致性自检）、`run_metrics.py`（`run_log.json/csv`，区分脚本耗时与 Agent 端到端耗时，未提供 Token/模型/端到端数据时标记不可用）、`paper_figures.py`（300dpi PNG/SVG/PDF 单双栏论文图及 `figures_manifest.json`）。
- HTML 报告支持深色/浅色主题、4×2 KPI、快速导航、指标中文化、体积/速率切换、无负刻度、拖拽平移、峰值吸附、自定义时间筛选、INC 聚合事件总览与联动、SVG/PNG 导出。
## P3 新增能力（真实数据、半合成与统一评价）

- 新增 `flowsense-real-data-adapter` 技能与 `cesnet_adapter.py`：适配 CESNET-TimeSeries24 机构级 `institutions.tar.gz`，支持 10 分钟与 1 小时粒度、官方时间索引转 UTC、字段语义映射（`n_flows` → `flow_records`，不作为活跃连接数）、缺失/缺口/负值/越界比例处理、双粒度完整性 + 流量规模等频分层的确定性机构选择、`data.csv + metadata.json + manifest.json` 输出。
- 新增 `flowsense-evaluation/scripts/inject_anomalies.py` 与 `flowsense_lib/semisynth.py`：在真实背景流量独立副本上注入 spike / drop / sustained_high / level_shift / periodic_anomaly / mixed 异常，支持强度、持续时间、数量、种子、粒度配置；保留 `background.csv`、`data.csv`、`truth.json`；评价区分背景已有告警（background_carried）与新增未匹配告警（new_unmatched），检测阶段不得读取 truth。
- 统一评价接口 `evaluate.py` 支持 `--truth --events [--root-cause] [--background-events] [--incidents] [--out]`，覆盖事件/点级、溯源归因、事件聚合与半合成评价；无真实异常场景单独报告 `false_alarm_events`、`false_alarms_per_day`、`point_fpr`，未定义的 Precision/Recall/F1 记为 `null` 而不是强行记为 1。
- 算法优化保留 P3 前备份与独立 before/after 结果：短期弱事件、弱单点/弱下降与业务高峰规则修正及短序列预热修正；全部 18 个开发场景回归通过，原始数据未改动。
- 公开数据集与真实分析产物不随发布包分发；无真实标签场景只汇报流量统计、周期性、检测数量、聚合与降级溯源，不虚构攻击类型或准确率。
