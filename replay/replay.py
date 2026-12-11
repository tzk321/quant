#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上个月「实时」重放：把 5 分钟 K 线当成行情流，按 09:35 … 15:00 一格一格喂给策略，
让策略以为自己在盘中实时跑（now() 被拨到那个时刻，报价/日 K/买一卖一都是那一刻的）。

用法：
  python3 replay.py --profiles ai brk cppi mom pb rev          # 只跑 botx 里的
  python3 replay.py --profiles ai --module botx
  python3 replay.py --all
输出：out/<profile>.json（逐日净值 + 成交 + 指标），out/summary.json
"""
import argparse
import copy
import json
import os
import sys
from datetime import datetime, timedelta
from qvcore.paths import SIM as SIM_DIR

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "out")
SIM = str(SIM_DIR)
sys.path.insert(0, SIM)

CN_OFF = timedelta(hours=8)

# ---------- 载入 ----------
K5 = json.load(open(os.path.join(DATA, "k5.json"), encoding="utf-8"))
DAILY = json.load(open(os.path.join(DATA, "daily.json"), encoding="utf-8"))

# 只取有 5 分钟数据的票
CODES = sorted(K5.keys())
# 全局时间轴：所有票出现过的 bar 时间戳（升序）
TS = sorted({b["date"] for c in CODES for b in K5[c]["klines"]})
# 每票 5m 按时间索引
K5I = {c: {b["date"]: b for b in K5[c]["klines"]} for c in CODES}


def ts_dt(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def day_of(s):
    return s[:10]


# 当日 5m 累计 -> 日 K 的「今日那根」
DAY_BARS = {}
for c in CODES:
    byday = {}
    for b in K5[c]["klines"]:
        byday.setdefault(day_of(b["date"]), []).append(b)
    DAY_BARS[c] = byday


class Clock:
    cur = None


def set_clock(s):
    Clock.cur = ts_dt(s)


# ---------- 每个时刻的「当日 K」+ 报价 ----------
_series_cache = {}


def series_at(code, tstr):
    """日线历史 + 当日（截至 tstr）合成的一根，用来喂 metrics"""
    key = (code, tstr)
    if key in _series_cache:
        return _series_cache[key]
    day = day_of(tstr)
    hist = [b for b in DAILY.get(code, []) if b["date"] < day]
    bars = [b for b in DAY_BARS[code].get(day, []) if b["date"] <= tstr]
    if bars:
        hist.append({
            "date": day,
            "open": bars[0]["open"],
            "high": max(b["high"] for b in bars),
            "low": min(b["low"] for b in bars),
            "close": bars[-1]["close"],
            "vol": sum(b["vol"] for b in bars),
        })
    out = hist[-400:]
    _series_cache[key] = out
    return out


def quote_at(code, tstr):
    day = day_of(tstr)
    bars = [b for b in DAY_BARS[code].get(day, []) if b["date"] <= tstr]
    if not bars:
        return None
    prev = None
    for b in reversed(DAILY.get(code, [])):
        if b["date"] < day:
            prev = b["close"]
            break
    last = bars[-1]
    px = last["close"]
    pct = ((px - prev) / prev * 100) if prev else 0.0
    tick = 0.01 if px >= 1 else 0.001
    return {
        "code": code, "name": K5[code].get("name") or code,
        "price": px, "prev": prev, "pct": round(pct, 2),
        "open": bars[0]["open"],
        "high": max(b["high"] for b in bars),
        "low": min(b["low"] for b in bars),
        "vol": sum(b["vol"] for b in bars),
        "amount": sum(b["vol"] for b in bars) * px,
        "time": tstr.replace("-", "").replace(" ", "").replace(":", "") + "00",
        "asks": [{"p": round(px + tick, 3)}],
        "bids": [{"p": round(px - tick, 3)}],
    }


# ---------- 补丁 ----------
def patch_module(mod, profile_name=None):
    """让模块以为现在是 Clock.cur，且行情来自重放数据"""
    def _now():
        return Clock.cur.replace(tzinfo=None) + timedelta(hours=0)

    mod.now = _now
    mod.ymd = lambda d=None: (_now() if d is None else d).strftime("%Y%m%d")
    mod.ymd_dash = lambda d=None: (_now() if d is None else d).strftime("%Y-%m-%d")

    def _kline(code, klt=101, fqt=1, limit=400):
        code = str(code)
        ts = Clock.cur.strftime("%Y-%m-%d %H:%M")
        day = ts[:10]
        if int(klt) == 1:
            # 免费源没有历史 1 分钟：退化为当日 5 分钟 bar（做T 的 ORB 区间照样成立）
            bars = [b for b in DAY_BARS.get(code, {}).get(day, []) if b["date"] <= ts]
            out = [dict(b) for b in bars]
        else:
            out = list(series_at(code, ts))
        if limit:
            out = out[-limit:]
        return {"code": code, "name": K5.get(code, {}).get("name") or code, "klines": out}

    def _quotes_batch(codes):
        out = []
        ts = Clock.cur.strftime("%Y-%m-%d %H:%M")
        for c in codes:
            q = quote_at(str(c), ts)
            if q:
                out.append(q)
        return out

    def _quote(code):
        ts = Clock.cur.strftime("%Y-%m-%d %H:%M")
        return quote_at(str(code), ts) or {}

    if hasattr(mod, "app"):
        mod.app.kline = _kline
        mod.app.quotes_batch = _quotes_batch
        mod.app.quote = _quote
        def _quant(code):
            ts = Clock.cur.strftime("%Y-%m-%d %H:%M")
            m = metrics_for(str(code), ts)
            if not m:
                return {}
            return {"code": str(code), "price": m["last"], "score": m.get("score"),
                    "strat": {"action": ("偏多" if (m.get("mom20") or 0) > 0 else "偏空"),
                              "bull": 1 if (m.get("mom20") or 0) > 5 else 0}}
        mod.app.quant = _quant

    # K 线不做跨时刻缓存
    if hasattr(mod, "KL_TTL"):
        mod.KL_TTL = 0
    if hasattr(mod, "cache"):
        mod.cache = lambda: {}

    # 账本落到 replay/states/，别污染实盘
    if profile_name and hasattr(mod, "paths"):
        os.makedirs(os.path.join(BASE, "states"), exist_ok=True)

        def _paths(p, _n=profile_name):
            return (os.path.join(BASE, "states", "x-%s.json" % _n),
                    os.path.join(BASE, "states", "x-%s.lock" % _n))
        mod.paths = _paths


def fresh_state(mod, p):
    init = float(p.get("init", 50000))
    return {"init": init, "cash": init, "pos": {}, "realized": 0.0, "fees": 0.0,
            "trades": [], "equity": [], "last": {},
            "created": Clock.cur.strftime("%Y-%m-%d %H:%M:%S")}


def metrics_for(code, tstr):
    """按时刻缓存指标，多 profile 共用"""
    key = (code, tstr)
    if key in _mcache:
        return _mcache[key]
    ks = series_at(code, tstr)
    m = None
    try:
        m = _M(ks)
    except Exception:
        m = None
    _mcache[key] = m
    return m


_mcache = {}
_M = None


def run_botx(profile, ticks):
    import importlib
    import botx
    importlib.reload(botx)
    p = botx.load_prof(profile)
    patch_module(botx, profile)
    set_clock(ticks[0])
    st = fresh_state(botx, p)
    st_path = os.path.join(BASE, "states", "x-%s.json" % profile)
    json.dump(st, open(st_path, "w"), ensure_ascii=False)

    daily_eq = []
    all_trades = []
    for tstr in ticks:
        set_clock(tstr)
        try:
            r = botx.tick(p, force=False, dry=False)
        except Exception as e:
            all_trades.append({"err": str(e), "at": tstr})
            continue
        for tr in (r.get("acted") or []):
            tr["at"] = tstr
            all_trades.append(tr)
        day = day_of(tstr)
        if not daily_eq or daily_eq[-1]["d"] != day:
            daily_eq.append({"d": day, "v": r.get("total"), "ts": tstr})
        else:
            daily_eq[-1].update({"v": r.get("total"), "ts": tstr})
    return {"profile": profile, "daily": daily_eq, "trades": all_trades,
            "final": daily_eq[-1]["v"] if daily_eq else p.get("init")}


def run_mod(module_name, tag):
    """跑自管账本的模块（bot.py / bot_aggr.py）：改 STATE 落到 replay/states。"""
    import importlib
    mod = importlib.import_module(module_name)
    importlib.reload(mod)
    os.makedirs(os.path.join(BASE, "states"), exist_ok=True)
    global _M
    import botx as _bx
    _M = _bx.metrics
    mod.STATE = os.path.join(BASE, "states", "%s.json" % tag)
    if os.path.exists(mod.STATE):
        os.remove(mod.STATE)
    patch_module(mod, None)
    set_clock(TS[0])
    st = mod.load_state()
    json.dump(st, open(mod.STATE, "w"), ensure_ascii=False)

    daily_eq, all_trades = [], []
    for tstr in TS:
        set_clock(tstr)
        try:
            # 主策略 + 做T 都走一遍
            for fn in ("tick", "t_tick"):
                if hasattr(mod, fn):
                    try:
                        r = getattr(mod, fn)(force=False, dry=False)
                    except TypeError:
                        r = getattr(mod, fn)()
                    for tr in (r.get("acted") or []):
                        tr["at"] = tstr
                        all_trades.append(tr)
        except Exception as e:
            all_trades.append({"err": str(e), "at": tstr})
            continue
        st2 = mod.load_state()
        prices = {}
        for c in list(st2["pos"]):
            q = quote_at(c, tstr)
            if q:
                prices[c] = q["price"]
        v = mod.equity(st2, prices)
        day = day_of(tstr)
        if not daily_eq or daily_eq[-1]["d"] != day:
            daily_eq.append({"d": day, "v": round(v, 2), "ts": tstr})
        else:
            daily_eq[-1].update({"v": round(v, 2), "ts": tstr})
    return {"profile": tag, "daily": daily_eq, "trades": all_trades,
            "final": daily_eq[-1]["v"] if daily_eq else 0}


def stats(daily, init):
    if not daily:
        return {}
    vs = [d["v"] for d in daily if d.get("v")]
    peak = vs[0]; mdd = 0
    for v in vs:
        peak = max(peak, v)
        mdd = max(mdd, (peak - v) / peak * 100)
    ret = (vs[-1] / init - 1) * 100
    return {"ret": round(ret, 2), "mdd": round(mdd, 2), "final": round(vs[-1], 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profiles", nargs="*", default=[])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--module", default="botx")
    ap.add_argument("--every", type=int, default=1, help="每 N 根 5 分钟跑一次")
    a = ap.parse_args()

    global _M
    import botx
    _M = botx.metrics

    os.makedirs(OUT, exist_ok=True)
    ticks = TS[::max(1, a.every)]
    print("ticks", len(ticks), ticks[0], "->", ticks[-1])

    profs = a.profiles
    if a.all:
        profs = [f[:-5] for f in os.listdir(os.path.join(SIM, "profiles"))
                 if f.endswith(".json") and ".bak" not in f
                 and json.load(open(os.path.join(SIM, "profiles", f))).get("algo") != "bench_eq"]


    summary = {}
    if a.module in ("bot", "bot_aggr"):
        print("=== ", a.module)
        r = run_mod(a.module, a.module)
        init = float(r.get("final") or 50000)
        try:
            init = float(json.load(open(os.path.join(
                SIM, "bot-config.json" if a.module == "bot" else "aggr-config.json"))).get("init") or 50000)
        except Exception:
            pass
        s2 = stats(r["daily"], init)
        s2["trades"] = len([t for t in r["trades"] if t.get("side")])
        r["stats"] = s2
        json.dump(r, open(os.path.join(OUT, a.module + ".json"), "w"),
                  ensure_ascii=False, indent=1)
        print("   ", s2)
        return

    for pr in profs:
        print("=== ", pr)
        r = run_botx(pr, ticks)
        init = 50000.0
        try:
            init = float(json.load(open(os.path.join(SIM, "profiles", pr + ".json")))["init"])
        except Exception:
            pass
        s = stats(r["daily"], init)
        s["trades"] = len([t for t in r["trades"] if t.get("side")])
        r["stats"] = s
        json.dump(r, open(os.path.join(OUT, pr + ".json"), "w"), ensure_ascii=False, indent=1)
        summary[pr] = s
        print("   ", s)

    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"),
              ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
