#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qvlive.ipo · 打新出单（BRIEF46 第一级：只做沪深，北交不做）

输出某一天可申购的新股 + 每只「我的额度 / 期望中签 / 期望收益」。不下单。

口径（BRIEF46 写死）：
- 沪市额度 = 沪市值 / 1万 × 1000 股；深市 = 深市值 / 1万 × 1000 股
- 申购股数 = min(板块额度, 申购上限)，向下取整到申购单位（沪主板 1000，科创/深/创 500）
- **沪深是市值申购，不冻结资金，中签才缴款** —— 所以「缴款」只算中签后的最大金额
- 中签率/首日涨幅：新股 T+1 才公布，申购日只能估。同板块近 90 天中位，样本 <3 就放宽到 365 天
- 市值用当前 combo 持仓近似（真实是 T-2 前 20 交易日日均，偏差极小）
"""
import argparse
import json
import statistics
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from qvcore.paths import DATA, SIM, PAPER

IPO_JSONL = DATA / "ipo/ipo.jsonl"
COMBO_STATE = SIM / "x-combo-state.json"
OUT = PAPER / "ipo-today.json"

API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
COLS = ["SECURITY_CODE", "SECURITY_NAME_ABBR", "APPLY_CODE", "APPLY_DATE", "LISTING_DATE",
        "MARKET_TYPE_NEW", "ISSUE_PRICE", "ONLINE_APPLY_UPPER", "ONLINE_ISSUE_LWR",
        "OPEN_PRICE", "CLOSE_PRICE"]
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/xg/xg/"}

SH_BOARDS = ("上交所其他", "科创板")
SZ_BOARDS = ("深交所其他", "创业板注册制")
SKIP_BOARDS = ("北交所",)


def num(x):
    try:
        return float(x)
    except Exception:
        return None


def fetch_window(start, end, retries=3):
    flt = "(APPLY_DATE>='%s')(APPLY_DATE<='%s')" % (start, end)
    url = "%s?reportName=RPTA_APP_IPOAPPLY&columns=%s&pageSize=500&pageNumber=1&sortColumns=APPLY_DATE&sortTypes=-1&filter=%s" % (
        API, ",".join(COLS), urllib.parse.quote(flt, safe="()'"))
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=15) as r:
                j = json.loads(r.read())
            return ((j.get("result") or {}).get("data")) or []
        except Exception as e:
            last = e
    raise RuntimeError("fetch failed: %r" % (last,))


def load_local():
    if not IPO_JSONL.exists():
        return []
    return [json.loads(l) for l in open(IPO_JSONL, encoding="utf-8")]


def board_stats(rows, asof):
    """按板块算中签率 / 首日涨幅中位。先 90 天，样本 <3 放宽到 365 天。"""
    def collect(days):
        lo = (asof - timedelta(days=days)).isoformat()
        acc = defaultdict(lambda: {"lwr": [], "ret": []})
        for r in rows:
            d = (r.get("APPLY_DATE") or "")[:10]
            if not d or d < lo or d > asof.isoformat():
                continue
            b = r.get("MARKET_TYPE_NEW")
            lwr = num(r.get("ONLINE_ISSUE_LWR"))
            op, cl, price = num(r.get("OPEN_PRICE")), num(r.get("CLOSE_PRICE")), num(r.get("ISSUE_PRICE"))
            if lwr and lwr > 0:
                acc[b]["lwr"].append(lwr)
            if None not in (op, cl, price) and price > 0:
                acc[b]["ret"].append((op + cl) / 2 / price - 1)
        return acc

    s90, s365 = collect(90), collect(365)
    out = {}
    for b in set(s90) | set(s365):
        a, c = s90.get(b, {"lwr": [], "ret": []}), s365.get(b, {"lwr": [], "ret": []})
        use_fallback = len(a["ret"]) < 3 or len(a["lwr"]) < 3
        use = c if use_fallback else a
        out[b] = {
            "lwr_med": statistics.median(use["lwr"]) if use["lwr"] else None,
            "ret_med": statistics.median(use["ret"]) if use["ret"] else None,
            "n_lwr": len(use["lwr"]), "n_ret": len(use["ret"]),
            "window": 365 if use_fallback else 90,
        }
    return out


def market_value():
    try:
        d = json.loads(COMBO_STATE.read_text(encoding="utf-8"))
    except Exception:
        return 0.0, 0.0
    sh = sz = 0.0
    for c, h in (d.get("pos") or {}).items():
        mv = float(h.get("sh") or 0) * float(h.get("cost") or 0)
        if c[0] in "69":
            sh += mv
        else:
            sz += mv
    return sh, sz


def quota_for(board, sh_mv, sz_mv):
    if board in SH_BOARDS:
        return int(sh_mv / 10000 * 1000)
    if board in SZ_BOARDS:
        return int(sz_mv / 10000 * 1000)
    return 0


def unit_of(board):
    return 1000 if board == "上交所其他" else 500


def build(target=None, refresh=True):
    today = date.today()
    target = target or today
    rows = load_local()

    if refresh:
        try:
            fresh = fetch_window((today - timedelta(days=365)).isoformat(),
                                 (today + timedelta(days=30)).isoformat())
            idx = {(r.get("SECURITY_CODE"), (r.get("APPLY_DATE") or "")[:10]): r for r in rows}
            for r in fresh:
                idx[(r.get("SECURITY_CODE"), (r.get("APPLY_DATE") or "")[:10])] = r
            rows = list(idx.values())
            IPO_JSONL.parent.mkdir(parents=True, exist_ok=True)
            with open(IPO_JSONL, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        except Exception as e:
            print("[warn] 刷新失败，用本地：%r" % (e,))

    stats = board_stats(rows, today)
    sh_mv, sz_mv = market_value()

    picks = []
    for r in rows:
        if (r.get("APPLY_DATE") or "")[:10] != target.isoformat():
            continue
        board = r.get("MARKET_TYPE_NEW")
        base = {"code": r.get("SECURITY_CODE"), "name": r.get("SECURITY_NAME_ABBR"),
                "board": board, "apply_code": r.get("APPLY_CODE")}
        if board in SKIP_BOARDS:
            base["skip"] = "北交所不做（BRIEF46）"
            picks.append(base)
            continue
        price = num(r.get("ISSUE_PRICE"))
        cap = num(r.get("ONLINE_APPLY_UPPER")) or 0
        q = quota_for(board, sh_mv, sz_mv)
        lot = unit_of(board)
        shares = min(q, cap) if cap > 0 else q
        shares = int(shares // lot * lot)
        st = stats.get(board) or {}
        lwr, ret = st.get("lwr_med"), st.get("ret_med")
        item = dict(base)
        item.update({
            "price": price, "cap": cap, "my_quota": q, "shares": shares,
            "pay_if_all_hit": round(shares * price, 2) if price else None,
            "lwr_est_pct": round(lwr, 5) if lwr else None,   # 东财这个字段本身就是百分数（0.027 = 0.027%）
            "ret_est_pct": round(ret * 100, 1) if ret is not None else None,
            "est_src": "近 %d 天同板块中位 n=%d/%d" % (st.get("window", 0), st.get("n_lwr", 0), st.get("n_ret", 0)),
        })
        if lwr and ret is not None and price:
            exp_sh = shares * lwr / 100.0
            item["exp_shares"] = round(exp_sh, 4)
            item["exp_pnl"] = round(exp_sh * price * ret, 2)
        picks.append(item)

    picks.sort(key=lambda x: -(x.get("exp_pnl") or 0))
    exp = sum(x.get("exp_pnl") or 0 for x in picks if "skip" not in x)

    return {"asof": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "target": target.isoformat(),
            "sh_mv": round(sh_mv), "sz_mv": round(sz_mv),
            "n": len([x for x in picks if "skip" not in x]),
            "exp_pnl_total": round(exp, 2), "picks": picks,
            "note": "沪深市值申购不冻结资金，中签才缴款；中签率/涨幅为同板块近期中位估计，不是承诺"}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="qv ipo")
    ap.add_argument("--date", default=None, help="申购日 YYYY-MM-DD，默认今天")
    ap.add_argument("--no-refresh", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    tgt = date.fromisoformat(a.date) if a.date else date.today()
    d = build(tgt, refresh=not a.no_refresh)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0

    print("== 打新清单 %s（生成 %s）" % (d["target"], d["asof"]))
    print("   市值：沪 %s / 深 %s" % (f'{d["sh_mv"]:,}', f'{d["sz_mv"]:,}'))
    if not d["picks"]:
        print("   今天没有可申购的新股。")
        return 0
    for p in d["picks"]:
        if p.get("skip"):
            print("   [跳过] %s %s — %s" % (p["code"], p["name"] or "", p["skip"]))
            continue
        name = (p["name"] or "").ljust(6)
        print("   %s %s %-8s 发行 %6s  我的额度 %5d 股" % (
            p["code"], name, p["board"], p["price"], p["shares"]))
        if p.get("exp_pnl") is not None:
            print("        中签率≈%.3f%%  期望 %.2f 股 / %.0f 元   全中才缴 %.0f 元" % (
                p["lwr_est_pct"], p["exp_shares"], p["exp_pnl"],
                p["pay_if_all_hit"] or 0))
            print("        （首日涨幅估 %+.0f%%，%s）" % (p["ret_est_pct"], p["est_src"]))
        else:
            print("        缺估计值：%s" % p["est_src"])
    print("   合计期望 %s 元/日" % f'{d["exp_pnl_total"]:,.0f}')
    print("   " + d["note"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
