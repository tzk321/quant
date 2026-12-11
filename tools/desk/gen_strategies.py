#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""strategies.html 生成器 —— 跟 desk.html 同一真源。

以前这页是 gen_html.py 自己维护一套 G（18 条，另一套标题、另一套数），
跟 gen_desk 的 29 条永远对不上。现在直接 import gen_desk，拿它的 G / EXTRA /
pick() / series() / _counts()，数字跟「完整总览」一字不差。
"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
import html as _html
import json

import gen_desk as gd
from qvcore.paths import QLIB


def _nav(row, prefix):
    hit = gd.pick(prefix)
    if not hit:
        return None, None
    nav = None
    try:
        import pandas as pd
        if (hit[0] / "nav.csv").exists():
            nav = gd.series(pd.read_csv(hit[0] / "nav.csv", index_col=0))
    except Exception:
        nav = None
    return nav, hit[0].name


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
.tag.y{background:#3a3114;color:#ffb454}
.nums{display:flex;flex-wrap:wrap;gap:14px;margin:6px 0 2px;font-size:12.5px;color:#8a93a2}
.nums b{color:#fff;font-weight:600}
.k{color:#3ddc97}.kr{color:#ff5c72}
.ch{width:100%;height:250px;margin:4px 0 2px}
.why{color:#9aa3b2;font-size:13px;margin:8px 0 8px}
.why b{color:#ffb454}
.run{font-size:11px;color:#3d4757}
.nograph{font-size:12px;color:#4a5364;padding:8px 0}
.year{font-size:11.5px;color:#6f788a;margin:2px 0 4px}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:8px}
th,td{padding:7px 8px;text-align:right;border-bottom:1px solid #1a1f28}
th:first-child,td:first-child{text-align:left}
th{color:#6f788a;font-weight:500}
"""


def build():
    C = gd._counts()
    h = ["<!doctype html><html><head><meta charset='utf-8'>",
         "<meta name='viewport' content='width=device-width,initial-scale=1'>",
         "<title>量化策略总览</title><style>%s</style>" % CSS,
         "<script src='echarts.min.js'></script></head><body><div class='wrap'>",
         "<a href='index.html' style=\"display:inline-block;color:#4a9eff;text-decoration:none;"
         "font-size:12.5px;margin-bottom:10px\">← 量化台</a>",
         "<h1>量化策略总览</h1>",
         "<div class='sub'>%s · %d 条路，%d 死 %d 活（%d 条独立 + %d 条参数对照）· "
         "净值 / 基准 / 回撤 · 数字与「完整总览」同一真源</div>"
         % (gd.NOW[:10], C["total"], C["dead"], C["alive"], C["independent"], C["variant"]),
         "<div class='note'><b>一句话：公开日线上能挖的东西挖完了。</b> "
         "死法五类：追热点（信息公开即顶）、基本面（A股不看报表）、跨资产（集中度或权重退化）、"
         "日频（成本吃光）、制度类（门槛卡死）。</div>",
         "<h2>判决表</h2><div class='card'><table>"
         "<tr><th>策略</th><th>CAGR</th><th>Sharpe</th><th>MaxDD</th><th>超额</th><th>判决</th></tr>"]

    data = {}
    idx = 0
    rows = []
    for title, prefix, verdict, why, alive in gd.G:
        hit = gd.pick(prefix)
        st = (hit[1].get("strat") if hit else {}) or {}
        cagr, sh, dd = st.get("cagr"), st.get("sharpe"), st.get("maxdd")
        ex = (hit[1].get("excess_cagr") if hit else None)
        ov = gd.OVERRIDE.get(title)
        nav, runname = _nav(title, prefix)
        label, cls = gd.PRIOR[verdict]
        rows.append((title, cagr, sh, dd, ex, label, cls, nav, runname, ov, why, alive, st))
    for title, verdict, num, why in gd.EXTRA:
        label, cls = gd.PRIOR.get(verdict, ("—", "y"))
        rows.append((title, None, None, None, None, label, cls, None, "",
                     dict(num=num), why, False, {}))

    for (title, cagr, sh, dd, ex, label, cls, nav, runname, ov, why, alive, st) in rows:
        h.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                 "<td><span class='tag %s'>%s</span></td></tr>"
                 % (_html.escape(title), gd.fmt(cagr, 2, True), gd.fmt(sh, 3),
                    gd.fmt(dd, 2, True), gd.fmt(ex, 2, True), cls, label))
    h.append("</table></div>")

    h.append("<h2>逐条明细与净值</h2>")
    idx = 0
    for (title, cagr, sh, dd, ex, label, cls, nav, runname, ov, why, alive, st) in rows:
        by_year = st.get("by_year") or {}
        yr = " · ".join("%s %+.1f%%" % (k, v * 100) for k, v in sorted(by_year.items()))
        h.append("<div class='card %s'><h3>%s<span class='tag %s'>%s</span></h3>"
                 % ("alive" if alive else "", _html.escape(title), cls, label))
        if ov:
            h.append("<div class='nums'><span>%s</span></div>" % _html.escape(ov["num"]))
        elif cagr is not None or sh is not None:
            h.append("<div class='nums'><span>CAGR <b class='%s'>%s</b></span>"
                     "<span>Sharpe <b>%s</b></span><span>MaxDD <b class='kr'>%s</b></span>"
                     "<span>超额 <b class='%s'>%s</b></span></div>"
                     % ("k" if (cagr or 0) > 0 else "kr", gd.fmt(cagr, 2, True),
                        gd.fmt(sh, 3), gd.fmt(dd, 2, True),
                        "k" if (ex or 0) > 0 else "kr", gd.fmt(ex, 2, True)))
        if yr:
            h.append("<div class='year'>%s</div>" % yr)
        if nav:
            data[idx] = nav
            h.append("<div class='ch' id='c%d'></div>" % idx)
        elif not ov:
            h.append("<div class='nograph'>无净值曲线</div>")
        h.append("<div class='why'>%s</div>" % _html.escape(why))
        if runname:
            h.append("<div class='run'>run %s</div>" % _html.escape(runname))
        h.append("</div>")
        idx += 1

    # 画图脚本：跟 gen_desk 同一种写法
    js = ["<script>var DATA=%s;" % json.dumps(data, ensure_ascii=False),
          "function mk(id,D){var el=document.getElementById(id);if(!el||!window.echarts)return null;"
          "var ch=echarts.init(el,null,{renderer:'canvas'});"
          "var ser=[{name:'净值',type:'line',data:D.s,showSymbol:false,lineStyle:{width:1.4,color:'#3ddc97'},itemStyle:{color:'#3ddc97'}}];"
          "if(D.b&&D.b.length){ser.push({name:'基准',type:'line',data:D.b,showSymbol:false,lineStyle:{width:1,color:'#5f6a7c'},itemStyle:{color:'#5f6a7c'}});}"
          "ser.push({name:'回撤',type:'line',yAxisIndex:1,data:D.dd,showSymbol:false,lineStyle:{width:1,color:'rgba(255,92,114,.75)'},itemStyle:{color:'#ff5c72'},areaStyle:{color:'rgba(255,92,114,.08)'}});"
          "var opt={backgroundColor:'transparent',animation:false,"
          "tooltip:{trigger:'axis'},"
          "legend:{data:['净值','基准','回撤'],textStyle:{color:'#7d8699',fontSize:10},top:0,right:0,itemWidth:10,itemHeight:8},"
          "grid:{left:38,right:36,top:26,bottom:22},"
          "xAxis:{type:'category',data:D.d,axisLabel:{color:'#7d8699',fontSize:9},axisLine:{lineStyle:{color:'#232935'}},axisTick:{show:false}},"
          "yAxis:[{type:'value',scale:true,axisLabel:{color:'#7d8699',fontSize:9},splitLine:{lineStyle:{color:'#1a1f28'}},axisLine:{show:false},axisTick:{show:false}},"
          "{type:'value',max:0,axisLabel:{color:'#ff5c72',fontSize:9,formatter:'{value}%'},splitLine:{show:false},axisLine:{show:false},axisTick:{show:false}}],"
          "series:ser};"
          "ch.setOption(opt);return ch;}"]
    js.append("var CS=[];for(var k in DATA){CS.push(mk('c'+k,DATA[k]));}")
    js.append("window.addEventListener('resize',function(){CS.forEach(function(c){c&&c.resize();});});")
    js.append("</script></div></body></html>")
    h.extend(js)

    doc = "".join(h)
    out = str(QLIB / "strategies.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(doc)
    print("strategies ok", out, len(doc), "bytes · rows", len(rows), "charts", len(data))
    return doc


if __name__ == "__main__":
    build()
