"""Offline interactive HTML report renderer (P2: themes, units, incidents, drag/snap, filters)."""
from __future__ import annotations

import json
from typing import Any

_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FlowSense 网络流量智能分析报告</title>
<style>
:root{--bg:#0b1220;--bg2:#0a101c;--panel:#111b2e;--panel2:#0f1729;--line:#1f2c44;--text:#e6edf7;--muted:#8aa0bd;--accent:#3b82f6;--cyan:#22d3ee;--green:#34d399;--amber:#fbbf24;--red:#f87171;--purple:#a78bfa;--grid:#1b2942;--axis:#7f96b5;--ctl:#0d1930;--th:#0f1c33;--hover:#15243d;--tipbg:#0b1526ee;--tipbd:#2b4266;--series:#3b82f6;--base:#22d3ee;--band:#334155;}
html[data-theme="paper"]{--bg:#ffffff;--bg2:#f7f9fc;--panel:#ffffff;--panel2:#f8fafc;--line:#d7e0ea;--text:#1e293b;--muted:#64748b;--accent:#1f4e79;--cyan:#0e7490;--green:#15803d;--amber:#b45309;--red:#b91c1c;--purple:#6d28d9;--grid:#e2e8f0;--axis:#475569;--ctl:#ffffff;--th:#eef4fa;--hover:#f1f5f9;--tipbg:#ffffffef;--tipbd:#94a3b8;--series:#1f4e79;--base:#c55a11;--band:#9fb8cf;}
*{box-sizing:border-box}
body{margin:0;background:linear-gradient(180deg,var(--bg),var(--bg2) 420px);color:var(--text);font-family:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC","Segoe UI",sans-serif;font-size:14px;line-height:1.55}
header{padding:20px 28px 14px;border-bottom:1px solid var(--line);display:flex;flex-wrap:wrap;gap:14px;align-items:center;justify-content:space-between;background:var(--panel)}
header h1{margin:0;font-size:21px;letter-spacing:.5px}
header h1 span{color:var(--cyan)}
.badge{display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;background:var(--panel2);color:var(--text);border:1px solid var(--line);margin-right:8px}
.badge.warn{color:var(--amber);border-color:var(--amber)}
.quicknav{position:sticky;top:0;z-index:50;display:flex;flex-wrap:wrap;gap:6px;padding:8px 28px;background:var(--panel);border-bottom:1px solid var(--line);box-shadow:0 2px 8px #0002}
.quicknav a{color:var(--muted);text-decoration:none;font-size:12px;padding:4px 9px;border:1px solid var(--line);border-radius:999px;background:var(--panel2)}
.quicknav a:hover{color:var(--text);border-color:var(--accent)}
main{padding:20px 28px 60px;max-width:1560px;margin:0 auto}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:18px}
@media(max-width:1050px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.kpis{grid-template-columns:1fr}}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px;min-height:104px}
.kpi .label{color:var(--muted);font-size:12px;margin-bottom:6px}
.kpi .value{font-size:24px;font-weight:700;color:var(--text);line-height:1.25}
.kpi .sub{color:var(--muted);font-size:12px;margin-top:5px}
.section{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:18px;scroll-margin-top:64px}
.section h2{margin:2px 0 10px;font-size:15px;color:var(--text);font-weight:600;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.section h2 small{color:var(--muted);font-weight:400;font-size:12px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(460px,1fr));gap:18px}
.grid3{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px}
.toolbar button,.toolbar select,.toolbar input{background:var(--ctl);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 10px;font-size:13px}
.toolbar button{cursor:pointer}
.toolbar button:hover{border-color:var(--accent)}
.chart{position:relative;width:100%}
.chart svg{display:block;width:100%;height:auto;cursor:grab;user-select:none;touch-action:none}
.chart svg.dragging{cursor:grabbing}
.tip{position:fixed;pointer-events:none;background:var(--tipbg);border:1px solid var(--tipbd);border-radius:8px;padding:8px 10px;font-size:12px;line-height:1.6;z-index:99;display:none;max-width:360px;box-shadow:0 6px 24px #0006;color:var(--text)}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:var(--muted);margin-top:6px}
.legend i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:5px;vertical-align:middle}
.tablewrap{overflow:auto;max-height:460px;border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap}
th{position:sticky;top:0;background:var(--th);cursor:pointer;color:var(--muted);font-weight:600;user-select:none}
th:hover{color:var(--text)}
tbody tr{cursor:pointer}
tbody tr:hover{background:var(--hover)}
tbody tr.selected{background:var(--hover);outline:1px solid var(--accent);outline-offset:-1px}
.sev-high{color:var(--red);font-weight:700}.sev-medium{color:var(--amber)}.sev-low{color:var(--cyan)}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;background:var(--panel2);border:1px solid var(--line);color:var(--text);font-size:12px;margin-right:4px}
.detail{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:14px;margin-top:12px}
.detail h3{margin:0 0 8px;font-size:14px;color:var(--text)}
.detail h4{margin:14px 0 6px;font-size:13px;color:var(--cyan)}
.detail ul{margin:4px 0;padding-left:18px;line-height:1.8}
.tag-fact{color:var(--green)}.tag-inf{color:var(--amber)}.tag-hyp{color:var(--purple)}
.advice li{line-height:1.9}
.placeholder{color:var(--muted);padding:26px;text-align:center;border:1px dashed var(--line);border-radius:10px}
.heat-cell{stroke:var(--panel);stroke-width:1}
.matrix{display:inline-block;border-collapse:collapse}
.matrix td,.matrix th{text-align:center;padding:5px 8px;border:1px solid var(--line);font-size:12px;cursor:default}
.hit{background:var(--accent);color:#fff;border-radius:4px}
.miss{background:var(--panel2);color:var(--muted)}
.small{color:var(--muted);font-size:12px}
footer{color:var(--muted);font-size:12px;text-align:center;padding:10px 0 30px}
.replay-controls{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:8px}
.replay-controls input[type=range]{flex:1;min-width:240px;accent-color:var(--cyan)}
.btn{padding:6px 14px;border-radius:8px;background:var(--ctl);border:1px solid var(--line);color:var(--text);cursor:pointer}
.btn:hover{border-color:var(--accent)}
.mini-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:12px}
@media(max-width:800px){.mini-stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
.mini-stat{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.mini-stat b{display:block;font-size:20px;margin-top:2px}
.zoom-gallery{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px}
.zoom-card{border:1px solid var(--line);border-radius:10px;padding:8px;background:var(--panel2)}
.zoom-card img{width:100%;height:auto;display:block;border-radius:6px;background:#fff}
.zoom-card .cap{font-size:12px;color:var(--muted);margin-top:4px}
.incident-detail table{font-size:12px}
.axis-text{fill:var(--axis)} .grid-line{stroke:var(--grid)} .chart-ylabel{fill:var(--muted);font-size:11px}
.hover-line{stroke:var(--cyan);stroke-width:1;stroke-dasharray:3 3;pointer-events:none}.hover-dot{fill:var(--cyan);stroke:var(--panel);stroke-width:1;pointer-events:none}
.inc-link{color:var(--accent);cursor:pointer;text-decoration:underline;background:none;border:0;padding:0;font:inherit}
@media(max-width:700px){main{padding:14px}.grid2{grid-template-columns:1fr}.quicknav{padding:8px 14px}}
</style>
</head>
<body>
<header>
  <div>
    <h1>FlowSense <span>网络流量智能分析报告</span></h1>
    <div style="margin-top:8px">
      <span class="badge" id="badge-mode">历史数据回放 · 离线结果回放</span>
      <span class="badge" id="badge-dataset"></span>
      <span class="badge" id="badge-generated"></span>
    </div>
  </div>
  <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
    <button class="btn" id="btn-theme">切换浅色论文主题</button>
    <div class="small" style="text-align:right;line-height:1.7">所有数值来自本次运行工件，可回溯<br>算法一致性评分为证据支持度，非概率</div>
  </div>
</header>
<nav class="quicknav" id="quicknav">
  <a href="#sec-overview">核心指标</a><a href="#sec-incidents">网络事件总览</a><a href="#sec-trend">总流量趋势</a>
  <a href="#sec-replay">历史回放</a><a href="#sec-charts">统计图表</a><a href="#sec-matrix">算法矩阵</a>
  <a href="#sec-events">异常事件表</a><a href="#sec-ai">AI 结论</a>
</nav>
<main>
  <div class="kpis" id="kpis"></div>
  <section class="section" id="sec-overview">
    <h2>1. 核心指标概览 <small>数据质量评分、检测与聚合统计</small></h2>
    <div class="small" id="overview-note"></div>
  </section>

  <section class="section" id="sec-incidents">
    <h2>2. 网络异常事件总览 <small>跨指标聚合：原始告警 → INC 网络事件</small></h2>
    <div class="mini-stats" id="incident-stats"></div>
    <div class="grid2">
      <div><div class="small" style="margin-bottom:4px">聚合前后告警数量对比</div><div class="chart" id="chart-incident-counts"></div></div>
      <div><div class="small" style="margin-bottom:4px">异常严重程度分布</div><div class="chart" id="chart-severity"></div></div>
    </div>
    <div class="detail">
      <h4>多指标异常关联图（行=INC 网络事件，列=指标）</h4>
      <div id="chart-association"></div>
    </div>
    <div class="tablewrap" style="max-height:300px;margin-top:10px">
      <table id="incidents-table">
        <thead><tr><th>网络事件ID</th><th>主要类型</th><th>严重程度</th><th>关联指标</th><th>原始事件</th><th>开始时间</th><th>结束时间</th><th>一致性评分</th></tr></thead>
        <tbody></tbody>
      </table>
    </div>
    <div class="detail incident-detail" id="incident-detail"><span class="small">点击上方 INC 网络事件查看关联原始事件、严重程度、异常证据与溯源结果。</span></div>
  </section>

  <section class="section" id="sec-trend">
    <h2>3. 网络总流量变化趋势 <small>滚轮缩放、拖拽平移、峰值吸附、时间筛选</small></h2>
    <div class="toolbar">
      <select id="metric-select"></select>
      <select id="unit-mode"><option value="volume">流量体积</option><option value="rate">平均速率/包速率</option></select>
      <button id="btn-reset-zoom">重置缩放</button>
      <button id="btn-zoom-day">聚焦首个异常</button>
      <label class="small">开始 <input type="datetime-local" id="time-start"></label>
      <label class="small">结束 <input type="datetime-local" id="time-end"></label>
      <button id="btn-apply-range">应用时间筛选</button>
      <button id="btn-reset-range">清除筛选</button>
      <button id="btn-export-svg">导出SVG</button>
      <button id="btn-export-png">导出PNG</button>
      <span class="small" id="trend-note">提示：悬停查看数值；点击异常标记查看详情；拖拽平移</span>
    </div>
    <div class="chart" id="chart-trend"></div>
    <div class="legend">
      <span><i style="background:var(--series)"></i>实际观测</span>
      <span><i style="background:var(--base)"></i>同相位历史基线</span>
      <span><i style="background:var(--band)"></i>正常基线带（负值仅展示层截断）</span>
      <span><i style="background:#ef4444"></i>高等级异常区间</span>
      <span><i style="background:#f59e0b"></i>中/低等级异常区间</span>
    </div>
    <div id="zoom-gallery-wrap" style="margin-top:14px">
      <h2 style="font-size:14px;margin:10px 0 8px">典型异常局部放大图</h2>
      <div class="zoom-gallery" id="zoom-gallery"></div>
    </div>
  </section>

  <section class="section" id="sec-replay">
    <h2>4. 历史数据回放 <small>按时间顺序回放，异常标记在起始时间与真实极值点均到达后出现</small></h2>
    <div class="chart" id="chart-replay"></div>
    <div class="replay-controls">
      <button class="btn" id="rp-play">▶ 播放</button>
      <button class="btn" id="rp-replay">重新播放</button>
      <select id="rp-speed" style="background:var(--ctl);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 10px">
        <option value="1">1×</option><option value="2">2×</option><option value="4">4×</option><option value="8">8×</option><option value="16">16×</option>
      </select>
      <input type="range" id="rp-progress" min="0" max="100" value="0">
      <span class="small" id="rp-time"></span>
    </div>
    <div class="small" id="rp-note" style="margin-top:6px"></div>
  </section>

  <section id="sec-charts">
    <div class="grid2">
      <div class="section"><h2>5. 异常类型分布</h2><div class="chart" id="chart-types"></div></div>
      <div class="section"><h2>6. 异常严重程度分布</h2><div class="chart" id="chart-severity2"></div></div>
    </div>
    <div class="grid2">
      <div class="section"><h2>7. 流量时间热力图 <small>星期 × 小时 平均流量</small></h2><div class="chart" id="chart-heatmap"></div></div>
      <div class="section"><h2>8. 协议流量分布 <small>字段可用时展示</small></h2><div class="chart" id="chart-protocol"></div></div>
    </div>
    <div class="grid2">
      <div class="section"><h2>9. 设备/地址贡献度排名 <small>按事件 Top1 维度贡献</small></h2><div class="chart" id="chart-contrib"></div></div>
      <div class="section"><h2>10. 聚合前后告警数量</h2><div class="chart" id="chart-incident-counts2"></div></div>
    </div>
  </section>

  <section class="section" id="sec-matrix">
    <h2>11. 多算法检测结果矩阵 <small>事件 × 检测器（■ 命中 / □ 未命中）</small></h2>
    <div class="tablewrap" style="max-height:360px"><div id="matrix-wrap" style="padding:8px"></div></div>
  </section>

  <section class="section" id="sec-events">
    <h2>12. 异常事件表 <small>支持筛选、搜索、排序、时间范围与联动</small></h2>
    <div class="toolbar">
      <select id="f-type"><option value="">全部类型</option></select>
      <select id="f-sev"><option value="">全部等级</option><option value="high">高 (high)</option><option value="medium">中 (medium)</option><option value="low">低 (low)</option></select>
      <input id="f-search" placeholder="搜索事件ID / 指标 / 证据关键词" style="min-width:220px">
      <span class="small" id="table-count"></span>
      <span class="small" id="time-range-label"></span>
    </div>
    <div class="tablewrap">
      <table id="events-table">
        <thead><tr>
          <th data-key="event_id">事件ID</th><th data-key="incident_id">网络事件</th><th data-key="anomaly_type">类型</th><th data-key="start_time">开始时间</th>
          <th data-key="end_time">结束时间</th><th data-key="metric">指标</th><th data-key="observed_peak">观测峰值</th>
          <th data-key="baseline_value">基线均值</th><th data-key="deviation_ratio" title="观测峰值/基线均值（下降事件为基线均值/观测谷值）">峰值/基线均值倍数</th><th data-key="severity">等级</th>
          <th data-key="evidence_support_score">一致性评分</th><th data-key="detectors">命中检测器</th>
        </tr></thead>
        <tbody></tbody>
      </table>
    </div>
    <div class="detail" id="event-detail"><span class="small">点击事件表某一行，或点击趋势图中的异常标记查看详情。</span></div>
  </section>

  <section class="section" id="sec-ai">
    <h2>13. AI 分析结论与优化建议</h2>
    <div class="grid3">
      <div class="detail"><h3><span class="tag-fact">● 观测事实</span></h3><ul id="facts"></ul></div>
      <div class="detail"><h3><span class="tag-inf">● 统计推断</span></h3><ul id="inferences"></ul></div>
      <div class="detail"><h3><span class="tag-hyp">● 待验证假设</span></h3><ul id="hypotheses"></ul></div>
    </div>
    <div class="detail"><h3>优化建议</h3><ol class="advice" id="advice"></ol></div>
  </section>
  <footer>FlowSense · WorkSwarm 原生单智能体 · 生成时间 <span id="foot-gen"></span></footer>
</main>
<div class="tip" id="tip"></div>
<script id="flowsense-data" type="application/json">__DATA_JSON__</script>
<script>
const DATA = JSON.parse(document.getElementById('flowsense-data').textContent);
const TIP = document.getElementById('tip');
const fmt = (v,d=2) => { if(v===null||v===undefined||Number.isNaN(v)) return '-'; const a=Math.abs(v); if(a>=1e9) return (v/1e9).toFixed(2)+'G'; if(a>=1e6) return (v/1e6).toFixed(2)+'M'; if(a>=1e4) return (v/1e3).toFixed(1)+'k'; return (Math.round(v*Math.pow(10,d))/Math.pow(10,d)).toString(); };
const fmtInt = v => (v===null||v===undefined)?'-':Number(v).toLocaleString('zh-CN');
const fmtBytes = (v,d=2) => { if(v===null||v===undefined||Number.isNaN(v)) return '-'; const a=Math.abs(v); if(a>=1e12) return (v/1e12).toFixed(d)+' TB'; if(a>=1e9) return (v/1e9).toFixed(d)+' GB'; if(a>=1e6) return (v/1e6).toFixed(d)+' MB'; if(a>=1e3) return (v/1e3).toFixed(1)+' KB'; return Math.round(v)+' B'; };
const esc = s => String(s??'').replace(/[&<>"]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const showTip = (e, html) => { TIP.innerHTML = html; TIP.style.display='block'; TIP.style.left = Math.min(e.clientX+14, window.innerWidth-380)+'px'; TIP.style.top = Math.min(e.clientY+14, window.innerHeight-160)+'px'; };
const hideTip = () => { TIP.style.display='none'; };
const fmtTime = (ms, opts) => new Date(ms).toLocaleString('zh-CN', Object.assign({hour12:false}, opts||{}));
const TYPE_CN = {spike:'突增', drop:'骤降', sustained_high:'持续高负载', periodic_anomaly:'周期异常', level_shift:'水平漂移', data_gap:'数据缺口', point_outlier:'点离群'};
const SEV_CN = {high:'高', medium:'中', low:'低'};
const METRIC_CN = {traffic_bytes:'流量体积', packets:'数据包数', connections:'活跃连接数'};
const metricLabel = m => METRIC_CN[m] || String(m).replace(/^dev_/,'设备流量 ').replace(/^device_/,'设备 ');
function semanticOf(m){ return ((DATA.meta&&DATA.meta.metric_semantics)||{})[m] || {}; }
let UNIT_MODE='volume';
function unitConfig(m, mode){
  const sem=semanticOf(m), typ=sem.type, interval=Number((DATA.meta&&DATA.meta.interval_seconds)||300);
  if(typ==='interval_volume' || typ==='cumulative_counter'){
    if(mode==='rate'){ const f=8/(interval*1e6); return {factor:f,label:'平均速率 (Mbps)',format:v=>fmt(v,3)+' Mbps',up:true}; }
    return {factor:1,label:'区间流量 (Bytes/区间)',format:v=>fmtBytes(v,2),up:false};
  }
  if(typ==='packet_count'){
    if(mode==='rate'){ const f=1/Math.max(interval,1); return {factor:f,label:'包速率 (pps)',format:v=>fmt(v,3)+' pps',up:false}; }
    return {factor:1,label:'包数 (packets/区间)',format:v=>fmtInt(v),up:false};
  }
  if(typ==='packet_rate') return {factor:1,label:'包速率 (pps)',format:v=>fmt(v,3)+' pps',up:false};
  if(typ==='rate') return {factor:1,label:sem.unit||'Mbps',format:v=>fmt(v,3)+' '+(sem.unit||''),up:false};
  if(typ==='connection_count') return {factor:1,label:'连接数量',format:v=>fmtInt(v),up:false};
  if(typ==='ratio') return {factor:1,label:sem.unit||'比例',format:v=>fmt(v,3)+' '+(sem.unit||''),up:false};
  return {factor:1,label:sem.unit||'原值',format:v=>fmt(v,3),up:false};
}
function chartInstances(){ return window.__charts || (window.__charts=[]); }
function registerChart(c){ chartInstances().push(c); return c; }

function initHeader(){
  const m = DATA.meta;
  document.getElementById('badge-dataset').textContent = '数据集 ' + (m.dataset_id||'-');
  document.getElementById('badge-generated').textContent = '生成 ' + (m.generated_at||'').slice(0,19).replace('T',' ');
  document.getElementById('badge-mode').textContent = '历史数据回放 · ' + (DATA.replay_mode==='online_causal' ? '在线检测回放（仅用当前及之前数据）' : '离线结果回放');
  if(DATA.replay_mode!=='online_causal'){ document.getElementById('badge-mode').classList.add('warn'); }
  document.getElementById('rp-note').textContent = DATA.replay_mode==='online_causal' ? '说明：检测算法仅使用当前时刻及之前的数据，无未来信息泄漏。' : '说明：当前为历史数据回放，展示离线检测结果；异常标记仅在其起始时间及真实极值点均已到达后出现，用于演示，不代表在线检测时延。';
  document.getElementById('foot-gen').textContent = (m.generated_at||'').slice(0,19).replace('T',' ');
  document.getElementById('overview-note').textContent = '时间范围 ' + (m.time_range?.start||'-') + ' ~ ' + (m.time_range?.end||'-') + '，采样间隔 ' + m.interval_seconds + ' 秒，清洗后 ' + fmtInt(m.rows_clean) + ' 行，指标：' + (m.metrics||[]).map(metricLabel).join('、');
  const saved = localStorage.getItem('flowsense_theme');
  if(saved === 'paper'){ document.documentElement.dataset.theme = 'paper'; document.getElementById('btn-theme').textContent='切换深色演示主题'; }
}
function initKpis(){
  const k = DATA.kpis, interval=Number(DATA.meta.interval_seconds||300), n=Math.max((DATA.timestamps_ms||[]).length,1);
  const primary = k.primary_metric || (DATA.metrics||[])[0];
  const uc = unitConfig(primary, UNIT_MODE);
  const totalVol = k.total_volume;
  const avgMbps = (totalVol!==null && totalVol!==undefined) ? totalVol*8/(n*interval*1e6) : null;
  const mainValue = UNIT_MODE==='rate' ? (avgMbps===null?'-':(avgMbps.toFixed(3)+' Mbps')) : fmtBytes(totalVol,2);
  const mainLabel = UNIT_MODE==='rate' ? '平均传输速率' : '总流量';
  const peakVal = k.peak_value===null||k.peak_value===undefined ? null : k.peak_value*uc.factor;
  const incN = (DATA.incident_counts&&DATA.incident_counts.incidents_after!==undefined)?DATA.incident_counts.incidents_after:(k.n_incidents??0);
  const incBefore = (DATA.incident_counts&&DATA.incident_counts.events_before!==undefined)?DATA.incident_counts.events_before:k.n_events;
  const ratio = incBefore>0 ? ((incBefore-incN)/incBefore*100).toFixed(1) : '0.0';
  const items = [
    [mainLabel, mainValue, '指标 ' + metricLabel(primary) + ' · 采样间隔 ' + interval + ' 秒'],
    ['峰值流量', peakVal===null?'-':uc.format(peakVal), '出现于 ' + (k.peak_time||'-').slice(0,19).replace('T',' ')],
    ['最终异常事件', fmtInt(k.n_events), '候选 ' + k.n_candidates + ' · 过滤 ' + k.n_filtered + ' · 业务高峰 ' + k.n_business_peaks],
    ['网络聚合事件', fmtInt(incN), '原始告警 ' + incBefore + ' → 聚合 ' + incN + ' · 压缩 ' + ratio + '%'],
    ['高等级事件', fmtInt(k.n_high), '等级由峰值/基线均值倍数与持续点数决定'],
    ['高一致性评分事件', fmtInt(k.n_high_conf), '评分 ≥ ' + k.high_score + '（证据支持度）'],
    ['数据质量评分', ((Number(k.quality_score)*100)||0).toFixed(1)+'%', '问题 ' + k.n_quality_issues + ' 项 · 缺口 ' + k.n_gaps + ' 处'],
    ['时间缺口 / 可用算法', fmtInt(k.n_gaps) + ' / ' + fmtInt(k.n_algorithms), '缺失点 ' + k.n_missing_points + ' · 算法数 ' + k.n_algorithms]
  ];
  document.getElementById('kpis').innerHTML = items.map(x=>`<div class="kpi"><div class="label">${esc(x[0])}</div><div class="value">${esc(x[1])}</div><div class="sub">${esc(x[2])}</div></div>`).join('');
}

class LineChart{
  constructor(el, cfg){
    this.el = el; this.cfg = cfg; this.state = {s:0, e:Math.max((cfg.x.length-1),1)}; this.cursor = null;
    this.svg = null; this.replayMode = !!cfg.replayMode; this._drag = null; this._dragMoved = false; this._hoverIndex = null;
    el.addEventListener('wheel', ev=>this.onWheel(ev), {passive:false});
    window.addEventListener('mousemove', ev=>this.onDragMove(ev));
    window.addEventListener('mouseup', ()=>{ if(this._drag){ this._dragMoved = this._drag.moved; this._drag=null; if(this.svg){ const r=this.svg.getBoundingClientRect(); if(evOutside(this.lastEv, r)) this._dragMoved=false; } } });
    function evOutside(e, r){ return !e || e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom; }
    window.addEventListener('resize', ()=>this.render());
    registerChart(this);
  }
  setCursor(c){ this.cursor = c; this.render(); }
  resetZoom(){ this.state.s = 0; this.state.e = Math.max(this.cfg.x.length-1,1); this.render(); }
  zoomTo(i0, i1){ const n=this.cfg.x.length; const pad=Math.max(6, Math.round((i1-i0)*0.3)); this.state.s=Math.max(0,i0-pad); this.state.e=Math.min(n-1,i1+pad); this.render(); }
  setRange(i0, i1){ const n=this.cfg.x.length; let s=Math.max(0,Math.min(n-1,Math.round(i0))); let e=Math.max(s+1,Math.min(n-1,Math.round(i1))); this.state.s=s; this.state.e=e; this.render(); }
  onWheel(ev){
    ev.preventDefault(); const n=this.cfg.x.length; const s=this.state.s, e=this.state.e; const span=e-s; if(span<6) return;
    const rect=this.el.getBoundingClientRect(); const ratio=Math.min(1,Math.max(0,(ev.clientX-rect.left)/rect.width));
    const factor=ev.deltaY>0?1.25:0.8; let ns=Math.round(s+span*ratio*(1-factor)); let ne=Math.round(ns+span*factor);
    ns=Math.max(0,ns); ne=Math.min(n-1,ne); if(ne-ns<5) return; this.state.s=ns; this.state.e=ne; this.render();
  }
  onDragStart(ev){
    if(!this.svg) return; const r=this.svg.getBoundingClientRect();
    this._drag={x:ev.clientX,s:this.state.s,e:this.state.e,w:r.width,moved:false}; this._dragMoved=false;
    this.svg.classList.add('dragging'); ev.preventDefault();
  }
  onDragMove(ev){
    this.lastEv=ev; if(!this._drag) return;
    const dx=ev.clientX-this._drag.x; if(Math.abs(dx)>3) this._drag.moved=true; if(!this._drag.moved) return;
    const span=this._drag.e-this._drag.s, n=this.cfg.x.length; const delta=Math.round(-dx/Math.max(this._drag.w,1)*span);
    let ns=this._drag.s+delta; ns=Math.max(0,Math.min(n-1-span,ns)); const ne=ns+span;
    if(ns!==this.state.s || ne!==this.state.e){ this.state.s=ns; this.state.e=ne; this.render(); }
  }
  render(){
    const W=Math.max(this.el.clientWidth,520), H=this.cfg.height||380; const pad={l:78,r:22,t:24,b:48}; const pw=W-pad.l-pad.r, ph=H-pad.t-pad.b;
    const x=this.cfg.x, rawSer=this.cfg.series, s=this.state.s, e=this.state.e; const tf=this.cfg.transform||(v=>v); const fmtV=this.cfg.format||fmt;
    const ok=v=>v!==null&&v!==undefined&&!Number.isNaN(v);
    const ser=rawSer.map(l=>({...l, data:l.data.map(v=>ok(v)?tf(v):null)}));
    const bandRaw=this.cfg.band||{}; const band={expected:bandRaw.expected?bandRaw.expected.map(v=>ok(v)?tf(v):null):undefined, lower:bandRaw.lower?bandRaw.lower.map(v=>ok(v)?tf(v):null):undefined, upper:bandRaw.upper?bandRaw.upper.map(v=>ok(v)?tf(v):null):undefined};
    const nVis=Math.max(0,e-s+1);
    let seriesMin=Infinity, seriesMax=-Infinity;
    for(let i=s;i<=e;i++){ for(const line of ser){ const v=line.data[i]; if(!ok(v)) continue; if(v<seriesMin) seriesMin=v; if(v>seriesMax) seriesMax=v; } }
    const nonNegative = isFinite(seriesMin) && seriesMin>=0;
    let dataMin=isFinite(seriesMin)?seriesMin:0, dataMax=isFinite(seriesMax)?seriesMax:1;
    for(const key of ['expected','lower','upper']){ const arr=band[key]; if(!arr) continue; for(let i=s;i<=e;i++){ let v=arr[i]; if(!ok(v)) continue; if(nonNegative && v<0) v=0; if(v<dataMin) dataMin=v; if(v>dataMax) dataMax=v; } }
    if(dataMax===dataMin) dataMax=dataMin+1;
    const ypad=(dataMax-dataMin)*0.08; let ymin=nonNegative?Math.max(0,dataMin-ypad):dataMin-ypad; let ymax=dataMax+ypad;
    let used;
    if(nVis<=20000){ used=[]; for(let i=s;i<=e;i++) used.push(i); }
    else{
      const forced=new Set(); const addF=idx=>{ if(idx===null||idx===undefined) return; const v=Math.round(Number(idx)); if(v>=s&&v<=e) forced.add(v); };
      for(const ev of (this.cfg.events||[])){ if(ev.end_index<s||ev.start_index>e) continue; const pk=ev.peak_index??ev.start_index; [ev.start_index,ev.end_index,pk].forEach(k=>{addF(k);addF(k-1);addF(k+1);}); }
      for(const gap of (this.cfg.gaps||[])){ [gap.start_index,gap.end_index].forEach(k=>{addF(k);addF(k-1);addF(k+1);}); }
      for(const line of ser){ let iMin=-1,iMax=-1,vMin=Infinity,vMax=-Infinity; for(let i=s;i<=e;i++){ const v=line.data[i]; if(!ok(v)) continue; if(v<vMin){vMin=v;iMin=i;} if(v>vMax){vMax=v;iMax=i;} } if(iMin>=0) forced.add(iMin); if(iMax>=0) forced.add(iMax); }
      const B=900, bucket=Math.max(1,Math.ceil(nVis/B)); const picked=new Set();
      for(let start=s;start<=e;start+=bucket){ const end=Math.min(e,start+bucket-1); let iMin=-1,iMax=-1,vMin=Infinity,vMax=-Infinity; for(let i=start;i<=end;i++){ for(const line of ser){ const v=line.data[i]; if(!ok(v)) continue; if(v<vMin){vMin=v;iMin=i;} if(v>vMax){vMax=v;iMax=i;} } for(const key of ['lower','upper']){ const arr=band[key]; if(!arr) continue; const v=arr[i]; if(!ok(v)) continue; if(v<vMin){vMin=v;iMin=i;} if(v>vMax){vMax=v;iMax=i;} } } picked.add(start); picked.add(end); if(iMin>=0) picked.add(iMin); if(iMax>=0) picked.add(iMax); }
      for(const idx of forced) picked.add(idx); used=Array.from(picked).sort((a,b)=>a-b);
    }
    const X=i=>pad.l+((i-s)/Math.max(e-s,1))*pw; const Y=v=>pad.t+ph-((v-ymin)/(ymax-ymin))*ph;
    const parts=[];
    for(let g=0;g<=4;g++){ const val=ymin+(ymax-ymin)*g/4; const y=Y(val); parts.push(`<line class="grid-line" x1="${pad.l}" y1="${y}" x2="${pad.l+pw}" y2="${y}"/>`); parts.push(`<text class="axis-text" x="${pad.l-8}" y="${y+4}" text-anchor="end">${esc(this.cfg.formatTick?this.cfg.formatTick(val):fmtV(val))}</text>`); }
    const nticks=Math.min(8,Math.max(2,Math.floor(pw/140)));
    for(let t=0;t<=nticks;t++){ const i=Math.round(s+(e-s)*t/nticks); const xx=X(i); const d=new Date(x[i]); const showDate=(x[e]-x[s])>86400000*1.5; parts.push(`<line class="grid-line" x1="${xx}" y1="${pad.t}" x2="${xx}" y2="${pad.t+ph}"/>`); parts.push(`<text class="axis-text" x="${xx}" y="${H-14}" text-anchor="middle">${showDate?(d.getMonth()+1)+'/'+d.getDate()+' '+String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0'):String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0')}</text>`); }
    if(this.cfg.unitLabel) parts.push(`<text class="chart-ylabel" x="${pad.l}" y="14">${esc(this.cfg.unitLabel)}</text>`);
    if(band.upper && band.lower){ const up=[],lo=[]; for(const i of used){ const u=band.upper[i], l=band.lower[i]; if(ok(u)&&ok(l)){ const uu=nonNegative?Math.max(u,0):u, ll=nonNegative?Math.max(l,0):l; up.push([X(i),Y(Math.max(uu,ymin))]); lo.push([X(i),Y(Math.max(ll,ymin))]); } } if(up.length>1){ const pts=up.concat(lo.reverse()).map(p=>p[0].toFixed(1)+','+p[1].toFixed(1)).join(' '); parts.push(`<polygon points="${pts}" fill="var(--band)" fill-opacity="0.28" stroke="none"/>`); } }
    for(const ev of (this.cfg.events||[])){ if(ev.end_index<s||ev.start_index>e) continue; const x0=X(Math.max(s,ev.start_index)), x1=X(Math.min(e,Math.max(ev.end_index,ev.start_index+1))); const col=ev.severity==='high'?'#ef4444':'#f59e0b'; parts.push(`<rect x="${x0}" y="${pad.t}" width="${Math.max(x1-x0,3)}" height="${ph}" fill="${col}" fill-opacity="0.13"/>`); }
    for(const line of ser){ let d='',pen=false; for(const i of used){ const v=line.data[i]; if(!ok(v)){pen=false;continue;} const xp=X(i), yp=Y(v); d+=(pen?'L':'M')+xp.toFixed(1)+','+yp.toFixed(1); pen=true; } parts.push(`<path d="${d}" fill="none" stroke="${line.color||'var(--series)'}" stroke-width="${line.width||1.8}" stroke-linejoin="round" stroke-linecap="round"${line.dash?` stroke-dasharray="${line.dash}"`:''}/>`); }
    for(const ev of (this.cfg.events||[])){ if(ev.end_index<s||ev.start_index>e) continue; const pk=ev.peak_index??ev.start_index; if(pk<s||pk>e) continue; const v=ser[0].data[pk]; if(!ok(v)) continue; const col=ev.severity==='high'?'#ef4444':'#f59e0b'; parts.push(`<path d="M${X(pk)},${Y(v)-11} l6,11 l-12,0 z" fill="${col}" stroke="var(--panel)" stroke-width="1" style="cursor:pointer" data-ev="${esc(ev.event_id)}"/>`); }
    if(this.cursor!==null && this.cursor>=s && this.cursor<=e){ const xx=X(this.cursor); parts.push(`<line x1="${xx}" y1="${pad.t}" x2="${xx}" y2="${pad.t+ph}" stroke="var(--cyan)" stroke-width="1.5" stroke-dasharray="4 3"/>`); }
    const svg=`<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" preserveAspectRatio="xMidYMid meet" data-l="${pad.l}" data-pw="${pw}" data-s="${s}" data-e="${e}" data-ymin="${ymin}" data-ymax="${ymax}" data-nvis="${nVis}" data-nrender="${used.length}" data-nonnegative="${nonNegative}">${parts.join('')}<line class="hover-line" id="hover-line" x1="0" x2="0" y1="0" y2="0" style="display:none"/><circle class="hover-dot" id="hover-dot" cx="0" cy="0" r="3.5" style="display:none"/></svg>`;
    this.el.innerHTML=svg; this.svg=this.el.querySelector('svg');
    this.svg.addEventListener('mousedown', ev=>this.onDragStart(ev));
    this.svg.addEventListener('mousemove', ev=>this.onMove(ev,pad,pw,X,s,e,W,H,ser,band));
    this.svg.addEventListener('mouseleave', ()=>{ hideTip(); this._hoverIndex=null; this._updateHoverDom(); });
    this.svg.querySelectorAll('[data-ev]').forEach(n=>n.addEventListener('click', ev=>{ ev.stopPropagation(); if(this._dragMoved){ this._dragMoved=false; return; } if(this.cfg.onEventClick) this.cfg.onEventClick(n.getAttribute('data-ev')); }));
  }
  _updateHoverDom(idx, px, py){
    if(!this.svg) return; const line=this.svg.querySelector('#hover-line'), dot=this.svg.querySelector('#hover-dot');
    if(line && dot){ if(idx===null||idx===undefined){ line.style.display='none'; dot.style.display='none'; } else { line.setAttribute('x1',px); line.setAttribute('x2',px); line.setAttribute('y1',this._plotTop||24); line.setAttribute('y2',(this._plotTop||24)+(this._plotH||300)); line.style.display='block'; if(py!==null&&py!==undefined){ dot.setAttribute('cx',px); dot.setAttribute('cy',py); dot.style.display='block'; } else dot.style.display='none'; } }
  }
  onMove(ev,pad,pw,X,s,e,W,H,ser,band){
    const fmtV = this.cfg.format || fmt;
    const rect=this.svg.getBoundingClientRect(); const px=(ev.clientX-rect.left)*(W/Math.max(rect.width,1));
    if(px<pad.l||px>pad.l+pw){ hideTip(); this._updateHoverDom(null); return; }
    this._plotTop=pad.t; this._plotH=H-pad.t-pad.b;
    const ratio=(px-pad.l)/pw; const n=this.cfg.x.length; let i=Math.round(s+ratio*(e-s)); i=Math.max(0,Math.min(n-1,i)); let snapped=false;
    let bestEv=null,bestDist=999; for(const ev of (this.cfg.events||[])){ const pk=ev.peak_index??ev.start_index; if(pk<s||pk>e) continue; const dx=Math.abs(X(pk)-px); if(dx<11 && dx<bestDist){ bestDist=dx; bestEv=ev; } }
    if(bestEv){ i=Math.round(bestEv.peak_index??bestEv.start_index); snapped=true; }
    this._hoverIndex=i;
    const ymin=+this.svg.dataset.ymin, ymax=+this.svg.dataset.ymax; const ph=H-pad.t-pad.b; const yFor=v=>pad.t+ph-((v-ymin)/(ymax-ymin))*ph;
    const yv=ser[0].data[i]; const xp=X(i);
    this._updateHoverDom(i, xp, (yv===null||yv===undefined||Number.isNaN(yv))?null:yFor(yv));
    const lines=ser.map(l=>`<div><span style="color:${l.color||'var(--series)'}">●</span> ${esc(l.name)}: <b>${esc(fmtV(l.data[i]))}</b></div>`).join('');
    const evs=(this.cfg.events||[]).filter(x=>i>=x.start_index&&i<=x.end_index).map(x=>`<div style="color:var(--red)">异常：${esc(x.event_id)} ${esc(TYPE_CN[x.anomaly_type]||x.anomaly_type)}（峰值吸附）</div>`).join('');
    showTip(ev, `<div style="color:var(--cyan)">${fmtTime(this.cfg.x[i])}${snapped?' · 峰值吸附':''}</div>${lines}${evs}`);
  }
}

function barChart(el, items, opts){
  opts=opts||{}; if(!items||!items.length){ el.innerHTML='<div class="placeholder">'+esc(opts.empty||'暂无数据')+'</div>'; return; }
  const W=Math.max(el.clientWidth,420), rowH=30, pad={l:Math.min(170,opts.labelWidth||140),r:78,t:8,b:8}; const H=items.length*rowH+pad.t+pad.b; const max=Math.max(...items.map(x=>x.value),1e-9);
  const bars=items.map((it,i)=>{ const y=pad.t+i*rowH; const w=(it.value/max)*(W-pad.l-pad.r); const col=it.color||'#2563eb'; return `<text class="axis-text" x="${pad.l-10}" y="${y+19}" text-anchor="end">${esc(it.label)}</text><rect x="${pad.l}" y="${y+5}" width="${Math.max(w,1)}" height="18" rx="4" fill="${col}" opacity="0.88" data-tip="${esc(it.tip||(''))}"/><text class="axis-text" x="${pad.l+Math.max(w,1)+8}" y="${y+19}">${esc(it.display||fmt(it.value))}</text>`; }).join('');
  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${bars}</svg>`;
  el.querySelectorAll('[data-tip]').forEach(n=>{ if(!n.getAttribute('data-tip')) return; n.addEventListener('mousemove',e=>showTip(e,n.getAttribute('data-tip'))); n.addEventListener('mouseleave',hideTip); });
}
function heatmap(el, matrix, hours){
  if(!matrix||!matrix.length){ el.innerHTML='<div class="placeholder">暂无热力图数据</div>'; return; }
  const W=Math.max(el.clientWidth,480); const pad={l:46,r:16,t:24,b:28}; const rows=['周一','周二','周三','周四','周五','周六','周日'];
  let vmin=Infinity,vmax=-Infinity; matrix.forEach(r=>r.forEach(v=>{ if(v!==null&&v!==undefined){ if(v<vmin) vmin=v; if(v>vmax) vmax=v; } }));
  if(!isFinite(vmin)){ el.innerHTML='<div class="placeholder">暂无热力图数据</div>'; return; }
  const cw=(W-pad.l-pad.r)/24, ch=26, H=pad.t+7*ch+pad.b;
  const color=v=>{ const t=(v-vmin)/Math.max(vmax-vmin,1e-9); const c=[Math.round(37+t*139), Math.round(99+t*110), Math.round(235-t*90)]; return `rgb(${c[0]},${c[1]},${c[2]})`; };
  let s=hours.map((h,j)=>`<text class="axis-text" x="${pad.l+cw*(j+0.5)}" y="${pad.t-8}" font-size="10" text-anchor="middle">${h}</text>`).join('');
  s+=matrix.map((r,i)=>`<text class="axis-text" x="${pad.l-6}" y="${pad.t+i*ch+17}" font-size="11" text-anchor="end">${rows[i]}</text>`+r.map((v,j)=> v===null||v===undefined?'':`<rect class="heat-cell" x="${pad.l+cw*j}" y="${pad.t+i*ch}" width="${cw-1}" height="${ch-1}" rx="2" fill="${color(v)}" data-tip="${rows[i]} ${hours[j]}时<br>平均流量: ${fmt(v,3)}"/>`).join('')).join('');
  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${s}</svg>`;
  el.querySelectorAll('[data-tip]').forEach(n=>{ n.addEventListener('mousemove',e=>showTip(e,n.getAttribute('data-tip'))); n.addEventListener('mouseleave',hideTip); });
}
function associationChart(el){
  const incs=DATA.incidents||[]; const metrics=DATA.metrics||[];
  if(!incs.length){ el.innerHTML='<div class="placeholder">暂无聚合事件数据</div>'; return; }
  const W=Math.max(el.clientWidth,500), left=84, top=26, cw=Math.max(44,Math.min(80,(W-left-20)/Math.max(metrics.length,1))), ch=28, H=top+incs.length*ch+12;
  let s=metrics.map((m,j)=>`<text class="axis-text" x="${left+cw*(j+0.5)}" y="${top-8}" font-size="10" text-anchor="middle">${esc(metricLabel(m))}</text>`).join('');
  incs.forEach((inc,i)=>{ s+=`<text class="axis-text" x="${left-8}" y="${top+i*ch+18}" font-size="10" text-anchor="end">${esc(inc.incident_id)}</text>`; metrics.forEach((m,j)=>{ const hit=(inc.metrics||[]).includes(m); s+=`<rect x="${left+cw*j+3}" y="${top+i*ch+4}" width="${cw-6}" height="${ch-8}" rx="4" fill="${hit?'#2563eb':'var(--panel2)'}" opacity="${hit?'0.9':'0.6'}" stroke="var(--line)" data-tip="${esc(inc.incident_id)} · ${esc(metricLabel(m))}: ${hit?'关联':'未关联'}"/>`; }); });
  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${s}</svg>`;
  el.querySelectorAll('[data-tip]').forEach(n=>{ n.addEventListener('mousemove',e=>showTip(e,n.getAttribute('data-tip'))); n.addEventListener('mouseleave',hideTip); });
}

function initTrend(){
  const sel=document.getElementById('metric-select'); const unitSel=document.getElementById('unit-mode');
  sel.innerHTML=DATA.metrics.map(m=>`<option value="${esc(m)}">${esc(metricLabel(m))} (${esc(m)})</option>`).join('');
  const getChart=()=>{
    const m=sel.value||DATA.metrics[0]; const uc=unitConfig(m, unitSel.value||UNIT_MODE);
    const evs=(DATA.events||[]).filter(e=>e.metric===m||e.metric==='*').map(e=>({event_id:e.event_id,start_index:e.start_index,end_index:e.end_index,severity:e.severity,anomaly_type:e.anomaly_type,peak_index:e.peak_index}));
    return {x:DATA.timestamps_ms,series:[{name:metricLabel(m),color:'var(--series)',data:DATA.series[m]},{name:'同相位历史基线',color:'var(--base)',data:(DATA.baseline[m]||{}).expected,dash:'5 4',width:1.4}],band:DATA.baseline[m],events:evs,gaps:DATA.data_gaps||[],height:390,transform:uc.factor!==1?(v=>v*uc.factor):(v=>v),format:uc.format,formatTick:uc.format,unitLabel:uc.label,onEventClick:id=>selectEvent(id,true)};
  };
  let cfg=getChart(); const chart=registerChart(new LineChart(document.getElementById('chart-trend'),cfg)); window.__trendChart=chart; window.__trendCfg=cfg; chart.render();
  const refresh=()=>{ cfg=getChart(); chart.cfg=cfg; window.__trendCfg=cfg; chart.render(); initKpis(); };
  sel.addEventListener('change', refresh);
  unitSel.addEventListener('change', ()=>{ UNIT_MODE=unitSel.value; refresh(); });
  document.getElementById('btn-reset-zoom').addEventListener('click',()=>chart.resetZoom());
  document.getElementById('btn-zoom-day').addEventListener('click',()=>{ const evs=cfg.events||[]; if(!evs.length){ chart.resetZoom(); return; } chart.zoomTo(evs[0].start_index, evs[0].end_index); });
  document.getElementById('btn-apply-range').addEventListener('click',()=>{
    const s=document.getElementById('time-start').value, e=document.getElementById('time-end').value;
    if(!s && !e){ alert('请先选择开始或结束时间'); return; }
    const sm=s?new Date(s).getTime():DATA.timestamps_ms[0], em=e?new Date(e).getTime():DATA.timestamps_ms[DATA.timestamps_ms.length-1];
    window.__timeRange={startMs:sm,endMs:em};
    const ts=DATA.timestamps_ms; let i0=0,i1=ts.length-1; for(let i=0;i<ts.length;i++){ if(ts[i]>=sm){ i0=i; break; } } for(let i=ts.length-1;i>=0;i--){ if(ts[i]<=em){ i1=i; break; } }
    if(i1<=i0) i1=Math.min(ts.length-1,i0+1); chart.setRange(i0,i1);
    document.getElementById('time-range-label').textContent='时间筛选: '+new Date(sm).toLocaleString('zh-CN',{hour12:false})+' ~ '+new Date(em).toLocaleString('zh-CN',{hour12:false});
    if(window.__renderTable) window.__renderTable();
  });
  document.getElementById('btn-reset-range').addEventListener('click',()=>{
    window.__timeRange=null; document.getElementById('time-start').value=''; document.getElementById('time-end').value='';
    document.getElementById('time-range-label').textContent=''; chart.resetZoom(); if(window.__renderTable) window.__renderTable();
  });
  document.getElementById('btn-export-svg').addEventListener('click',()=>exportTrend('svg'));
  document.getElementById('btn-export-png').addEventListener('click',()=>exportTrend('png'));
}
function exportTrend(fmtType){
  const svg=window.__trendChart && window.__trendChart.svg; if(!svg){ return; }
  const clone=svg.cloneNode(true); const rect=svg.getBoundingClientRect(); const w=Math.max(800,Math.round(rect.width*2)), h=Math.round(rect.height*(w/Math.max(rect.width,1)));
  const css='text{font-family:"Microsoft YaHei","Noto Sans CJK SC",sans-serif;} .axis-text{fill:#475569}.chart-ylabel{fill:#64748b}.grid-line{stroke:#e2e8f0}';
  if(fmtType==='svg'){
    const xml='<?xml version="1.0" encoding="UTF-8"?>\n'+clone.outerHTML.replace('<svg ',`<svg xmlns="http://www.w3.org/2000/svg" style="background:#ffffff" `);
    const blob=new Blob([`<style>${css}</style>`+xml],{type:'image/svg+xml;charset=utf-8'}); downloadBlob(blob,'flowsense_trend.svg');
  } else {
    const xml='<svg xmlns="http://www.w3.org/2000/svg" width="'+w+'" height="'+h+'" viewBox="0 0 '+svg.getAttribute('viewBox').split(' ').slice(2).join(' ')+'"><style>'+css+'</style><rect width="100%" height="100%" fill="#ffffff"/>'+clone.innerHTML+'</svg>';
    const url=URL.createObjectURL(new Blob([xml],{type:'image/svg+xml;charset=utf-8'})); const img=new Image();
    img.onload=()=>{ const c=document.createElement('canvas'); c.width=w; c.height=h; const ctx=c.getContext('2d'); ctx.fillStyle='#fff'; ctx.fillRect(0,0,w,h); ctx.drawImage(img,0,0,w,h); c.toBlob(b=>{ URL.revokeObjectURL(url); downloadBlob(b,'flowsense_trend.png'); },'image/png'); };
    img.onerror=()=>{ URL.revokeObjectURL(url); };
    img.src=url;
  }
}
function downloadBlob(blob,name){ const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=name; document.body.appendChild(a); a.click(); setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); },500); }

function initReplay(){
  const n=DATA.timestamps_ms.length; const primary=DATA.metrics[0]; const uc=unitConfig(primary,UNIT_MODE);
  const cfg={x:DATA.timestamps_ms,series:[{name:metricLabel(primary),color:'var(--base)',data:DATA.series[primary]}],events:[],height:280,replayMode:true,transform:uc.factor!==1?(v=>v*uc.factor):(v=>v),format:uc.format,formatTick:uc.format,unitLabel:uc.label};
  const chart=registerChart(new LineChart(document.getElementById('chart-replay'),cfg)); window.__replayChart=chart;
  const prog=document.getElementById('rp-progress'); prog.max=Math.max(n-1,1); let cur=0,timer=null,playing=false; const speed=document.getElementById('rp-speed');
  const allEvents=(DATA.events||[]).map(e=>({event_id:e.event_id,start_index:e.start_index,end_index:e.end_index,severity:e.severity,anomaly_type:e.anomaly_type,peak_index:e.peak_index}));
  function update(showEvents){
    const idx=Math.floor(cur); const evs=showEvents?allEvents.filter(e=>{ const pk=(e.peak_index===null||e.peak_index===undefined)?e.start_index:e.peak_index; return e.start_index<=idx && pk<=idx; }):[];
    cfg.series[0].data=DATA.series[primary].map((v,i)=>i<=idx?v:null); cfg.events=evs; chart.cfg=cfg; chart.cursor=idx;
    chart.render(); document.getElementById('rp-time').textContent=fmtTime(DATA.timestamps_ms[idx])+'  |  已显现事件 '+evs.length+' / '+allEvents.length; prog.value=idx;
  }
  prog.addEventListener('input',()=>{ cur=Number(prog.value); update(true); });
  document.getElementById('rp-play').addEventListener('click',function(){ playing=!playing; this.textContent=playing?'⏸ 暂停':'▶ 播放'; if(playing){ clearInterval(timer); timer=setInterval(()=>{ cur+=Number(speed.value)*Math.max(1,Math.round(n/600)); if(cur>=n-1){ cur=n-1; playing=false; clearInterval(timer); document.getElementById('rp-play').textContent='▶ 播放'; } update(true); },60); } else clearInterval(timer); });
  document.getElementById('rp-replay').addEventListener('click',()=>{ cur=0; update(true); });
  update(true);
  window.__replayUpdate=update; window.__replayAllEvents=allEvents;
}

function initIncidents(){
  const incs=DATA.incidents||[]; const counts=DATA.incident_counts||{}; const before=counts.events_before!==undefined?counts.events_before:(DATA.kpis.n_events||0); const after=counts.incidents_after!==undefined?counts.incidents_after:incs.length; const ratio=counts.reduction_ratio!==undefined?(Number(counts.reduction_ratio)*100).toFixed(1):(before>0?((before-after)/before*100).toFixed(1):'0.0');
  document.getElementById('incident-stats').innerHTML=`<div class="mini-stat">原始指标告警<b>${fmtInt(before)}</b><span class="small">聚合前事件数</span></div><div class="mini-stat">聚合网络事件<b>${fmtInt(after)}</b><span class="small">INC 编号</span></div><div class="mini-stat">告警压缩比例<b>${ratio}%</b><span class="small">(原始-聚合)/原始</span></div><div class="mini-stat">关联指标数<b>${fmtInt((DATA.metrics||[]).length)}</b><span class="small">参与分析的指标</span></div>`;
  const incItems=[{label:'原始指标告警',value:before,display:before+' 个',color:'#bf9000'},{label:'聚合网络事件',value:after,display:after+' 个',color:'#2563eb'}];
  barChart(document.getElementById('chart-incident-counts'),incItems,{labelWidth:120}); barChart(document.getElementById('chart-incident-counts2'),incItems,{labelWidth:120});
  const sevDist=DATA.severity_distribution||[]; barChart(document.getElementById('chart-severity'),sevDist.map((x,i)=>({label:SEV_CN[x.label]||x.label,value:x.value,display:x.value+' 个',color:x.label==='high'?'#ef4444':(x.label==='medium'?'#f59e0b':'#3b82f6')})),{labelWidth:70,empty:'暂无事件'});
  barChart(document.getElementById('chart-severity2'),sevDist.map((x,i)=>({label:SEV_CN[x.label]||x.label,value:x.value,display:x.value+' 个',color:x.label==='high'?'#ef4444':(x.label==='medium'?'#f59e0b':'#3b82f6')})),{labelWidth:70,empty:'暂无事件'});
  associationChart(document.getElementById('chart-association'));
  const tbody=document.querySelector('#incidents-table tbody'); if(!tbody) return;
  tbody.innerHTML=incs.map(inc=>`<tr data-inc="${esc(inc.incident_id)}"><td>${esc(inc.incident_id)}</td><td>${esc(TYPE_CN[inc.primary_anomaly_type]||inc.primary_anomaly_type)}</td><td class="sev-${esc(inc.severity)}">${esc(SEV_CN[inc.severity]||inc.severity)}</td><td>${esc((inc.metrics||[]).map(metricLabel).join('、'))}</td><td>${esc((inc.event_ids||[]).join(', '))}</td><td>${esc((inc.start_time||'').slice(0,19).replace('T',' '))}</td><td>${esc((inc.end_time||'').slice(0,19).replace('T',' '))}</td><td>${fmt(inc.evidence_support_score,2)}</td></tr>`).join('');
  tbody.querySelectorAll('tr').forEach(tr=>tr.addEventListener('click',()=>selectIncident(tr.getAttribute('data-inc'))));
  if(incs.length) selectIncident(incs[0].incident_id);
}
function selectIncident(id){
  const inc=(DATA.incidents||[]).find(x=>x.incident_id===id); if(!inc) return;
  document.querySelectorAll('#incidents-table tbody tr').forEach(tr=>tr.classList.toggle('selected',tr.getAttribute('data-inc')===id));
  const rcEvents=((DATA.root_cause||{}).events)||{}; const evById={}; (DATA.events||[]).forEach(e=>evById[e.event_id]=e);
  let html=`<h3>网络事件 ${esc(inc.incident_id)} <span class="pill">${esc(TYPE_CN[inc.primary_anomaly_type]||inc.primary_anomaly_type)}</span><span class="sev-${esc(inc.severity)}">等级 ${esc(inc.severity)}</span><span class="pill">关联指标: ${esc((inc.metrics||[]).map(metricLabel).join('、'))}</span></h3>`;
  html+=`<div class="small">时间范围：${esc(inc.start_time)} ~ ${esc(inc.end_time)}；原始事件 ${inc.event_count} 个；聚合依据：${esc((inc.relation_reason||[]).join(' / '))}；最大一致性评分 ${fmt(inc.evidence_support_score,2)}；平均 ${fmt(inc.evidence_support_score_mean,2)}</div>`;
  html+='<h4>关联原始事件与异常证据</h4><div class="tablewrap"><table><thead><tr><th>事件ID</th><th>指标</th><th>类型</th><th>等级</th><th>时间范围</th><th>一致性</th><th>检测器</th><th>异常证据</th></tr></thead><tbody>';
  for(const m of (inc.events||[])){ html+=`<tr><td><button class="inc-link" data-ev-link="${esc(m.event_id)}">${esc(m.event_id)}</button></td><td>${esc(metricLabel(m.metric))}</td><td>${esc(TYPE_CN[m.anomaly_type]||m.anomaly_type)}</td><td class="sev-${esc(m.severity)}">${esc(SEV_CN[m.severity]||m.severity)}</td><td>${esc((m.start_time||'').slice(0,19).replace('T',' '))} ~ ${esc((m.end_time||'').slice(0,19).replace('T',' '))}</td><td>${fmt(m.evidence_support_score,2)}</td><td>${esc((m.detectors||[]).join(', '))}</td><td style="white-space:normal;max-width:420px">${esc(m.evidence||'')}</td></tr>`; }
  html+='</tbody></table></div>';
  html+='<h4>溯源结果（来自 root_cause.json）</h4>';
  for(const m of (inc.events||[])){ const r=rcEvents[m.event_id]||{}; const facts=(r.observed_facts||[]).slice(0,2); const dims=r.dimensions||{}; const top=[]; for(const k of ['device','src_ip','dst_ip','protocol']){ const d=dims[k]; if(d&&d.available&&d.items&&d.items.length){ top.push(`${esc(k)}: ${esc(d.items[0].name)} (${(Number(d.items[0].contribution)*100).toFixed(1)}%)`); } } html+=`<div class="detail" style="margin-top:8px"><b>${esc(m.event_id)}</b> ${top.length?('主要贡献维度：'+top.join('；')):'暂无可用的溯源维度结果'}<ul>${facts.map(x=>`<li>${esc(x)}</li>`).join('')||'<li class="small">暂无观测事实</li>'}</ul></div>`; }
  document.getElementById('incident-detail').innerHTML=html;
  document.querySelectorAll('#incident-detail [data-ev-link]').forEach(b=>b.addEventListener('click',()=>selectEvent(b.getAttribute('data-ev-link'),true)));
  const trend=window.__trendChart; if(trend && inc.metrics && inc.metrics.length){ const ts=DATA.timestamps_ms; const s=Date.parse(inc.start_time), e=Date.parse(inc.end_time); let i0=0,i1=ts.length-1; for(let i=0;i<ts.length;i++){ if(ts[i]>=s){ i0=i; break; } } for(let i=ts.length-1;i>=0;i--){ if(ts[i]<=e){ i1=i; break; } } if(i1>i0){ const metricSel=document.getElementById('metric-select'); if(inc.metrics.includes(metricSel.value)) trend.zoomTo(i0,i1); } }
}

function initOtherCharts(){
  const sevData=DATA.severity_distribution||[]; // severity rendered in initIncidents
  barChart(document.getElementById('chart-types'),(DATA.type_distribution||[]).map((x,i)=>({label:(TYPE_CN[x.label]||x.label),value:x.value,display:x.value+' 个',color:['#2563eb','#ef4444','#f59e0b','#8b5cf6','#10b981','#06b6d4'][i%6],tip:'类型 '+esc(x.label)+': '+x.value+' 个事件'})),{labelWidth:110,empty:'暂无异常事件'});
  heatmap(document.getElementById('chart-heatmap'),DATA.heatmap,DATA.heatmap_hours);
  const proto=DATA.protocol_share||[];
  barChart(document.getElementById('chart-protocol'),proto.map((x,i)=>({label:x.name,value:x.share,display:(x.share*100).toFixed(1)+'%',color:['#0891b2','#2563eb','#8b5cf6','#10b981','#f59e0b'][i%5],tip:esc(x.name)+' 占比 '+(x.share*100).toFixed(1)+'%'})),{labelWidth:110,empty:'数据中未提供协议字段，本图自动降级隐藏'});
  const contrib=DATA.contribution_ranking||[];
  barChart(document.getElementById('chart-contrib'),contrib.map(x=>({label:x.event_id+' · '+(x.dim_label||x.dim),value:Math.max(x.contribution,0),display:(x.contribution*100).toFixed(1)+'% '+(x.name||''),color:'#7c3aed',tip:esc(x.event_id)+' '+esc(x.dim)+' 贡献度 '+(x.contribution*100).toFixed(1)+'%<br>对象: '+esc(x.name)})),{labelWidth:150,empty:'未进行维度贡献分析（可能缺少设备/IP/协议字段）'});
  initMatrix(); initZoomGallery();
}
function initMatrix(){ const wrap=document.getElementById('matrix-wrap'); const evs=DATA.events||[]; if(!evs.length){ wrap.innerHTML='<div class="placeholder">暂无异常事件</div>'; return; } const dets=DATA.detector_names||[]; let html='<table class="matrix"><thead><tr><th>事件ID</th><th>指标</th><th>类型</th>'+dets.map(d=>`<th>${esc(d)}</th>`).join('')+'<th>等级</th></tr></thead><tbody>'; for(const ev of evs){ html+=`<tr><td>${esc(ev.event_id)}</td><td>${esc(metricLabel(ev.metric))}</td><td>${esc(TYPE_CN[ev.anomaly_type]||ev.anomaly_type)}</td>`+dets.map(d=>`<td><span class="${(ev.detectors||[]).includes(d)?'hit':'miss'}">${(ev.detectors||[]).includes(d)?'■':'□'}</span></td>`).join('')+`<td class="sev-${esc(ev.severity)}">${esc(ev.severity)}</td></tr>`; } wrap.innerHTML=html+'</tbody></table>'; }
function initZoomGallery(){
  const wrap=document.getElementById('zoom-gallery'); const zs=DATA.zoom_figures||[];
  if(!zs.length){ document.getElementById('zoom-gallery-wrap').style.display='none'; return; }
  wrap.innerHTML=zs.map(z=>`<div class="zoom-card"><img src="${esc(z.relative_path)}" alt="${esc(z.event_id)} 局部放大图"><div class="cap">${esc(z.event_id)} · ${esc(metricLabel(z.metric))} · 峰值 ${esc(z.peak_value_display||'')} @ ${esc((z.peak_time||'').slice(0,19).replace('T',' '))}</div></div>`).join('');
  wrap.querySelectorAll('img').forEach(img=>img.addEventListener('error',()=>{ img.parentElement.innerHTML='<div class="placeholder">局部放大图未找到（请在运行目录中保留 figures/ 文件）</div>'; }));
}

function initTable(){
  const evs=DATA.events||[]; const typeSel=document.getElementById('f-type'); const sevSel=document.getElementById('f-sev'); const search=document.getElementById('f-search'); const tbody=document.querySelector('#events-table tbody');
  const types=[...new Set(evs.map(e=>e.anomaly_type))]; typeSel.innerHTML+=types.map(t=>`<option value="${esc(t)}">${esc(t)} (${esc(TYPE_CN[t]||t)})</option>`).join('');
  let sortKey='evidence_support_score', sortDir=-1;
  function render(){
    const tr=window.__timeRange; const startMs=tr?tr.startMs:null, endMs=tr?tr.endMs:null;
    let rows=evs.filter(e=>{
      if(typeSel.value && e.anomaly_type!==typeSel.value) return false;
      if(sevSel.value && e.severity!==sevSel.value) return false;
      if(search.value && !((e.event_id+' '+e.metric+' '+(e.evidence||'')+' '+(e.incident_id||'')).toLowerCase().includes(search.value.toLowerCase()))) return false;
      if(startMs!==null && endMs!==null){ const es=Date.parse(e.start_time), ee=Date.parse(e.end_time); if(ee<startMs||es>endMs) return false; }
      return true;
    });
    rows.sort((a,b)=>{ let va=a[sortKey], vb=b[sortKey]; if(va===null||va===undefined) va=''; if(vb===null||vb===undefined) vb=''; if(!isNaN(va)&&!isNaN(vb)) return (va-vb)*sortDir; return String(va).localeCompare(String(vb))*sortDir; });
    tbody.innerHTML=rows.map(e=>`<tr data-id="${esc(e.event_id)}"><td>${esc(e.event_id)}</td><td>${esc(e.incident_id||'-')}</td><td><span class="pill">${esc(TYPE_CN[e.anomaly_type]||e.anomaly_type)}</span></td><td>${esc((e.start_time||'').slice(0,19).replace('T',' '))}</td><td>${esc((e.end_time||'').slice(0,19).replace('T',' '))}</td><td>${esc(metricLabel(e.metric))}</td><td>${fmt(e.observed_peak,3)}</td><td>${fmt(e.baseline_value,3)}</td><td>${fmt(e.deviation_ratio,2)}×</td><td class="sev-${esc(e.severity)}">${esc(SEV_CN[e.severity]||e.severity)}</td><td>${fmt(e.evidence_support_score,2)}</td><td>${esc((e.detectors||[]).join(', '))}</td></tr>`).join('');
    tbody.querySelectorAll('tr').forEach(tr=>tr.addEventListener('click',()=>selectEvent(tr.getAttribute('data-id'),true)));
    document.getElementById('table-count').textContent='显示 '+rows.length+' / '+evs.length+' 条';
  }
  document.querySelectorAll('#events-table th').forEach(th=>th.addEventListener('click',()=>{ const k=th.getAttribute('data-key'); if(sortKey===k) sortDir=-sortDir; else { sortKey=k; sortDir=-1; } render(); }));
  [typeSel,sevSel,search].forEach(el=>el.addEventListener('input',render)); render(); window.__renderTable=render;
}

function selectEvent(id, fromTable){
  const ev=(DATA.events||[]).find(e=>e.event_id===id); if(!ev) return;
  document.querySelectorAll('#events-table tbody tr').forEach(tr=>tr.classList.toggle('selected',tr.getAttribute('data-id')===id));
  const rc=((DATA.root_cause||{}).events)||{}; const r=rc[id]||null;
  let html=`<h3>事件 ${esc(ev.event_id)} <span class="pill">${esc(TYPE_CN[ev.anomaly_type]||ev.anomaly_type)}</span><span class="sev-${esc(ev.severity)}">等级 ${esc(ev.severity)}</span>${ev.incident_id?`<span class="pill">网络事件 ${esc(ev.incident_id)}</span>`:''}</h3>`;
  html+=`<div class="small">${esc(ev.evidence||'')}</div>`;
  html+=`<h4>评分与检测器</h4><div>一致性评分 <b>${fmt(ev.evidence_support_score,2)}</b>（${esc(ev.score_level||'-')}） · 阈值稳定性 ${fmt(ev.threshold_stability,2)} · 命中检测器：${esc((ev.detectors||[]).join(', '))}</div>`;
  if(r){
    html+='<h4><span class="tag-fact">● 观测事实</span></h4><ul>'+(r.observed_facts||[]).map(x=>`<li>${esc(x)}</li>`).join('')+'</ul>';
    html+='<h4><span class="tag-inf">● 统计推断</span></h4><ul>'+(r.statistical_inferences||[]).map(x=>`<li>${esc(x)}</li>`).join('')+'</ul>';
    const hyps=r.hypotheses_to_verify||[]; html+='<h4><span class="tag-hyp">● 待验证假设</span></h4>'; html+=hyps.length?hyps.map(h=>`<ul><li><b>${esc(h.hypothesis)}</b><br>支持证据：${esc(h.supporting_evidence)}<br>缺失证据：${esc(h.missing_evidence)}<br>建议下一步：${esc(h.suggested_next_steps)}</li></ul>`).join(''):'<div class="small">暂无假设</div>';
    if((r.degraded_analyses||[]).length){ html+='<h4>降级说明</h4><ul>'+r.degraded_analyses.map(d=>`<li>${esc(d.analysis)}：${esc(d.reason)}</li>`).join('')+'</ul>'; }
    if(r.baseline){ html+=`<h4>溯源基线</h4><div class="small">来源：${esc(r.baseline.source)}；可信性：${esc(r.baseline.credibility)}；可用基线样本 ${esc(r.baseline.baseline_available_points)}；事件点 ${esc(r.baseline.event_points)}；主相位点 ${esc(r.baseline.primary_phase_points)}；回退点 ${esc(r.baseline.fallback_time_of_day_points)}；全局兜底 ${esc(r.baseline.global_fallback_points)}</div>`; }
  }
  document.getElementById('event-detail').innerHTML=html;
  const cfg=window.__trendCfg; if(cfg && ev.metric && DATA.series[ev.metric] && fromTable){ if(ev.start_index!==null && ev.start_index!==undefined){ window.__trendChart.zoomTo(ev.start_index,ev.end_index); } }
}

function initAI(){
  const ai=DATA.ai||{}; const fill=(id,arr)=>{ document.getElementById(id).innerHTML=(arr&&arr.length?arr:['暂无']).map(x=>`<li>${esc(x)}</li>`).join(''); };
  fill('facts',ai.observed_facts); fill('inferences',ai.statistical_inferences); fill('hypotheses',(ai.hypotheses_to_verify||[]).map(h=>h.hypothesis||h)); fill('advice',ai.recommendations);
}

function initTheme(){
  const btn=document.getElementById('btn-theme');
  btn.addEventListener('click',()=>{
    const cur=document.documentElement.dataset.theme==='paper'?'dark':'paper'; document.documentElement.dataset.theme=cur; localStorage.setItem('flowsense_theme',cur);
    btn.textContent=cur==='paper'?'切换深色演示主题':'切换浅色论文主题';
    for(const c of chartInstances()){ if(c&&c.render) c.render(); }
    initOtherCharts();
  });
}

initHeader(); initKpis(); initIncidents(); initTrend(); initOtherCharts(); initTable(); initReplay(); initAI(); initTheme();
</script>
</body>
</html>
"""


def render_html(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return _TEMPLATE.replace("__DATA_JSON__", payload)
