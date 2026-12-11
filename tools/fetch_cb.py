#!/usr/bin/env python3
"""抓可转债发行清单（东财 RPT_BOND_CB_LIST, columns=ALL）。"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import json, time, urllib.parse, urllib.request
from qvcore.paths import DATA

OUT = DATA / "cb"
OUT.mkdir(parents=True, exist_ok=True)
BASE = "https://datacenter-web.eastmoney.com/api/data/v1/get"


def get(params):
    q = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in params.items())
    req = urllib.request.Request(BASE + "?" + q, headers={
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://data.eastmoney.com/kzz/"})
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read())
        except Exception as e:
            print("retry", i, e, flush=True)
            time.sleep(1.5)
    return {}


def main():
    rows, page = [], 1
    while True:
        j = get({"reportName": "RPT_BOND_CB_LIST", "columns": "ALL",
                 "pageSize": 500, "pageNumber": page,
                 "sortColumns": "PUBLIC_START_DATE", "sortTypes": 1})
        res = j.get("result") or {}
        data = res.get("data") or []
        if not data:
            break
        rows.extend(data)
        print(f"page {page} +{len(data)} total {len(rows)}/{res.get('count')}", flush=True)
        if page >= (res.get("pages") or 0):
            break
        page += 1
        time.sleep(0.3)
    fn = OUT / "list.jsonl"
    with fn.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("saved", len(rows), fn)


if __name__ == "__main__":
    import urllib.parse
    main()
