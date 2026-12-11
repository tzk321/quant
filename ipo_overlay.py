#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BRIEF46 阶段1 · 打新叠加测算（60 万 combo 账户口径）

口径（写死，不查）：
- 沪市：每 1 万元日均市值 → 1000 股申购额度；深市：每 1 万元 → 1000 股（5000元→500股）
- 额度 = min(单只申购上限, 该市场额度)；市值申购不冻结资金，中签才缴款
- 北交所：全额缴款冻结，额度 = min(单只申购上限, 可用现金/发行价)，**同一天多只共享同一笔现金**
- 收益 = 期望中签股数 × (首日均价 − 发行价)，首日均价 = (open+close)/2，破发计入
- 期望中签股数 = 申购股数 × 中签率
"""
import json
from collections import defaultdict
from pathlib import Path

from qvcore.paths import DATA

SRC = DATA / "ipo/ipo.jsonl"
YEARS = ("2024", "2025", "2026")


def num(x):
    try:
        return float(x)
    except Exception:
        return None


def load():
    rows = [json.loads(l) for l in open(SRC, encoding="utf-8")]
    out = []
    for r in rows:
        if (r.get("APPLY_DATE") or "")[:4] not in YEARS:
            continue
        lwr = num(r.get("ONLINE_ISSUE_LWR"))
        price = num(r.get("ISSUE_PRICE"))
        op, cl = num(r.get("OPEN_PRICE")), num(r.get("CLOSE_PRICE"))
        if None in (lwr, price, op, cl) or price <= 0:
            continue
        out.append(dict(code=r["SECURITY_CODE"], mkt=r.get("MARKET_TYPE_NEW"),
                        date=(r.get("APPLY_DATE") or "")[:10],
                        yr=(r.get("APPLY_DATE") or "")[:4], lwr=lwr, price=price,
                        op=op, cl=cl, cap=num(r.get("ONLINE_APPLY_UPPER")) or 0.0))
    return out


def bj_by_day(rows, cash):
    """北交所：同一天共用现金，按单日期望收益/占用资金 从高到低贪心分配"""
    out = defaultdict(float)
    days = defaultdict(list)
    for r in rows:
        if r["mkt"] != "北交所":
            continue
        avg = (r["op"] + r["cl"]) / 2
        edge = avg / r["price"] - 1
        days[r["date"]].append((edge * r["lwr"] / 100, r))
    spent_days = 0
    for d, items in days.items():
        left = cash
        items.sort(key=lambda x: -x[0])
        for _, r in items:
            if left <= 0:
                break
            q = min(r["cap"], left / r["price"])
            q = int(q // 100 * 100)
            if q <= 0:
                continue
            left -= q * r["price"]
            avg = (r["op"] + r["cl"]) / 2
            out[r["yr"]] += q * r["lwr"] / 100 * (avg - r["price"])
        spent_days += 1
    return out, len(days), len(rows)


def run(sh_mv, sz_mv, cash, label, use_bj=True):
    rows = load()
    sh_q = int(sh_mv / 10000 * 1000)
    sz_q = int(sz_mv / 10000 * 1000)
    by = defaultdict(float)
    cnt = defaultdict(int)
    for r in rows:
        m = r["mkt"]
        if m == "北交所":
            continue
        if m in ("科创板", "上交所其他"):
            q = min(sh_q, r["cap"]) if r["cap"] > 0 else sh_q
        elif m in ("创业板注册制", "深交所其他"):
            q = min(sz_q, r["cap"]) if r["cap"] > 0 else sz_q
        else:
            q = 0
        if q <= 0:
            continue
        avg = (r["op"] + r["cl"]) / 2
        by[r["yr"]] += q * r["lwr"] / 100 * (avg - r["price"])
        cnt[r["yr"]] += 1
    bj = defaultdict(float)
    if use_bj:
        bj, nd, nb = bj_by_day(rows, cash)
    total = sum(by.values()) + sum(bj.values())
    print("== %s   沪市值 %.0f / 深市值 %.0f / 可用现金 %.0f" % (label, sh_mv, sz_mv, cash))
    print("   %-6s %-24s %-14s %s" % ("年", "沪深（市值额度）", "北交（现金冻结）", "合计"))
    for y in YEARS:
        print("   %-6s %16.0f 元  %16.0f 元  %10.0f" % (y, by[y], bj[y], by[y] + bj[y]))
    print("   三年合计 %.0f 元 → 占 60 万年化 %.2f%%" % (total, total / 3 / 600000 * 100))
    return total


if __name__ == "__main__":
    run(196389, 83509, 319849, "A 当前底仓+闲置现金全打")
    run(196389, 83509, 0, "A0 同 A 但现金不打北交")
    run(300000, 300000, 1000, "B 两腿满仓")
    run(600000, 0, 1000, "C 全沪市（对照：额度分布")
