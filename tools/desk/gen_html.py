#!/usr/bin/env python3
"""券商风 HTML 报告：ECharts 交互图（十字光标 + 缩放 + 双轴回撤）。"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
import html as _html
import json
from pathlib import Path

import pandas as pd
from qvcore.paths import QLIB, ROOT, RUNS, SIM

import datetime as _dt
TODAY = _dt.date.today().isoformat()

ECHARTS = SIM / "echarts.min.js"
OUT = QLIB / "strategies.html"

try:
    BENCH = pd.read_csv(ROOT / "bench.csv", index_col=0).iloc[:, 0]
    BENCH.index = pd.to_datetime(BENCH.index)
except Exception:
    BENCH = None

G = [
    ("微盘轮动 N=20", "smallcap", (0.1139, 0.558, -0.3933, 0.0515),
     "超额 +5.15pp，但六年只有三年正", "2025 一年贡献大半，其余年份贴平或亏。单独用不稳，只能当 beta 底仓。", False),
    ("ETF 轮动（60日动量前2）", "etf_rot", (0.1294, 0.579, -0.4295, None),
     "年化 12.94%，Sharpe 0.579", "2019-2021 吃满成长，之后均值回归。扣费换手后跑不赢直接持有。", False),
    ("龙虎榜事件（机构净买）", "lhb", (-0.411, -1.54, -0.972, None),
     "−1.05pp/笔，t −6.75，胜率 39.9%", "能上榜的都是当天涨停票，T+1 开盘已含溢价。机构净买常伴游资对倒。", False),
    ("转债双低（20只）", "cb_dblow", (0.0777, 0.613, -0.2083, -0.0072),
     "超额 −0.72pp，6年2年正", "2018-2021 的双低 alpha 被套利干净。2024 +12pp 是跟小盘反弹的 beta。", False),
    ("组合 · size+trend × 红利低波 50/50", "combo size+div", (0.1525, 1.076, -0.1481, 0.0814),
     "Sharpe 1.076，MaxDD −14.8%，3/4 不过", "风险收益比全表最好：Sharpe 1.08（单 trend 0.945）、回撤 −14.8%（单 trend −24.2%）。2025 红利腿拖累，2025-26 合计 −9.9pp，第四条不过。N=50 要 20 万本金才能照做。", False),
    ("红利低波", "divlowvol", (0.1039, 0.859, -0.1507, 0.0328),
     "CAGR 10.39%，Sharpe 0.859，3/4 不过", "回撤全策略最浅（−15.1%），2022/2026 熊市都正、2025 牛市跑输 35pp。实测收益几乎全来自「波动最低 1%」，股息率只是弱过滤。", False),
    ("基本面 · 低PB", "fund value", (0.0604, 0.409, -0.2578, -0.0172),
     "超额 −1.72pp，Sharpe 0.409", "A股长期不给 PB 溢价。低 PB 组里大量银行地产，2019-2021 被成长股吊打。", False),
    ("基本面 · 高ROE", "fund quality", (-0.0699, -0.181, -0.5647, -0.1475),
     "超额 −14.75pp，Sharpe −0.181", "ROE 有大量小分母污染（净资产接近 0 的壳），选出来的不是高质是垃圾。", False),
    ("基本面 · 组合", "fund combo", (-0.0703, -0.196, -0.5391, -0.1479),
     "超额 −14.79pp", "同上，combo 把 ROE 的毒带进来。", False),
    ("因子池 · 低PB", "factor pb", (0.0594, 0.404, None, -0.018),
     "超额 −1.80pp", "与 fund_v 同源，工作线重合。", False),
    ("因子池 · 120日动量", "factor mom120", (None, None, None, -0.3925),
     "超额 −39.25pp", "A股是反转市。买过去120天涨最多的，正好买在顶。", False),
    ("size + 趋势（活的）", "factor size+trend N=50", (0.1911, 0.945, -0.242, 0.1174),
     "CAGR 19.11% / Sharpe 0.945 / MaxDD −24.2%",
     "过的不是 alpha，是小市值 beta 加熊市空仓。2022/2024 仍亏，容量约 1600 万。空仓资金按逆回购 2% 计息后是 19.78% / 0.971（BRIEF35 用真实 GC001 复核：2018-26 均值 1.95%，差 −0.05pp，2% 口径保留）。", True),
    ("size + 双风控（trend×vol）", "factor size+both N=50", (0.1788, 0.929, -0.2392, 0.1051),
     "CAGR 17.88%，Sharpe 0.929", "四门槛形式全过，但比单用 trend 差：vol 按月缩仓，牛市少赚 1.2pp/年，回撤只省 0.3pp。两个风控重复。", False),
    ("size + 周频趋势风控", "size+trend_weekly", (0.1768, 0.913, -0.2716, 0.1057),
     "CAGR 17.68%，Sharpe 0.913，2/4 不过", "周频两头不靠：比月频多挨两天跌（2022 −15.8% vs −10.5%），比日频反应更慢。Sharpe 0.913 < 1.0，回撤 −27.2% 也比月频差。", False),
    ("size + 日频趋势风控", "size+trend_daily", (0.1659, 0.875, -0.2282, 0.0948),
     "CAGR 16.59%，Sharpe 0.875", "200日线附近来回切，每次都是假信号加手续费。比月频版更差。", False),
    ("跨资产动量 K=3", "xasset", (0.0887, 0.468, -0.4559, 0.0423),
     "CAGR 8.87%，Sharpe 0.468，DD −45.6%", "2026 全押半导体科创，7月到12月腰斩。绝对动量滞后，跌一半才切出。", False),
    ("资产独立趋势 + 波动率倒数", "xrisk", (0.0272, 2.184, -0.015, -0.0192),
     "CAGR 2.72%，Sharpe 2.18，DD −1.5%", "1/vol 权重失控，货币和国债占八成。退化成现金管理。", False),
    ("日频反转 rev5", "rev5d", (-0.1863, -0.6, -0.7428, -0.2574),
     "CAGR −18.63%，7年0年正", "日频换手成本 7-14bp/天，一年吃掉 20-35%。信号被成本吃干净。", False),
]

PEAD = ("PEAD 业绩公告后漂移",
        "−0.403pp/笔，t −1.72，1/6 年正",
        "业绩好的公告日已经高开，之后20天回吐。负面事件+0.6pp但聚类t只有0.11，不可交易。")

SRC = {
    "微盘轮动 N=20": "qvstrategies/smallcap.py",
    "ETF 轮动（60日动量前2）": "qvstrategies/etf_rot.py",
    "龙虎榜事件（机构净买）": "qvstrategies/lhb.py",
    "转债双低（20只）": "qvstrategies/cb_dblow.py",
    "组合 · size+trend × 红利低波 50/50": "combo.py",
    "红利低波": "divlowvol.py",
    "基本面 · 低PB": "qvstrategies/fund.py",
    "基本面 · 高ROE": "qvstrategies/fund.py",
    "基本面 · 组合": "qvstrategies/fund.py",
    "因子池 · 低PB": "qvstrategies/factor.py",
    "因子池 · 120日动量": "qvstrategies/factor.py",
    "size + 趋势（活的）": "qvstrategies/factor.py",
    "size + 双风控（trend×vol）": "qvstrategies/factor.py",
    "size + 周频趋势风控": "weekly_risk.py",
    "size + 日频趋势风控": "daily_risk.py",
    "跨资产动量 K=3": "xasset.py",
    "资产独立趋势 + 波动率倒数": "xrisk.py",
    "日频反转 rev5": "rev5d.py",
}


def pick(prefix):
    best = None
    for d in sorted(RUNS.iterdir()):
        f = d / "summary.json"
        if not f.exists():
            continue
        try:
            s = json.loads(f.read_text())
        except Exception:
            continue
        if not str(s.get("strategy", "")).startswith(prefix):
            continue
        nf = d / "nav.csv"
        nav_ok = False
        if nf.exists():
            try:
                nav_ok = sum(1 for _ in open(nf)) > 10
            except Exception:
                nav_ok = False
        hp = bool(s.get("params"))
        cur = (nav_ok, hp)
        prev = best[2] if best else None
        if best is None or cur >= prev:
            best = (d, s, cur)
    return (best[0], best[1]) if best else None


def series(nav):
    v = pd.to_numeric(nav.iloc[:, 0], errors="coerce").dropna()
    if len(v) < 5:
        return None
    v.index = pd.to_datetime(v.index)
    b = None
    if BENCH is not None:
        b = BENCH.reindex(BENCH.index.union(v.index)).ffill().reindex(v.index).dropna()
        v = v.reindex(b.index)
    vn = (v / v.iloc[0]).round(4)
    bn = (b / b.iloc[0]).round(4) if b is not None else None
    dd = (vn / vn.cummax() - 1.0).round(4)
    return {
        "d": [x.strftime("%Y-%m-%d") for x in vn.index],
        "s": [None if pd.isna(x) else float(x) for x in vn],
        "b": ([None if pd.isna(x) else float(x) for x in bn] if bn is not None else []),
        "dd": [None if pd.isna(x) else float(x) for x in dd],
    }


def _read_src(rel):
    try:
        return (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
    except OSError as e:
        return f"—（读不到 {rel}：{e}）"


def srcblock(rel):
    p = ROOT / rel
    if not p.exists():
        return f"<details><summary>源码 · {rel}（不在本机）</summary><pre>—</pre></details>"
    t = p.read_text(encoding="utf-8", errors="ignore")
    return (f"<details><summary>源码 · {rel} · {len(t.splitlines())} 行</summary>"
            f"<pre>{_html.escape(t)}</pre></details>")


def fmt(x):
    return "—" if x is None else f"{x*100:+.2f}%"


rows = []
for title, prefix, fb, num, why, alive in G:
    p = pick(prefix)
    d = s = None
    if p:
        d, s = p
    st = (s or {}).get("strat", {})
    cagr = st.get("cagr", fb[0]) if st.get("cagr") is not None else fb[0]
    sharpe = st.get("sharpe", fb[1]) if st.get("sharpe") is not None else fb[1]
    dd = st.get("maxdd", fb[2]) if st.get("maxdd") is not None else fb[2]
    ex = (s or {}).get("excess_cagr", fb[3])
    if ex is None:
        ex = fb[3]
    data = None
    if d and (d / "nav.csv").exists():
        try:
            data = series(pd.read_csv(d / "nav.csv", index_col=0))
        except Exception:
            data = None
    rows.append(dict(title=title, alive=alive, cagr=cagr, sharpe=sharpe, dd=dd, ex=ex,
                     num=num, why=why, data=data, src=SRC.get(title, "")))

# 口径唯一真源：直接用 gen_desk._counts()，不再自己数 G 的长度
try:
    import importlib.util as _ilu
    _sp = _ilu.spec_from_file_location("_gd", str(ROOT / "tools/desk/gen_desk.py"))
    _gd = _ilu.module_from_spec(_sp)
    _sp.loader.exec_module(_gd)
    _CNT = _gd._counts()
except Exception as _e:
    _CNT = {"total": len(G), "dead": len(DEAD), "alive": len(ALIVE)}
    print("counts fallback:", _e)

ALIVE = [r for r in rows if r["alive"]]
DEAD = [r for r in rows if not r["alive"]]

CSS = """
*{box-sizing:border-box}
body{margin:0;background:#0b0e13;color:#d7dbe3;font:14px/1.7 -apple-system,'Noto Sans SC','PingFang SC',sans-serif}
.wrap{max-width:940px;margin:0 auto;padding:30px 14px 90px}
h1{font-size:25px;margin:0 0 6px;color:#fff;letter-spacing:.5px}
h2{font-size:17px;margin:40px 0 12px;color:#fff;border-left:3px solid #3ddc97;padding-left:10px}
.sub{color:#6f788a;font-size:12.5px;margin-bottom:22px}
.note{background:#12181a;border-left:3px solid #3ddc97;padding:13px 15px;border-radius:6px;color:#aebbb5;font-size:13.5px;margin:16px 0}
.card{background:#12161d;border:1px solid #1e242e;border-radius:10px;padding:16px 16px 8px;margin:14px 0}
.card.alive{border-color:#2b6b53;background:linear-gradient(180deg,#11201b,#10141b)}
h3{margin:0 0 4px;font-size:15px;color:#fff}
.tag{font-size:10.5px;padding:1px 8px;border-radius:20px;margin-left:8px;vertical-align:2px}
.tag.g{background:#143a2b;color:#3ddc97}
.tag.r{background:#3a1a22;color:#ff5c72}
.nums{display:flex;flex-wrap:wrap;gap:14px;margin:6px 0 2px;font-size:12.5px;color:#8a93a2}
.nums b{color:#fff;font-weight:600}
.ch{width:100%;height:250px;margin:4px 0 2px}
.why{color:#9aa3b2;font-size:13px;margin:8px 0 8px}
.why b{color:#ffb454}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:8px}
th,td{padding:7px 8px;text-align:right;border-bottom:1px solid #1a1f28}
th:first-child,td:first-child{text-align:left}
th{color:#6f788a;font-weight:500}
.k{color:#3ddc97}.kr{color:#ff5c72}
details{margin:8px 0 6px;border-top:1px solid #1a1f28;padding-top:6px}
summary{cursor:pointer;color:#6f788a;font-size:12px;outline:none;padding:4px 0}
summary:hover{color:#3ddc97}
pre{background:#080a0e;border:1px solid #161b23;border-radius:8px;padding:12px;overflow:auto;font-size:11px;line-height:1.5;color:#b9c1ce;max-height:520px;margin:6px 0 10px}
"""

h = ["<!doctype html><html><head><meta charset='utf-8'>",
     "<meta name='viewport' content='width=device-width,initial-scale=1'>",
     f"<title>量化策略总览</title><style>{CSS}</style>",
     "<script src='echarts.min.js'></script></head><body><div class='wrap'>",
     "<a href='index.html' style=\"display:inline-block;color:#4a9eff;text-decoration:none;font-size:12.5px;margin-bottom:10px\">← 量化台</a>",
     "<h1>量化策略总览</h1>",
     f"<div class='sub'>{TODAY} · {_CNT['total']} 条路，{_CNT['dead']} 死 {_CNT['alive']} 活 · 净值 / 基准 / 回撤 · 鼠标可十字光标与缩放</div>",
     "<div class='note'><b>一句话：公开日线上能挖的东西挖完了。</b> "
     "死法五类：追热点（信息公开即顶）、基本面（A股不看报表）、跨资产（集中度或权重退化）、"
     "日频（成本吃光）、制度类（门槛卡死）。</div>",
     "<h2>唯一活着的</h2>"]

idx = 0
for r in ALIVE:
    h.append(f"<div class='card alive'><h3>{r['title']}<span class='tag g'>过门槛</span></h3>"
             f"<div class='nums'><span>CAGR <b class='k'>{fmt(r['cagr'])}</b></span>"
             f"<span>Sharpe <b>{r['sharpe']}</b></span>"
             f"<span>MaxDD <b class='kr'>{fmt(r['dd'])}</b></span>"
             f"<span>超额 <b class='k'>{fmt(r['ex'])}</b></span></div>"
             f"<div class='ch' id='c{idx}'></div>"
             f"<div class='why'><b>诚实说：</b>{r['why']}</div>{srcblock(r['src'])}</div>")
    r["ci"] = idx
    idx += 1

h.append("<h2>死亡的</h2>")
for r in DEAD:
    h.append(f"<div class='card'><h3>{r['title']}<span class='tag r'>不合格</span></h3>"
             f"<div class='nums'><span>CAGR <b>{fmt(r['cagr'])}</b></span>"
             f"<span>Sharpe <b>{r['sharpe']}</b></span>"
             f"<span>MaxDD <b>{fmt(r['dd'])}</b></span>"
             f"<span>超额 <b>{fmt(r['ex'])}</b></span></div>"
             f"<div class='ch' id='c{idx}'></div>"
             f"<div class='why'><b>死因：</b>{r['num']}。{r['why']}</div>{srcblock(r['src'])}</div>")
    r["ci"] = idx
    idx += 1

h.append(f"<div class='card'><h3>{PEAD[0]}<span class='tag r'>不合格</span></h3>"
         f"<div class='nums'><span>超额 <b class='kr'>{PEAD[1]}</b></span></div>"
         f"<div class='why'><b>死因：</b>{PEAD[2]}</div>{srcblock('pead.py')}</div>")

h.append("<div class='card'><h3>转债申购（制度类）<span class='tag r'>不达标</span></h3>"
         "<div class='nums'><span>5万三年 <b>+2.95%</b></span><span>年化 <b>0.98%</b></span>"
         "<span>153 只</span><span>破发 <b>1</b></span></div>"
         "<div class='why'><b>死因：</b>不用市值，但网上中签率 0.001%-0.03%，顶格 1000 手期望中 0.1 签。"
         "2024-2026 三年 153 只，5 万账户累计捡 1,476 元，年化 0.98%。破发靠首日收盘算，只有万凯转债一只。"
         "要每天盯申购日历，收益不够一顿饭。</div>"
         "<details><summary>源码 · fetch_cbipo2.py / analyze_cbipo.py</summary><pre>"
         + _html.escape(_read_src("analyze_cbipo.py")) + "</pre></details></div>")

h.append("<h2>汇总表</h2><table><tr><th>策略</th><th>CAGR</th><th>Sharpe</th><th>MaxDD</th><th>结论</th></tr>")
for r in rows:
    h.append(f"<tr><td>{r['title']}</td><td class='{'k' if r['alive'] else ''}'>{fmt(r['cagr'])}</td>"
             f"<td>{r['sharpe']}</td><td>{fmt(r['dd'])}</td>"
             f"<td>{'活着' if r['alive'] else '死'}</td></tr>")
h.append("</table>")

h.append("<h2>待选（没过全部门槛但值得跟踪）</h2>"
         "<div class='card'><h3>size+trend × 红利低波 50/50<span class='tag g'>待选</span></h3>"
         "<div class='nums'><span>CAGR <b class='k'>+15.21%</b></span><span>Sharpe <b>1.072</b></span>"
         "<span>MaxDD <b class='kr'>-15.42%</b></span><span>超额 <b class='k'>+8.10%</b></span></div>"
         "<div class='why'>全表风险收益比最好：Sharpe 1.07（单 trend 0.945）、回撤 −15.4%（单 trend −24.2%）。"
         "唯一不过的是 2025-26 合计超额 −9.9pp（2025 红利腿跑输）。留着跟踪，不调权重。</div>"
         + srcblock("combo.py") + "</div>")

h.append("<h2>基础设施</h2><div class='card'>" + srcblock("qvcore/core.py") + srcblock("qvcore/data.py") + "</div>")

h.append("""<h2>剩下的路</h2><div class='card'><div class='why'>
<b>1. 转债申购</b>（未测）：不用市值、顶格100万、每签1000元，5万账户期望 2-3%/年。<br>
<b>2. 双风控叠加</b>：trend 和 vol 两条独立机制，w=min(两者) 可能兼顾。<br>
<b>3. 周频风控</b>：月频滞后、日频被成本吃，周频是中间态。<br>
<b>4. 账户到 10 万</b>：开创业板，打新 3.52% 叠加 size+trend。<br>
</div></div>
<h2>不再碰的</h2><div class='card'><div class='why'>
从日线挖因子 · 事件驱动 · 任何日频 · 纯技术指标 · 动量（A股反转市）
</div></div>""")

# 数据 + 渲染脚本
payload = {str(r["ci"]): r["data"] for r in rows if r["data"]}
payload = {int(k): v for k, v in payload.items()}

JS = """
const D = """ + json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str) + """;
const COLORS = ["#3ddc97","#5aa9ff","#ffb454","#c792ea","#6bd5c0","#ff8a65","#9ccc65"];
Object.entries(D).forEach(function(e){
  var i = e[0], o = e[1];
  var el = document.getElementById('c'+i);
  if(!el || !window.echarts) return;
  var ch = echarts.init(el, null, {renderer:'canvas'});
  var last = o.s.filter(function(x){return x!=null;}).pop() || 1;
  var color = last >= 1 ? '#3ddc97' : '#ff5c72';
  var series = [
    {name:'策略', type:'line', data:o.s, showSymbol:false, smooth:false,
     lineStyle:{width:1.7,color:color}, itemStyle:{color:color}},
  ];
  if(o.b && o.b.length){
    series.push({name:'全市场等权', type:'line', data:o.b, showSymbol:false,
      lineStyle:{width:1,color:'#707a8c'}, itemStyle:{color:'#707a8c'}});
  }
  series.push({name:'回撤', type:'line', xAxisIndex:1, yAxisIndex:1, data:o.dd,
    showSymbol:false, lineStyle:{width:.7,color:'#ff5c72'},
    areaStyle:{color:'rgba(255,92,114,.18)'}, itemStyle:{color:'#ff5c72'}});
  ch.setOption({
    backgroundColor:'transparent', animation:false,
    tooltip:{trigger:'axis', confine:true,
      axisPointer:{type:'cross',label:{backgroundColor:'#2a303c',fontSize:10}},
      backgroundColor:'rgba(14,17,23,.94)', borderColor:'#2a303c',
      textStyle:{color:'#d7dbe3',fontSize:11},
      formatter:function(ps){
        var t = ps[0].axisValue;
        var lines = [t];
        ps.forEach(function(p){
          if(p.value==null) return;
          if(p.seriesName==='回撤') lines.push('回撤 ' + (p.value*100).toFixed(2) + '%');
          else lines.push(p.seriesName + ' ' + Number(p.value).toFixed(3) + 'x');
        });
        return lines.join('<br>');
      }},
    axisPointer:{link:[{xAxisIndex:'all'}]},
    grid:[{left:44,right:12,top:8,height:'60%'},{left:44,right:12,top:'76%',height:'17%'}],
    xAxis:[
      {type:'category',data:o.d,boundaryGap:false,axisLine:{lineStyle:{color:'#232935'}},
       axisLabel:{show:false},axisTick:{show:false},splitLine:{show:false}},
      {type:'category',gridIndex:1,data:o.d,boundaryGap:false,
       axisLine:{lineStyle:{color:'#232935'}},axisTick:{show:false},
       axisLabel:{color:'#5f6a7c',fontSize:9,interval:Math.max(1,Math.floor(o.d.length/5))}}
    ],
    yAxis:[
      {type:'value',scale:true,
       axisLabel:{color:'#5f6a7c',fontSize:9,formatter:function(v){return v.toFixed(1)+'x';}},
       splitLine:{lineStyle:{color:'#1a1f28'}},axisLine:{show:false},axisTick:{show:false}},
      {type:'value',gridIndex:1,max:0,
       axisLabel:{color:'#5f6a7c',fontSize:9,formatter:function(v){return (v*100).toFixed(0)+'%';}},
       splitLine:{show:false},axisLine:{show:false},axisTick:{show:false}}
    ],
    series:series,
    dataZoom:[{type:'inside',xAxisIndex:[0,1],zoomOnMouseWheel:true,moveOnMouseMove:true}]
  });
  window.addEventListener('resize', function(){ch.resize();});
});
"""
h.append(f"<script>{JS}</script></div></body></html>")
if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(h), encoding="utf-8")
    print("wrote", OUT, OUT.stat().st_size, "bytes, charts", len(payload))
