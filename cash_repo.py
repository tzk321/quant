#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BRIEF34/35 + BRIEF47 落地 · 空仓资金逆回购出单。

只出单，不下单（券商没有接口）。纸上账户不自动计息，以本文件输出为准。

v2（2026-12-10）新增：
- 多账户：size（10 万）和 combo（60 万）各出一张单
- **实际计息天数**：GC001 名义 1 天，但节假日前下单，占款到下一个交易日才回款，
  实际计息 = 到下一交易日的自然日数。季末/长假前这一项能把收益拉高好几倍。
- 给 afford 标注：今天是不是季末/长假前，值不值得做

已知局限：没有完整交易日历。节假日靠「csv 里已有日期 + 硬编码已知假期」推，
遇到临时休市（台风、调休）自己核一下，别盲信。
"""
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from qvcore.paths import DATA, PAPER, SIM

GC = DATA / "repo/gc001.csv"
OUT = PAPER / "repo-today.json"


# 已知的额外休市（csv 里没有未来交易日，只能硬编码）。
# 只填「确定会发生」的：元旦。春节/国庆前等明年日历出来再补。
HOLIDAY_EXTRA = {
    date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3),
}

ACCOUNTS = [
    # (标签, state 文件名, 现金 key)
    ("size", "x-size-state.json"),
    ("combo", "x-combo-state.json"),
]


def floor1000(x):
    return int(x // 1000 * 1000)


def load_gc():
    """返回 [(date, rate)]，按日期升序"""
    if not GC.exists():
        return []
    rows = []
    for line in GC.read_text(encoding="utf-8-sig").strip().splitlines()[1:]:
        p = line.split(",")
        if len(p) < 2:
            continue
        try:
            rows.append((date.fromisoformat(p[0].strip()), float(p[1])))
        except Exception:
            continue
    rows.sort()
    return rows


def is_trading_day(d, known):
    if d.weekday() >= 5:
        return False
    if d in HOLIDAY_EXTRA:
        return False
    return True


def next_trading_day(today, known):
    """优先用 csv 里已有的未来日期；没有就按星期 + 硬编码假期推"""
    for d, _ in known:
        if d > today:
            return d
    d = today + timedelta(days=1)
    for _ in range(20):
        if is_trading_day(d, known):
            return d
        d += timedelta(days=1)
    return today + timedelta(days=1)


def settle_days(today, known):
    """今天做 1 天期，实际占款多少自然日"""
    return (next_trading_day(today, known) - today).days


def last_trading_day_of_month(d, known):
    """d 所在月的最后一个交易日（已知的 + 星期/假期推算）"""
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    x = nxt - timedelta(days=1)
    for _ in range(15):
        if is_trading_day(x, known):
            return x
        x -= timedelta(days=1)
    return None


def tag_day(today, known, days):
    tags = []
    if days >= 4:
        tags.append("长假前（跨 %d 天）" % days)
    elif days == 3:
        tags.append("周五/节前（跨 3 天）")
    ltm = last_trading_day_of_month(today, known)
    if ltm == today:
        if today.month in (3, 6, 9, 12):
            tags.append("季末最后交易日")
        else:
            tags.append("月末最后交易日")
    return tags


def read_state(fn):
    try:
        return json.loads((SIM / fn).read_text(encoding="utf-8"))
    except Exception:
        return {}


def account_order(label, fn, today, known, rate):
    st = read_state(fn)
    cash = float(st.get("cash") or 0.0)
    pos = st.get("pos") or {}
    if label == "size":
        try:
            picks = json.loads(PAPER / "picks-size.json".read_text(encoding="utf-8"))
        except Exception:
            picks = {}
        w = float(picks.get("w", st.get("w", 0.0)))
    else:
        # combo 两腿都是股票/现金混合，直接按现金出单（不再看 w）
        w = None
    amount = max(0, floor1000(cash - 1000)) if (w is None or w < 0.999) else 0
    days = settle_days(today, known)
    tags = tag_day(today, known, days)
    eff = None
    est = None
    if rate is not None and days:
        # 逆回购按「实际占款天数」计息：rate% 是年化，1 天期跨 N 天就按 N 天算
        eff = rate / 100 * days / 365 * 100  # 占款期内的收益率（%）
        # 折成年化，方便跟别的比
        est = rate * days / 1.0  # 名义年化被乘了天数，这里只做提示
    return {
        "account": label,
        "cash": round(cash, 2),
        "w": w,
        "amount": amount,
        "settle_days": days,
        "rate_pct": rate,
        "yield_on_hold_pct": round(eff, 4) if eff is not None else None,
        "yield_yuan": round(amount * (eff or 0) / 100, 2) if eff else None,
        "tags": tags,
    }


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="cash_repo")
    ap.add_argument("--date", default=None, help="按哪一天出单 YYYY-MM-DD，默认今天")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    known = load_gc()
    today = date.fromisoformat(a.date) if a.date else date.today()
    rate = None
    stale = None
    if known:
        last_d, last_r = known[-1]
        rate = last_r
        if last_d < today:
            stale = "最新利率是 %s 的（今天可能还没出），按 %.3f%% 参考" % (last_d.isoformat(), last_r)

    orders = [account_order(lbl, fn, today, known, rate) for lbl, fn in ACCOUNTS]
    days = settle_days(today, known)
    tags = tag_day(today, known, days)

    out = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "date": today.isoformat(),
        "weekday": "一二三四五六日"[today.weekday()],
        "next_trading_day": next_trading_day(today, known).isoformat(),
        "settle_days": days,
        "tags": tags,
        "last_gc001": rate,
        "stale": stale,
        "code": "204001",
        "name": "GC001（沪市 1 天期）",
        "orders": orders,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print("== 逆回购出单 %s（周%s）" % (today.isoformat(), out["weekday"]))
    print("   下一交易日 %s，今天做 1 天期实际占款 %d 天" % (out["next_trading_day"], days))
    if tags:
        print("   ★ " + " · ".join(tags))
    if stale:
        print("   " + stale)
    for o in orders:
        if o["amount"] <= 0:
            print("   [%s] 现金 %s，不出单" % (o["account"].upper(), f'{o["cash"]:,.0f}'))
            continue
        line = "   [%s] 做 %s 元，占款 %d 天" % (o["account"].upper(), f'{o["amount"]:,}', o["settle_days"])
        if o["yield_yuan"] is not None:
            line += " → %.2f 元（%.4f%%）" % (o["yield_yuan"], o["yield_on_hold_pct"])
        print(line)
    return out


if __name__ == "__main__":
    main()
