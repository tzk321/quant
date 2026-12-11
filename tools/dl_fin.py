#!/usr/bin/env python3
"""财务数据下载器 → $QV_DATA/fin/<报告期>.csv.gz

来源：东财 datacenter `RPT_LICO_FN_CPD`（业绩报表，按报告期快照，一次覆盖全市场）。
每个报告期一个文件，字段与仓库现有 fin/ 对齐：

  SECURITY_CODE SECURITY_NAME_ABBR REPORTDATE NOTICE_DATE QDATE BASIC_EPS BPS
  WEIGHTAVG_ROE PARENT_NETPROFIT TOTAL_OPERATE_INCOME XSMLL YSTZ SJLTZ ISNEW

用法：
  python tools/dl_fin.py                          # 2019-03-31 ~ 今天所在季度
  python tools/dl_fin.py --start 2019-03-31 --end 2026-09-30
  python tools/dl_fin.py --force                  # 已存在的报告期也重下

PIT 提醒：回测必须按 NOTICE_DATE（公告日）对齐，不是 REPORTDATE（报告期）。
"""
import argparse
import csv
import gzip
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qvcore.paths import DATA  # noqa: E402

URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
FIELDS = ["SECURITY_CODE", "SECURITY_NAME_ABBR", "REPORTDATE", "NOTICE_DATE", "QDATE",
          "BASIC_EPS", "BPS", "WEIGHTAVG_ROE", "PARENT_NETPROFIT", "TOTAL_OPERATE_INCOME",
          "XSMLL", "YSTZ", "SJLTZ", "ISNEW"]
UA = {"User-Agent": "Mozilla/5.0"}


def get(url, params, timeout=20):
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{q}", headers=UA)
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:
            if i == 3:
                raise RuntimeError(f"请求失败：{e}") from e
            time.sleep(1.5 * (i + 1))


def _page(report_date, page, page_size=500):
    d = get(URL, {
        "reportName": "RPT_LICO_FN_CPD", "columns": "ALL",
        "filter": f"(REPORTDATE='{report_date}')",
        "pageSize": page_size, "pageNumber": page,
        "sortColumns": "SECURITY_CODE", "sortTypes": "1",
    })
    res = d.get("result") or {}
    try:
        pages = int(res.get("pages") or 0)
    except (TypeError, ValueError):
        pages = 0
    return pages, res.get("data") or []


def fetch_period(report_date, page_size=500, workers=6):
    """单接口每页最多 500 行，按页并发拉（先探总页数）。"""
    from concurrent.futures import ThreadPoolExecutor
    rows = []
    pages, first = _page(report_date, 1, page_size)
    batch = [first]
    if pages > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            batch += list(ex.map(lambda i: _page(report_date, i, page_size)[1],
                                 range(2, pages + 1)))
    for part in batch:
        for r in part:
            rows.append([str(r.get(k, "") if r.get(k) is not None else "") for k in FIELDS])
    # 代码补零到 6 位
    for r in rows:
        r[0] = str(r[0]).zfill(6)
    rows.sort(key=lambda r: r[0])
    return rows


def quarter_ends(start, end):
    out = []
    y, m = start.year, start.month
    for yy in range(start.year, end.year + 1):
        for mm, dd in ((3, 31), (6, 30), (9, 30), (12, 31)):
            d = time.strftime("%Y-%m-%d", (yy, mm, dd, 0, 0, 0, 0, 0, 0))
            if start.isoformat() <= d <= end.isoformat():
                out.append(d)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="财务数据（东财业绩报表快照）")
    ap.add_argument("--start", default="2019-03-31")
    ap.add_argument("--end", default=time.strftime("%Y-%m-%d"))
    ap.add_argument("--out", default=str(DATA / "fin"))
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)

    start = time.strptime(a.start, "%Y-%m-%d")
    end = time.strptime(a.end, "%Y-%m-%d")
    from datetime import date
    dates = quarter_ends(date(start.tm_year, start.tm_mon, start.tm_mday),
                         date(end.tm_year, end.tm_mon, end.tm_mday))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"报告期 {len(dates)} 个：{dates[0]} … {dates[-1]} → {out}")
    ok = skipped = 0
    for i, d in enumerate(dates, 1):
        p = out / f"{d}.csv.gz"
        if p.exists() and not a.force:
            skipped += 1
            continue
        rows = fetch_period(d)
        if not rows:
            print(f"  {d}: 空（未到披露期？）")
            continue
        tmp = p.with_suffix(p.suffix + ".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(FIELDS)
            w.writerows(rows)
        os.replace(tmp, p)
        ok += 1
        print(f"  [{i}/{len(dates)}] {d}: {len(rows)} 行", flush=True)
    print(f"完成：写入 {ok}，跳过 {skipped}")
    return 0 if ok or skipped else 1


if __name__ == "__main__":
    sys.exit(main())
