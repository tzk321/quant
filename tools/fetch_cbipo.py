#!/usr/bin/env python3
"""抓 2024-2026 转债上市首日日线（东财 push2his kline），存 data/cbipo/ 与首日价格。"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import json, time, urllib.parse, urllib.request
from qvcore.paths import DATA

CB = DATA / "cb"
OUT = DATA / "cbipo"
OUT.mkdir(parents=True, exist_ok=True)


def fetch_kline(secid):
    q = urllib.parse.urlencode({
        "secid": secid, "fields1": "f1,f2,f3", "fields2": "f51,f52,f53,f54,f55,f56",
        "klt": 101, "fqt": 0, "beg": 0, "end": 20500101})
    url = "https://push2his.eastmoney.com/api/qt/stock/kline/get?" + q
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except Exception as e:
            print("retry", secid, i, e, flush=True)
            time.sleep(1.2)
    return {}


def main():
    rows = [json.loads(l) for l in open(CB / "list.jsonl")]
    sel = [r for r in rows if (r.get("PUBLIC_START_DATE") or "")[:4] in ("2024", "2025", "2026")]
    print("need", len(sel), flush=True)
    ok, bad = 0, []
    with open(OUT / "ipo.jsonl", "w", encoding="utf-8") as f:
        for i, r in enumerate(sel):
            code = r["SECURITY_CODE"]
            mk = "1" if r.get("TRADE_MARKET") == "CNSESH" else "0"
            j = fetch_kline(f"{mk}.{code}")
            ks = ((j.get("data") or {}).get("klines") or [])
            rec = dict(r)
            if ks:
                k0 = ks[0].split(",")
                rec["FIRST_TRADE_DATE"] = k0[0]
                rec["FIRST_OPEN"] = float(k0[1])
                rec["FIRST_CLOSE"] = float(k0[2])
                ok += 1
            else:
                rec["FIRST_TRADE_DATE"] = None
                rec["FIRST_OPEN"] = None
                rec["FIRST_CLOSE"] = None
                bad.append(code)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if (i + 1) % 20 == 0:
                print(f"{i+1}/{len(sel)}", flush=True)
            time.sleep(0.25)
    print("ok", ok, "bad", bad)


if __name__ == "__main__":
    main()
