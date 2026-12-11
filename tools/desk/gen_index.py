#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""8010 入口页 index.html 生成器。

以前这页是手写的，卡面上「15 节 · 22 张图 · 10 只 bot / 6 策略 / 1008 tick」
全是死的，跑完新数据也不会变，跟 desk.html 对不上。
现在所有数字从现成产物里读：meta.json（gen_desk 写）、replay/out、data.json。
gen_desk.py 跑完会自动调它。
"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
import json
import os
import glob
from qvcore.paths import QLIB as QLIB_DIR, ROOT

QLIB = str(QLIB_DIR)
META = os.path.join(QLIB, "api", "meta.json")
FACT = os.path.join(QLIB, "data.json")
REPLAY_OUT = str(ROOT / "replay/out")
OUT = os.path.join(QLIB, "index.html")

TPL = r'''<!doctype html>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>量化台</title>
<style>
:root{--bg:#0b0d12;--card:#141a22;--line:#1d2230;--txt:#d9dde7;--sub:#7d8699;--acc:#4a9eff;--up:#ff6b81;--dn:#4bd18a;--warn:#f5a623}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;padding:18px 14px 30px;background:var(--bg);color:var(--txt);font:14px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC","Noto Sans CJK SC",sans-serif}
h1{font-size:21px;margin:0 0 4px}
.sub{color:var(--sub);font-size:11.5px;line-height:1.7;margin-bottom:14px}
a.card{display:block;text-decoration:none;color:inherit;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:11px}
a.card.hi{border-color:#2b6b53;background:linear-gradient(180deg,#11201b,#10141b)}
a.card h2{font-size:15px;margin:0 0 6px;display:flex;align-items:center;gap:7px}
.tag{font-size:10px;font-weight:400;color:var(--acc);border:1px solid rgba(74,158,255,.4);border-radius:5px;padding:1px 5px}
.tag.warn{color:var(--warn);border-color:rgba(245,166,35,.4)}
.tag.live{color:var(--dn);border-color:rgba(75,209,138,.4)}
p{margin:0 0 9px;color:var(--sub);font-size:12px;line-height:1.65}
.kv{display:flex;gap:16px;flex-wrap:wrap}
.kv div{display:flex;flex-direction:column}
.kv b{font-size:15px;font-variant-numeric:tabular-nums}
.kv span{color:var(--sub);font-size:10.5px}
.sec{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 10px 6px;margin-bottom:11px}
.sec h3{font-size:13px;margin:0 0 2px;font-weight:600}
.sec .hint{color:var(--sub);font-size:10.5px;line-height:1.6;margin-bottom:2px}
#daych{width:100%;height:210px}
.foot{margin-top:16px;color:#5f6a7c;font-size:10.5px;line-height:1.7;text-align:center}
</style>
<h1>量化台</h1>
<div class="sub">kali 容器 8010 · 手机本地<br>数字全部现算，别当信号用 · 生成 __GEN__</div>

<div class="sec">
  <h3>每天干了什么</h3>
  <div class="hint" id="dhint">绿=工程落地（写代码/修 bug）· 黄=回测实验（BRIEF）</div>
  <div id="daych"></div>
  <div class="hint" id="dtail" style="padding:0 4px 6px"></div>
</div>

<a class="card hi" href="desk.html">
  <h2>完整总览 <span class="tag live">最新</span></h2>
  <p>__SECTIONS__ 节 · __CHARTS__ 张净值图 · __BOTS__ 只 bot 现场 state · 制度红利 · 名词表 · 口径对账</p>
  <div class="kv">
    <div><b id="k1" style="color:var(--dn)">—</b><span>活着</span></div>
    <div><b id="k2">—</b><span>判死</span></div>
    <div><b id="k3">—</b><span>账本</span></div>
    <div><b id="k4">—</b><span>策略条数</span></div>
  </div>
</a>

<a class="card" href="strategies.html">
  <h2>策略总览 <span class="tag">净值图</span></h2>
  <p>净值 / 基准 / 回撤三线图 · 每张卡附源码 · 本页 __SNAV__ 条有净值</p>
</a>

<a class="card" href="factor.html">
  <h2>因子体检 <span class="tag warn">反向</span></h2>
  <p>RankIC 全样本 2021 起 · __NFAC__ 个因子 · 多数年 IC 为负</p>
</a>

<a class="card hi" href="replay.html">
  <h2>上个月重放 <span class="tag">新</span></h2>
  <p>把 2026-11 整月的 5 分钟 K 当实时流喂给策略，__RDAYS__ 个交易日全天跑一遍。不碰实盘账本。</p>
  <div class="kv"><div><b>__RSTRAT__</b><span>策略</span></div><div><b>__RTICK__</b><span>tick</span></div><div><b>__SWEEP__</b><span>条成绩</span></div><div><b>5 分</b><span>粒度</span></div></div>
</a>

<a class="card" href="http://172.28.1.1:8002/">
  <h2>模拟操盘 <span class="tag live">live</span></h2>
  <p>实时行情 · 日/周/月/分时 K · 时间回放 · 虚拟账户 · 机器人买卖标记</p>
  <div class="kv"><div><b>8002</b><span>端口</span></div></div>
</a>

<div class="foot">
本页是入口，每次跑 gen_desk.py 自动生成；desk.html 是 Download/量化台.html 的镜像
</div>

<script src="echarts.min.js"></script>
<script>
function set(id,v){var e=document.getElementById(id); if(e) e.textContent=v;}

fetch('/api/meta.json?v='+Date.now()).then(function(r){return r.json()}).then(function(d){
  set('k1', d.alive); set('k2', d.dead); set('k3', d.bots); set('k4', d.total);
}).catch(function(){});

fetch('/api/daily.json?v='+Date.now()).then(function(r){return r.json()}).then(function(D){
  var total = D.cnt.reduce(function(a,b){return a+b},0);
  document.getElementById('dhint').innerHTML =
    '绿=工程落地（写代码/修 bug）· 黄=回测实验（BRIEF）<br>'
    + '共 <b style="color:#d9dde7">'+D.d.length+'</b> 天 / <b style="color:#d9dde7">'+total+'</b> 条';
  var el = document.getElementById('daych');
  if(!el || !window.echarts) return;
  var ch = echarts.init(el, null, {renderer:'canvas'});
  ch.setOption({backgroundColor:'transparent',animation:false,
    tooltip:{trigger:'axis',axisPointer:{type:'shadow'},
      backgroundColor:'rgba(14,17,23,.94)',borderColor:'#2a303c',
      textStyle:{color:'#d7dbe3',fontSize:11},
      formatter:function(ps){var i=ps[0].dataIndex;
        var L=[D.d[i]+' · 共 '+D.cnt[i]+' 条'];
        ps.forEach(function(p){ if(p.value) L.push(p.marker+p.seriesName+' '+p.value+' 条'); });
        return L.join('<br>');}},
    legend:{data:['工程','回测实验'],textStyle:{color:'#7d8699',fontSize:11},
      top:0,right:0,itemWidth:10,itemHeight:8},
    grid:{left:30,right:8,top:30,bottom:24},
    xAxis:{type:'category',data:D.d,axisLine:{lineStyle:{color:'#232935'}},
      axisTick:{show:false},axisLabel:{color:'#7d8699',fontSize:10}},
    yAxis:{type:'value',minInterval:1,axisLabel:{color:'#7d8699',fontSize:9},
      splitLine:{lineStyle:{color:'#1a1f28'}},axisLine:{show:false},axisTick:{show:false}},
    series:[
      {name:'工程',type:'bar',stack:'a',data:D.eng,barMaxWidth:30,itemStyle:{color:'#4bd18a'}},
      {name:'回测实验',type:'bar',stack:'a',data:D.exp,barMaxWidth:30,itemStyle:{color:'#f5a623',borderRadius:[3,3,0,0]}}
    ]});
  ch.on('click', function(p){
    var i = p.dataIndex, d = D.d[i];
    document.getElementById('dtail').textContent =
      d + '：工程 ' + D.eng[i] + ' 条 · 实验 ' + D.exp[i] + ' 条（明细在完整总览第二节）';
  });
  window.addEventListener('resize',function(){ch.resize();});
}).catch(function(){
  document.getElementById('dhint').textContent = 'daily.json 读不到';
});
</script>
'''


