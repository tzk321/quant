#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 replay/out/*.json 渲染成一页独立 HTML（8010 直接看，不用翻长页）。"""
import json
import os
import time
import sys
from qvcore.paths import ROOT, QLIB

OUT_DIR = str(ROOT / "replay/out")
DST = str(QLIB / "replay.html")
NAMES = {"ai": "AI 自适应", "brk": "唐奇安突破", "cppi": "CPPI 保本",
         "mom": "动量轮动", "pb": "PB 低估值", "rev": "超跌反转",
         "size": "小市值 50", "combo": "组合 50/50",
         "bot": "主策略+做T", "bot_aggr": "激进做T"}


def load():
    rows = []
    if not os.path.isdir(OUT_DIR):
        return rows
    for fn in sorted(os.listdir(OUT_DIR)):
        if not fn.endswith(".json") or fn == "summary.json":
            continue
        try:
            d = json.load(open(os.path.join(OUT_DIR, fn), encoding="utf-8"))
        except Exception:
            continue
        st = d.get("stats") or {}
        rows.append({"p": d.get("profile") or fn[:-5], "st": st,
                     "daily": d.get("daily") or [], "trades": d.get("trades") or []})
    rows.sort(key=lambda r: -(r["st"].get("ret") or -999))
    return rows


SWEEP = str(ROOT / "replay/sweep/all.json")


def sweep_rows():
    try:
        return json.load(open(SWEEP, encoding="utf-8"))
    except Exception:
        return []


def sweep_html():
    rows = sweep_rows()
    if not rows:
        return "<div class='card'><div class='why'>还没有全量成绩，跑 sweep.py。</div></div>"
    up = [r for r in rows if (r.get("ret") or 0) > 0]
    trs = []
    for r in rows:
        ret = r.get("ret")
        if ret is None:
            continue
        cls = "up" if ret > 0 else ("dn" if ret < 0 else "")
        kind = "重放" if r.get("kind") == "replay5m" else "回测"
        trs.append("<tr><td>%s<span class='sub'>%s</span></td><td class='%s'>%+.2f%%</td>"
                   "<td>%.2f%%</td><td class='sub'>%s</td></tr>"
                   % (r["name"], "", cls, ret, r.get("mdd") or 0, kind))
    return ("<div class='card'><div class='why'>"
            "<b>%d 条</b>在 2026-11 这一个月的成绩。净值型直接切 11 月区间算；"
            "有 10 只跑的是 5 分钟重放（标「重放」）。"
            "<br>共 <b>%d</b> 条，涨 <b class='up'>%d</b> / 跌 <b class='dn'>%d</b> / 平 %d。"
            "<b>0.00%% 有两种</b>：一是策略本来空仓（趋势风控没触发），二是当月没有成交。"
            "</div><table><thead><tr><th>策略</th><th>11 月</th><th>回撤</th><th>来源</th></tr></thead>"
            "<tbody>%s</tbody></table></div>"
            % (len(rows), len(rows), len(up), len([r for r in rows if (r.get("ret") or 0) < 0]),
               len([r for r in rows if (r.get("ret") or 0) == 0]), "".join(trs)))



def main():
    rows = load()
    if not rows:
        html = "<p>还没有数据，先跑 replay/run_all.py</p>"
    else:
        tr = []
        for r in rows:
            ret = r["st"].get("ret") or 0
            cls = "up" if ret > 0 else ("dn" if ret < 0 else "")
            tr.append(
                "<tr><td>%s <span class='sub'>%s</span></td>"
                "<td class='%s'>%+.2f%%</td><td>%.2f%%</td><td>%s</td><td>%s</td></tr>"
                % (NAMES.get(r["p"], r["p"]), r["p"], cls, ret,
                   r["st"].get("mdd") or 0,
                   "{:,.0f}".format(r["st"].get("final") or 0),
                   r["st"].get("trades") or 0))

        cards = []
        js = {}
        for i, r in enumerate(rows):
            if not r["daily"]:
                continue
            d0 = r["daily"][0]["v"] or 1
            js[str(i)] = {"x": [d["d"][5:] for d in r["daily"]],
                          "y": [round((d["v"] / d0 - 1) * 100, 2) for d in r["daily"]]}
            ts = [t for t in r["trades"] if t.get("side")][-12:]
            trows = "".join(
                "<li><b class='%s'>%s</b> %s %s @%.2f ×%d <span class='sub'>%s</span></li>"
                % ("up" if t["side"] == "buy" else "dn", "买" if t["side"] == "buy" else "卖",
                   t.get("at", "")[5:16], t.get("name") or t.get("code"),
                   t.get("price") or 0, t.get("qty") or 0,
                   (t.get("reason") or "")[:22])
                for t in ts)
            cards.append(
                "<div class='card'><h3>%s<span class='tag'>%s</span></h3>"
                "<div class='nums'><span>月收益 <b class='%s'>%+.2f%%</b></span>"
                "<span>回撤 <b>%.2f%%</b></span><span>笔数 <b>%s</b></span></div>"
                "<div class='ch' id='r%d'></div>"
                "<div class='why'>最近成交</div><ul class='tl'>%s</ul></div>"
                % (NAMES.get(r["p"], r["p"]), r["p"],
                   "up" if (r["st"].get("ret") or 0) > 0 else "dn",
                   r["st"].get("ret") or 0, r["st"].get("mdd") or 0,
                   r["st"].get("trades") or 0, i, trows))

        html = """
<div class="card">
  <div class="why">
    把 <b>2026-11 整月</b> 的 5 分钟 K 线当实时行情流喂给策略：<code>now()</code> 拨回当时、
    日 K 只到那一刻、买一卖一取当时那根的收盘价。<b>21 个交易日 × 48 格 = 1008 个 tick</b>，
    每格都完整走一遍策略。账本写在 <code>replay/states/</code>，不碰实盘。
    <br>5 分钟是免费数据的极限（1 分钟历史东财只给当天、baostock 报 10040、新浪上限 4 天）。
  </div>
  <table><thead><tr><th>策略</th><th>月收益</th><th>最大回撤</th><th>期末</th><th>笔数</th></tr></thead>
  <tbody>__ROWS__</tbody></table>
</div>
__CARDS__
"""
    sweep = sweep_html()

    doc = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>上个月 5 分钟重放</title>
