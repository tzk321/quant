"""虚拟盘：信号出单 + 5 万本金账本。

- signal(): 与回测同一个 run()，不改口径。
- update(): 每天按同一份信号记账，落 ledger.csv。
口径：建仓/换仓用执行日收盘价，等权，允许小数份额；w=0 全现金。
"""
import json
from pathlib import Path

import pandas as pd

from qvstrategies.factor import FIN, load_pool, run

PAPER = Path.home() / "quant" / "paper"
ACC = PAPER / "account.json"
LEDG = PAPER / "ledger.csv"
INIT_CASH = 50000.0


# ---------------- 信号 ----------------

def name_map():
    files = sorted(FIN.glob("*.csv.gz"))
    if not files:
        return {}
    df = pd.read_csv(files[-1], usecols=lambda c: c in ("SECURITY_CODE", "SECURITY_NAME_ABBR"))
    df = df.dropna(subset=["SECURITY_CODE"])
    df["code"] = df["SECURITY_CODE"].astype(str).str.zfill(6)
    return dict(zip(df["code"], df["SECURITY_NAME_ABBR"].astype(str)))


def signal(arm="size", risk="trend", holdings=50, asof=None):
    asof = pd.Timestamp(asof).normalize() if asof else pd.Timestamp.today().normalize()
    summary, trades, nav = run(arm=arm, holdings=holdings, start="2020-12-01",
                               end=str(asof.date()), cost=True, risk=risk, include_last=True)
    if trades is None or len(trades) == 0:
        raise SystemExit("没有可用调仓期")
    last = trades.iloc[-1]
    codes = [c for c in str(last["codes"]).split(",") if c]
    names = name_map()
    w = float(last["w"])
    cal = nav.index
    me = pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last()
    nxt_me = [pd.Timestamp(x) for x in me.values if pd.Timestamp(x) > asof]
    return {
        "asof": str(asof.date()),
        "signal_date": str(last["signal_date"]),
        "buy_date": str(last["buy_date"]),
        "sell_date": str(last["sell_date"]),
        "w": w,
        "holdings": len(codes),
        "weight_each": round(w / len(codes), 5) if codes else 0.0,
        "next_rebalance": str(nxt_me[0].date()) if nxt_me else None,
        "picks": [{"code": c, "name": names.get(c, "")} for c in codes],
        "note": "w=0 表示空仓" if w == 0 else "",
    }


# ---------------- 账本 ----------------

def _load_acc():
    if ACC.exists():
        return json.loads(ACC.read_text())
    return {"cash": INIT_CASH, "shares": {}, "inception": None,
            "last_date": None, "signal_date": None, "w": 1.0, "nav_base": None}


def _closes(pool, date):
    out = {}
    for c, df in pool.items():
        d = df[df["date"] <= date]
        if len(d):
            out[c] = float(d["close"].iloc[-1])
    return out


def _total(acc, px):
    mv = sum(sh * px.get(c, 0.0) for c, sh in acc["shares"].items())
    return acc["cash"] + mv, mv


def update(asof=None, arm="size", risk="trend", holdings=50, force_rebuild=False):
    asof = pd.Timestamp(asof).normalize() if asof else pd.Timestamp.today().normalize()
    sig = signal(arm=arm, risk=risk, holdings=holdings, asof=asof)
    pool = load_pool()
    px = _closes(pool, asof)
    acc = _load_acc()
    if acc["inception"] is None:
        acc["inception"] = str(asof.date())

    new_signal = sig["signal_date"]
    rebuild = force_rebuild or (new_signal != acc["signal_date"]) or (not acc["shares"] and sig["w"] > 0)

    total_before, _ = _total(acc, px)
    if rebuild:
        acc["cash"] = total_before
        acc["shares"] = {}
        w = float(sig["w"])
        if w > 0 and sig["picks"]:
            each = acc["cash"] * w / len(sig["picks"])
            for p in sig["picks"]:
                c = p["code"]
                price = px.get(c)
                if price and price > 0:
                    acc["shares"][c] = each / price
            spent = sum(sh * px[c] for c, sh in acc["shares"].items())
            acc["cash"] -= spent
        acc["signal_date"] = new_signal
        acc["w"] = w

    total, mv = _total(acc, px)
    if acc["nav_base"] is None:
        acc["nav_base"] = total if total > 0 else INIT_CASH
    acc["last_date"] = str(asof.date())
    nav = total / acc["nav_base"]

    LEDG.parent.mkdir(parents=True, exist_ok=True)
    row = {"date": str(asof.date()), "cash": round(acc["cash"], 2),
           "market_value": round(mv, 2), "total": round(total, 2),
           "nav": round(nav, 6), "w": acc["w"],
           "positions": len(acc["shares"]), "signal_date": acc["signal_date"],
           "rebuilt": int(rebuild)}
    if LEDG.exists():
        df = pd.read_csv(LEDG)
        df = df[df["date"].astype(str) != row["date"]]
        df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    else:
        df = pd.DataFrame([row])
    df.to_csv(LEDG, index=False)
    ACC.write_text(json.dumps(acc, ensure_ascii=False, indent=1))
    return {"date": row["date"], "total": row["total"], "nav": row["nav"],
            "pnl": round(row["total"] - INIT_CASH, 2), "w": row["w"],
            "positions": row["positions"], "signal_date": row["signal_date"],
            "inception": acc["inception"], "rebuilt": bool(rebuild)}


def status():
    acc = _load_acc()
    if not ACC.exists():
        return {"exists": False, "init_cash": INIT_CASH}
    rows = pd.read_csv(LEDG) if LEDG.exists() else pd.DataFrame()
    return {"exists": True, "cash": acc["cash"], "positions": len(acc["shares"]),
            "inception": acc["inception"], "last_date": acc["last_date"],
            "nav": float(rows["nav"].iloc[-1]) if len(rows) else None,
            "total": float(rows["total"].iloc[-1]) if len(rows) else None,
            "days": len(rows)}
