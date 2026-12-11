#!/usr/bin/env python3
"""抓东财分红明细（2019 起），算股息率用。"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import json
import time
import urllib.parse
import urllib.request
from qvcore.paths import DATA

OUT = DATA / "div/div.jsonl"
URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
KEEP = ("SECURITY_CODE", "SECURITY_NAME_ABBR", "PRETAX_BONUS_RMB",
        "EX_DIVIDEND_DATE", "REPORT_DATE", "ASSIGN_PROGRESS")
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"}


def get(params):
    q = urllib.parse.urlencode(params, safe="()'=")
    req = urllib.request.Request(URL + "?" + q, headers=UA)
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode())
        except Exception:
            time.sleep(1.5)
    return None


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = 0
    if OUT.exists():
        done = sum(1 for _ in open(OUT))
    flt = "(EX_DIVIDEND_DATE>='2019-01-01')"
    page = done // 500 + 1
    if done and done % 500:
        page -= 1
    with open(OUT, "a", encoding="utf-8") as f:
        while True:
            d = get({"reportName": "RPT_SHAREBONUS_DET", "columns": "ALL",
                     "pageSize": 500, "pageNumber": page, "filter": flt})
            if not d or not d.get("result") or not d["result"].get("data"):
                print("stop page", page, d and d.get("message"))
                break
            rows = d["result"]["data"]
            for r in rows:
                f.write(json.dumps({k: r.get(k) for k in KEEP}, ensure_ascii=False) + "\n")
            f.flush()
            print(f"page {page} {len(rows)}")
            if page >= d["result"]["pages"]:
                break
            page += 1
            time.sleep(0.3)
    print("done", sum(1 for _ in open(OUT)))


if __name__ == "__main__":
    main()
