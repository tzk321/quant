#!/usr/bin/env python3
"""影子账本：不管 w，按名单满仓 5 万，每天记一笔。

入场价 = 信号日次一交易日的开盘价；每日按最后收盘 mark。
"""
import json
import os
from pathlib import Path

import pandas as pd
from qvcore.paths import DATA, PAPER

DAILY = DATA / "all_daily_bs"
PICKS = PAPER / "picks-size.json"
OUT = PAPER / "shadow.csv"
INIT = 100000.0


def fname(code):
    ex = "sh" if code.startswith(("6", "9")) else "sz"
    return DAILY / f"{code}.{ex}.csv.gz"


def main():
    pk = json.loads(PICKS.read_text())
    codes = [p["code"] for p in pk["picks"]]
    sig = pd.Timestamp(pk["signal_date"])

    closes = {}
    opens = {}
    cal = set()
    for c in codes:
        f = fname(c)
        if not f.exists():
            continue
        df = pd.read_csv(f, usecols=["date", "open", "close"])
        df["date"] = pd.to_datetime(df["date"])
        df = df[df["date"] > sig].sort_values("date")
        if df.empty:
            continue
        entry = df.iloc[0]  # 信号日之后第一根 = 次一交易日
        opens[c] = float(entry["open"])
        closes[c] = dict(zip(df["date"], df["close"].astype(float)))
        cal.update(df["date"].tolist())

    if not opens:
        print("no data")
        return

    days = sorted(cal)
    rows = []
    for d in days:
        rs = [closes[c][d] / opens[c] - 1 for c in opens if d in closes[c] and opens[c] > 0]
        if not rs:
            continue
        ret = sum(rs) / len(rs)
        rows.append({"date": str(d.date()), "entry_date": "",
                     "n": len(rs), "ret": round(ret, 6), "equity": round(INIT * (1 + ret), 2)})

    # entry_date 统一
    ed = str(days[0].date())
    for r in rows:
        r["entry_date"] = ed

    df = pd.DataFrame(rows)
    df.to_csv(OUT, index=False)
    last = df.iloc[-1]
    print(json.dumps({"signal_date": pk["signal_date"], "entry": ed,
                      "days": len(df), "n": int(last["n"]),
                      "ret": last["ret"], "equity": last["equity"]},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
