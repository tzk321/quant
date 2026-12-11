#!/usr/bin/env python3
"""v2：2024-2026 转债首日行情。东财优先，退市/失败走新浪。"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import json, time, urllib.parse, urllib.request
from pathlib import Path
from qvcore.paths import DATA

CB = DATA / "cb"
OUT = DATA / "cbipo"
OUT.mkdir(parents=True, exist_ok=True)


def _get(url, ref=""):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": ref or url})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read()


def em(secid):
    q = urllib.parse.urlencode({"secid": secid, "fields1": "f1", "fields2": "f51,f52,f53",
                                "klt": 101, "fqt": 0, "beg": 0, "end": 20500101})
    j = json.loads(_get("https://push2his.eastmoney.com/api/qt/stock/kline/get?" + q,
                        "https://quote.eastmoney.com/"))
    ks = ((j.get("data") or {}).get("klines") or [])
    if not ks:
        return None
    k = ks[0].split(",")
    return k[0], float(k[1]), float(k[2]), "eastmoney"


def sina(code, market):
    pre = "sh" if market == "CNSESH" else "sz"
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={pre}{code}&scale=240&ma=no&datalen=2000")
    j = json.loads(_get(url))
    if not j:
        return None
    r = j[0]
    return r["day"], float(r["open"]), float(r["close"]), "sina"


def main():
    rows = [json.loads(l) for l in open(CB / "list.jsonl")]
    sel = [r for r in rows if (r.get("PUBLIC_START_DATE") or "")[:4] in ("2024", "2025", "2026")]
    ok = 0
    with open(OUT / "ipo.jsonl", "w", encoding="utf-8") as f:
        for i, r in enumerate(sel):
            code, mk = r["SECURITY_CODE"], r.get("TRADE_MARKET")
            secid = ("1." if mk == "CNSESH" else "0.") + code
            rec = dict(r)
            got = None
            try:
                got = em(secid)
            except Exception:
                got = None
            if got is None:
                try:
                    got = sina(code, mk)
                except Exception as e:
                    print("sina fail", code, e, flush=True)
            if got:
                rec["FIRST_TRADE_DATE"], rec["FIRST_OPEN"], rec["FIRST_CLOSE"], rec["SRC"] = got
                ok += 1
            else:
                rec["FIRST_TRADE_DATE"] = rec["FIRST_OPEN"] = rec["FIRST_CLOSE"] = None
                rec["SRC"] = None
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"{i+1}/{len(sel)} {code} {rec['SECURITY_NAME_ABBR']} {rec['SRC']}", flush=True)
            time.sleep(0.12)
    print("DONE ok", ok, "/", len(sel))


if __name__ == "__main__":
    main()
