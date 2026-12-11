#!/usr/bin/env python3
"""BRIEF40 · 组合 50/50 实盘化：出两腿下单清单 + 最小可执行资金（不调权重，不下单）。

两腿：
  A) size+trend：w ∈ {0,1}，腿内 50 只等权 → 目标 = 50% × w
  B) 红利低波：50 只等权，始终满仓 → 目标 = 50%
执行口径：月末最后交易日收盘出信号，下一交易日收盘价执行（与回测一致）。
A 股买入最小 100 股整数倍 —— 这条决定「这套东西最少要多少钱才能照做」。
"""
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from qvcore.core import BUY
from qvstrategies.factor import _panel, load_pool
from qvstrategies.factor import run as factor_run
from divlowvol import load_div

OUT = Path(__file__).resolve().parent / "paper" / "combo-plan.json"
BASE = 600000.0


def _names():
    from qvlive.paper import name_map
    try:
        return name_map()
    except Exception:
        return {}


def div_picks(asof=None, holdings=50, signal=None):
    asof = asof or datetime.now().strftime("%Y-%m-%d")
    pool = load_pool()
    div = load_div()
    start, end = pd.Timestamp("2020-12-01"), pd.Timestamp(asof)
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    T = len(cal)
    ret = np.full(AC.shape, np.nan, dtype=np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        ret[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1.0
    vol60 = pd.DataFrame(ret).rolling(60, min_periods=40).std().to_numpy() * np.sqrt(252)

    bycode = {}
    for c, g in div.groupby("code"):
        bycode[c] = (g["exdate"].values.astype("datetime64[D]"), g["dps"].values)

    def dps_ttm(code, asof_ts):
        v = bycode.get(code)
        if v is None:
            return 0.0
        exs, ds = v
        a = np.datetime64(pd.Timestamp(asof_ts).date(), "D")
        lo = a - np.timedelta64(365, "D")
        m = (exs <= a) & (exs > lo)
        return float(ds[m].sum())

    me = [pd.Timestamp(x) for x in
          pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values]
    # signal 给定时按那个交易日选股（月末走完的月）；exec 取它下一个交易日
    d = pd.Timestamp(signal) if signal else me[-1]
    S = int(cal.get_loc(d))
    b = min(S + 1, T - 1)
    ok = (np.isfinite(RAW[S]) & (ST[S] == 0) & (TS[S] == 1)
          & (RAW[S] >= 1.0) & (AGE[S] >= 250) & np.isfinite(vol60[S])
          & np.isfinite(OP[b]) & (OP[b] > 0))
    idx = np.flatnonzero(ok)
    px = RAW[S].astype(np.float64)   # 下单价必须用不复权真实价（AC 是后复权）
    dy = np.full(idx.size, np.nan)
    for j, ci in enumerate(idx):
        dps = dps_ttm(codes[ci], cal[S])
        if dps > 0 and px[ci] > 0:
            dy[j] = dps / px[ci]
    good = np.isfinite(dy)
    idx, dy = idx[good], dy[good]
    thr = np.quantile(dy, 0.70)
    sel = idx[dy >= thr]
    vv = vol60[S, sel]
    order = sel[np.argsort(vv, kind="stable")][:holdings]
    ent = OP[b, order].astype(np.float64)
    g2 = np.isfinite(ent) & (ent > 0)
    return {
        "signal_date": str(cal[S].date()),
        "exec_date": str(cal[b].date()),
        "codes": [codes[i] for i in order[g2]],
    }


def lots(amount, price):
    if price <= 0:
        return 0
    return int(amount // (price * 100)) * 100


def main(base=BASE, asof=None):
    asof = asof or datetime.now().strftime("%Y-%m-%d")
    names = _names()
    summary, trades, nav = factor_run(arm="size", risk="trend", holdings=50,
                                      start="2020-12-01", end=asof, cost=True,
                                      include_last=True)
    last = trades.iloc[-1]
    a_codes = [c for c in str(last["codes"]).split(",") if c]
    a_w = float(last["w"])
    a_exec = str(last["buy_date"])
    # 两腿必须同一期信号：div 也停在 size 腿那个月末（回测只认走完的月）
    b = div_picks(asof=asof, signal=str(last["signal_date"]))

    pool = load_pool()

    def px_of(code):
        df = pool.get(code)
        return float(df["close"].iloc[-1]) if df is not None else None

    price_date = str(max(df["date"].iloc[-1] for df in pool.values()).date())

    cash_floor = 1000.0
    a_share = 0.5 * a_w
    b_share = 0.5
    a_budget = (base - cash_floor) * a_share
    b_budget = (base - cash_floor) * b_share

    def targets_of(codes):
        """目标名册 + 现价（最末一根收盘）+ 一手（100 股）成本。"""
        rows = []
        for c in codes:
            p = px_of(c)
            if p is None or p <= 0:
                continue
            p = round(p, 2)
            rows.append({"code": c, "name": names.get(c, ""), "price": p,
                         "lot_cost": round(p * 100, 2)})
        return rows

    def plan_leg(targets, budget):
        """按预算下单：每股预算等权，整百股向下取整；买不起一手的进 skipped。"""
        rows, skipped, used = [], [], 0.0
        if not targets or budget <= 0:
            return rows, skipped, used
        per = budget / len(targets)
        for t in targets:
            sh = lots(per, t["price"])
            if sh <= 0:
                skipped.append(dict(t))
                continue
            amt = sh * t["price"]
            used += amt
            rows.append({**t, "shares": sh, "amount": round(amt, 2)})
        return rows, skipped, used

    a_t = targets_of(a_codes)          # w=0 时照样列出名册，方便 w 翻了直接照买
    b_t = targets_of(b["codes"])
    a_rows, a_skip, a_used = plan_leg(a_t, a_budget)
    b_rows, b_skip, b_used = plan_leg(b_t, b_budget)

    a_need = sum(t["lot_cost"] for t in a_t)
    b_need = sum(t["lot_cost"] for t in b_t)

    def base_for_mean_lot(need, share):
        """BRIEF40 口径：腿总金额够买下每只 100 股。"""
        return need / share + cash_floor if share > 0 else 0.0

    def base_for_all_lot(tg, share):
        """真正每只都买齐：等权 + 整百股 → 由腿里最贵那只决定，不是均值。"""
        if not tg or share <= 0:
            return 0.0
        return cash_floor + len(tg) * max(t["lot_cost"] for t in tg) / share

    min_cap = max(base_for_mean_lot(a_need, a_share), base_for_mean_lot(b_need, b_share))
    min_cap_full = max(base_for_all_lot(a_t, a_share), base_for_all_lot(b_t, b_share))
    min_cap_trend_on = max(base_for_mean_lot(a_need, 0.5), base_for_mean_lot(b_need, 0.5))
    min_cap_trend_on_full = max(base_for_all_lot(a_t, 0.5), base_for_all_lot(b_t, 0.5))

    def eval_at(base_):
        ar, _, au = plan_leg(a_t, (base_ - cash_floor) * a_share)
        br, _, bu = plan_leg(b_t, (base_ - cash_floor) * b_share)
        return {"base": round(base_, 0),
                "size_trend": {"n_bought": len(ar), "used": round(au, 2)},
                "div_lowvol": {"n_bought": len(br), "used": round(bu, 2)},
                "cash_left": round(base_ - au - bu, 2)}

    cash_left = base - a_used - b_used
    out = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "base": base,
        "price_date": price_date,
        "min_capital": round(min_cap, 0),
        "min_capital_note": ("BRIEF40 口径：腿总金额够每只买 100 股（均值够，不等於每只都买得到）；"
                             "当前 w_trend=0，size 腿是现金，只受红利腿约束"),
        "min_capital_full_lot": round(min_cap_full, 0),
        "min_capital_full_lot_note": "等权 + 整百股，每只都真的买得到 100 股要的本金（由腿里最贵那只决定）",
        "min_capital_trend_on": round(min_cap_trend_on, 0),
        "min_capital_trend_on_full_lot": round(min_cap_trend_on_full, 0),
        "feasible": base >= min_cap,
        "feasible_full_lot": base >= min_cap_full,
        "legs": {
            "size_trend": {
                "weight_pct": 50.0, "w_trend": a_w,
                "signal_date": str(last["signal_date"]), "exec_date": a_exec,
                "budget": round(a_budget, 2), "used": round(a_used, 2),
                "one_lot_yuan": round(a_need, 2),
                "max_lot_yuan": round(max((t["lot_cost"] for t in a_t), default=0.0), 2),
                "n_target": len(a_t), "n_bought": len(a_rows),
                "n_skipped": len(a_skip),
                "per_stock_budget": round(a_budget / len(a_t), 2) if a_t else 0.0,
                "targets": a_t, "orders": a_rows, "skipped": a_skip,
            },
            "div_lowvol": {
                "weight_pct": 50.0,
                "signal_date": b["signal_date"], "exec_date": b["exec_date"],
                "budget": round(b_budget, 2), "used": round(b_used, 2),
                "one_lot_yuan": round(b_need, 2),
                "max_lot_yuan": round(max((t["lot_cost"] for t in b_t), default=0.0), 2),
                "n_target": len(b_t), "n_bought": len(b_rows),
                "n_skipped": len(b_skip),
                "per_stock_budget": round(b_budget / len(b_t), 2) if b_t else 0.0,
                "targets": b_t, "orders": b_rows, "skipped": b_skip,
            },
        },
        "at_min_capital": eval_at(min_cap),
        "cash_left": round(cash_left, 2),
        "gc001_amount": max(0, int((cash_left - cash_floor) // 1000 * 1000)),
        "cash_split": {
            "w0_unallocated_half": round((base - cash_floor) * (0.5 - a_share), 2),
            "size_leg_idle": round(a_budget - a_used, 2),
            "div_leg_idle": round(b_budget - b_used, 2),
            "cash_floor": cash_floor,
        },
        "cost_est_buy": round((a_used + b_used) * BUY, 2),
        "repo_hint": (f"现金 {round(cash_left, 2)} 元，留 1000 后余 "
                      f"{max(0, int((cash_left - 1000) // 1000 * 1000))} 元可做 GC001"),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps({k: out[k] for k in
                      ("base", "min_capital", "min_capital_full_lot", "feasible",
                       "feasible_full_lot", "cash_left", "cost_est_buy")},
                     ensure_ascii=False, indent=1))
    for tag, leg in out["legs"].items():
        print(f"[{tag}] w={leg.get('w_trend', '-')} 目标{leg['n_target']}只 "
              f"买到{leg['n_bought']}只 budget={leg['budget']} used={leg['used']} "
              f"一手全买={leg['one_lot_yuan']} 一手最贵={leg['max_lot_yuan']}")
    print(f"[@{out['at_min_capital']['base']}] {out['at_min_capital']}")
    return out


if __name__ == "__main__":
    main()