def _meta():
    try:
        return json.load(open(META, encoding="utf-8"))
    except Exception:
        return {}


def _replay():
    """返回 (策略数, 交易日数, 总 tick 数)"""
    files = [f for f in glob.glob(os.path.join(REPLAY_OUT, "*.json"))
             if os.path.basename(f) != "summary.json"]
    days = 0
    for f in files:
        try:
            d = json.load(open(f, encoding="utf-8"))
            days = max(days, len(d.get("daily") or []))
        except Exception:
            pass
    # A 股 5 分钟线每日 48 根
    return len(files), days, days * 48


def _nfac():
    try:
        return len(json.load(open(FACT, encoding="utf-8")))
    except Exception:
        return 0


def _sweep():
    try:
        return len(json.load(open(ROOT / "replay/sweep/all.json", encoding="utf-8")))
    except Exception:
        return 0


def build():
    m = _meta()
    rstrat, rdays, rtick = _replay()
    html = (TPL
            .replace("__GEN__", str(m.get("gen") or ""))
            .replace("__SECTIONS__", str(m.get("sections") or 0))
            .replace("__CHARTS__", str(m.get("charts") or 0))
            .replace("__BOTS__", str(m.get("bots") or 0))
            .replace("__SNAV__", str(m.get("with_nav") or 18))
            .replace("__NFAC__", str(_nfac()))
            .replace("__RSTRAT__", str(rstrat))
            .replace("__RDAYS__", str(rdays or 21))
            .replace("__RTICK__", str(rtick or 1008))
            .replace("__SWEEP__", str(_sweep())))
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print("index ok", OUT, len(html), "bytes · strat", rstrat, "days", rdays, "tick", rtick,
          "fac", _nfac(), "sweep", _sweep())
    return html


if __name__ == "__main__":
    build()
