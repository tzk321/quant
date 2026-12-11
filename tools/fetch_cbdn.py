#!/usr/bin/env python3
"""BRIEF41 阶段1 · 抓「董事会提议向下修正转股价格」公告（cninfo 全文检索）。

只抓元数据，不下 PDF。限速 0.6s/请求，失败重试 3 次。
输出：data/cbdn/events.jsonl（每行一条公告）
      data/cbdn/skipped.json（被过滤掉的标题样本，便于人工核对）
"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path
from qvcore.paths import DATA

OUT = DATA / "cbdn"
URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
KEY = "董事会提议向下修正"
SE = "2018-01-01~2026-12-09"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


def post(page, size=30):
    data = urllib.parse.urlencode({
        "pageNum": page, "pageSize": size, "column": "szse", "tabName": "fulltext",
        "searchkey": KEY, "seDate": SE, "sortName": "", "sortType": "",
        "isHLtitle": "true",
    }).encode()
    req = urllib.request.Request(URL, data=data, headers={
        "User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded",
        "Referer": "https://www.cninfo.com.cn/new/fulltextSearch",
    })
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except Exception as e:
            print("retry", page, i, e, flush=True)
            time.sleep(1.5)
    return {}


def plain(title):
    return title.replace("<em>", "").replace("</em>", "")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, page, total = [], 1, None
    while True:
        j = post(page)
        anns = j.get("announcements") or []
        if total is None:
            total = j.get("totalRecordNum")
            print("total", total, flush=True)
        if not anns:
            break
        for a in anns:
            rows.append({
                "sec_code": a.get("secCode"),
                "sec_name": a.get("secName"),
                "title": plain(a.get("announcementTitle") or ""),
                "ts": a.get("announcementTime"),
                "ann_id": a.get("announcementId"),
                "adjunct": a.get("adjunctUrl"),
                "adjunct_size": a.get("adjunctSize"),
                "org_id": a.get("orgId"),
            })
        print(f"page {page} +{len(anns)} total {len(rows)}/{total}", flush=True)
        if total and len(rows) >= total:
            break
        page += 1
        time.sleep(0.6)
    # 只留真正的「提议」公告：标题含提议 + 向下修正，排除「不向下修正」「取消」
    keep, drop = [], []
    for r in rows:
        t = r["title"]
        if "提议" in t and "向下修正" in t and "不向下修正" not in t and "取消" not in t:
            keep.append(r)
        else:
            drop.append(t)
    # 同债同日去重
    seen, uniq = set(), []
    for r in keep:
        k = (r["sec_code"], str(r["ts"])[:10])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    uniq.sort(key=lambda x: (x["ts"] or 0))
    with open(OUT / "events.jsonl", "w") as f:
        for r in uniq:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(OUT / "skipped.json", "w") as f:
        json.dump({"n_rows": len(rows), "n_drop": len(drop), "sample": drop[:40]},
                  f, ensure_ascii=False, indent=1)
    print(f"DONE rows={len(rows)} keep={len(keep)} uniq={len(uniq)} drop={len(drop)}")
    if uniq:
        print("first", uniq[0]["sec_code"], uniq[0]["title"][:40], uniq[0]["ts"])
        print("last ", uniq[-1]["sec_code"], uniq[-1]["title"][:40], uniq[-1]["ts"])


if __name__ == "__main__":
    main()
