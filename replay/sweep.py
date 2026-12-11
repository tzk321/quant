#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 29 条策略全部在上个月（2026-11）跑一遍成绩。
净值型（runs/*/nav.csv 日频）→ 直接切 11 月区间；
tick 型（replay/out/*.json）→ 用 5 分钟重放结果。
输出 sweep/all.json
"""
import csv
import glob
import json
import os
import re
from qvcore.paths import ROOT

BASE = os.path.dirname(os.path.abspath(__file__))
QV = str(ROOT)
OUT = os.path.join(BASE, "out")
DST = os.path.join(BASE, "sweep")
M0, M1 = "2026-11-01", "2026-12-01"


def load_runs():
    """同名策略取最新一次 run；只保留 2020-12 起的长序列（短窗口调试 run 丢掉）。"""
    best = {}
    for d in sorted(glob.glob(os.path.join(QV, "runs", "*/"))):
        sj = os.path.join(d, "summary.json")
        nv = os.path.join(d, "nav.csv")
        if not (os.path.exists(sj) and os.path.exists(nv)):
            continue
        try:
            s = json.load(open(sj, encoding="utf-8"))
        except Exception:
            continue
        name = s.get("strategy") or os.path.basename(d.rstrip("/"))
        if not s.get("strat"):
            continue
        cur = best.get(name)
        if cur is None or os.path.getmtime(nv) > cur[0]:
            best[name] = (os.path.getmtime(nv), nv, s)
    return {k: (v[1], v[2]) for k, v in best.items()}


def window(nv):
    """从 nav.csv 里切 11 月；返回 (ret%, mdd%, 起值, 终值, 天数)"""
    rows = []
    with open(nv, newline="", encoding="utf-8") as f:
        rd = csv.reader(f)
        header = next(rd, None)
        for r in rd:
            if not r or len(r) < 2:
                continue
            d = str(r[0])[:10]
            try:
                v = float(r[1])
            except Exception:
                continue
            rows.append((d, v))
    seg = [x for x in rows if M0 <= x[0] < M1]
    if len(seg) < 2:
        return None
    vs = [v for _, v in seg]
    peak, mdd = vs[0], 0.0
    for v in vs:
        peak = max(peak, v)
        if peak:
            mdd = max(mdd, (peak - v) / peak * 100)
    return {"ret": round((vs[-1] / vs[0] - 1) * 100, 2),
            "mdd": round(mdd, 2),
            "n": len(seg),
            "a": round(vs[0], 4), "b": round(vs[-1], 4)}


def main():
    os.makedirs(DST, exist_ok=True)
    runs = load_runs()
    out = {}
    for name, (nv, s) in runs.items():
        w = window(nv)
        if not w:
            continue
        out[name] = dict(w, kind="backtest",
                         verdict="alive" if "唯一过门槛" in name else "")

    # tick 型重放
    for f in sorted(glob.glob(os.path.join(OUT, "*.json"))):
        b = os.path.basename(f)[:-5]
        if b == "summary":
            continue
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        st = d.get("stats") or {}
        out[b] = {"ret": st.get("ret"), "mdd": st.get("mdd"),
                  "n": len(d.get("daily") or []), "trades": st.get("trades"),
                  "kind": "replay5m", "verdict": ""}

    rows = [dict(name=k, **v) for k, v in out.items()]
    rows.sort(key=lambda r: -(r.get("ret") if r.get("ret") is not None else -999))
    json.dump(rows, open(os.path.join(DST, "all.json"), "w"), ensure_ascii=False, indent=1)
    print("策略数", len(rows))
    for r in rows[:6]:
        print("  %-40s %+7.2f%%  mdd %5.2f%%  %s" %
              (r["name"][:40], r["ret"] or 0, r["mdd"] or 0, r["kind"]))
    print("  ...")
    for r in rows[-4:]:
        print("  %-40s %+7.2f%%  mdd %5.2f%%  %s" %
              (r["name"][:40], r["ret"] or 0, r["mdd"] or 0, r["kind"]))


if __name__ == "__main__":
    main()