<style>
:root{--bg:#0b0d12;--card:#141a22;--line:#1d2230;--txt:#d9dde7;--sub:#7d8699;--up:#3ddc97;--dn:#ff5c72}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;padding:16px 12px 30px;background:var(--bg);color:var(--txt);
 font:14px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
a.back{color:#5f6a7c;text-decoration:none;font-size:12px}
h1{font-size:19px;margin:6px 0 10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:13px;margin-bottom:11px}
.card h3{font-size:14px;margin:0 0 8px;display:flex;gap:8px;align-items:center}
.tag{font-size:10px;font-weight:400;color:#4a9eff;border:1px solid rgba(74,158,255,.4);
 border-radius:5px;padding:0 5px}
.nums{display:flex;gap:16px;flex-wrap:wrap;margin-bottom:6px;font-size:12px;color:var(--sub)}
.nums b{font-size:14px;color:var(--txt);font-variant-numeric:tabular-nums}
.up{color:var(--up)}.dn{color:var(--dn)}
.why{color:var(--sub);font-size:11.5px;line-height:1.7;margin:8px 0 4px}
.sub{color:#5f6a7c;font-size:10.5px}
table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}
th{text-align:left;color:var(--sub);font-weight:400;font-size:11px;padding:5px 4px;
 border-bottom:1px solid var(--line)}
td{padding:6px 4px;border-bottom:1px solid #171c24;font-variant-numeric:tabular-nums}
.ch{width:100%;height:150px}
h2.sect{font-size:14px;color:#9aa4b6;font-weight:600;margin:18px 0 8px;padding-left:2px}
ul.tl{list-style:none;margin:4px 0 0;padding:0;font-size:11.5px;color:#b9c0cd}
ul.tl li{padding:3px 0;border-bottom:1px solid #171c24}
code{color:#8fd0ff;font-size:11px}
</style>
<a class="back" href="index.html">← 量化台</a>
<h1>上个月全部策略成绩</h1>
<h2 class="sect">一、全部策略（2026-11）</h2>
__SWEEP__
<h2 class="sect">二、5 分钟实时重放明细</h2>
__MAIN__
<script src="echarts.min.js"></script>
<script>
var R = __RJS__;
Object.keys(R).forEach(function(k){
  var o=R[k], el=document.getElementById('r'+k);
  if(!el||!window.echarts) return;
  var ch=echarts.init(el,null,{renderer:'canvas'});
  var last=o.y.length?o.y[o.y.length-1]:0;
  var col=last>=0?'#3ddc97':'#ff5c72';
  ch.setOption({backgroundColor:'transparent',animation:false,
    tooltip:{trigger:'axis',confine:true,backgroundColor:'rgba(14,17,23,.94)',
      borderColor:'#2a303c',textStyle:{color:'#d7dbe3',fontSize:11},
      formatter:function(p){return p[0].axisValue+'<br>累计 '+(p[0].value>0?'+':'')+p[0].value+'%';}},
    grid:{left:44,right:8,top:8,bottom:20},
    xAxis:{type:'category',data:o.x,boundaryGap:false,
      axisLabel:{color:'#5f6a7c',fontSize:9,interval:Math.max(1,Math.floor(o.x.length/4))},
      axisLine:{lineStyle:{color:'#232935'}},axisTick:{show:false}},
    yAxis:{type:'value',scale:true,axisLabel:{color:'#5f6a7c',fontSize:9,
      formatter:function(v){return v+'%';}},splitLine:{lineStyle:{color:'#1a1f28'}},
      axisLine:{show:false},axisTick:{show:false}},
    series:[{type:'line',data:o.y,showSymbol:false,lineStyle:{width:1.8,color:col},
      itemStyle:{color:col},areaStyle:{color:'rgba(61,220,151,.10)'}}]});
  window.addEventListener('resize',function(){ch.resize();});
});
</script>
<p class="sub">生成于 __GEN__ · 数据 replay/out/</p>
"""
    doc = (doc.replace("__SWEEP__", sweep)
              .replace("__MAIN__", html)
              .replace("__ROWS__", "".join(tr))
              .replace("__CARDS__", "".join(cards))
              .replace("__RJS__", json.dumps(js, ensure_ascii=False, separators=(",", ":")))
              .replace("__GEN__", time.strftime("%Y-%m-%d %H:%M")))

    with open(DST, "w", encoding="utf-8") as f:
        f.write(doc)
    print("wrote", DST, os.path.getsize(DST), "bytes")


if __name__ == "__main__":
    main()
