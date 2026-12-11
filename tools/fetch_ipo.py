#!/usr/bin/env python3
"""抓新股申购数据（东财 RPTA_APP_IPOAPPLY）。"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import json
import time
import urllib.request
from qvcore.paths import DATA

OUT = DATA / "ipo"
OUT.mkdir(parents=True, exist_ok=True)
KEEP = ["SECURITY_CODE", "SECUCODE", "APPLY_CODE", "APPLY_DATE", "LISTING_DATE",
        "TRADE_MARKET", "MARKET_TYPE_NEW", "ISSUE_PRICE", "ONLINE_ISSUE_NUM",
        "ONLINE_APPLY_UPPER", "ONLINE_ISSUE_LWR", "TOP_APPLY_MARKETCAP",
        "OPEN_PRICE", "CLOSE_PRICE", "LD_CLOSE_CHANGE", "LD_OPEN_PREMIUM",
        "TOTAL_RAISE_FUNDS", "TURNOVERRATE"]


def fetch(page, ps=500):
    url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?"
           "reportName=RPTA_APP_IPOAPPLY&columns=" + ",".join(KEEP) +
           f"&pageSize={ps}&pageNumber={page}&sortColumns=APPLY_DATE&sortTypes=-1")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/xg/xg/"})
    for k in range(4):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except Exception as e:
            print("retry", page, k, e, flush=True)
            time.sleep(1.5)
    return {}


def main():
    allrows = []
    page = 1
    while True:
        j = fetch(page)
        res = j.get("result") or {}
        data = res.get("data") or []
        if not data:
            break
        allrows.extend(data)
        print(f"page {page} +{len(data)} total {len(allrows)}", flush=True)
        if page * 500 >= (res.get("pages") or 0) * 500:
            break
        if len(data) < 500:
            break
        page += 1
        time.sleep(0.3)
    fn = OUT / "ipo.jsonl"
    with fn.open("w", encoding="utf-8") as f:
        for r in allrows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("saved", len(allrows), fn)


if __name__ == "__main__":
    main()
