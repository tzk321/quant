#!/usr/bin/env python3
"""日线下载器 → $QV_DATA/all_daily_bs/<代码>.csv.gz

两个后端：
  baostock（默认）  不复权日线，字段齐全：date,code,open,high,low,close,preclose,
                    volume,amount,turn,tradestatus,pctChg,isST —— 与仓库数据口径一致。
                    策略里的「后复权」由 pctChg 复利重建（见 qvcore/data.py:fac）。
  em               东财 push2his 前复权（原 fetch_qfq.py 的参数化版本）。没有 turn/isST/
                    tradestatus，pctChg 由相邻收盘价反推，volume 为「手」换算成股。
                    只在 baostock 不可用时应急，字段缺失会直接影响因子类策略。

用法：
  python tools/dl_daily.py --start 2019-01-01 --end 2026-12-10 --limit 20
  python tools/dl_daily.py --universe data/universe.json --workers 4 --src em
  python tools/dl_daily.py --force            # 已存在的文件重下

票池文件（--universe）三种写法都认：
  ["000001", "600000"]            / {"stocks": [...]}
  [{"code": "000001"}, ...]
不指定时用 baostock 全市场 A 股清单（沪深主板/创业板/科创板），并写到
$QV_DATA/universe.json；--limit 只取前 N 只（小样本试用）。
"""
import argparse
import csv
import gzip
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qvcore.paths import DATA  # noqa: E402

FIELDS = ["date", "code", "open", "high", "low", "close", "preclose",
          "volume", "amount", "turn", "tradestatus", "pctChg", "isST"]
PREFIX_A = ("sh.60", "sz.00", "sz.30", "sh.68", "bj.4", "bj.8")
UA = {"User-Agent": "Mozilla/5.0"}
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def to_path_code(code):
    """000001 / sz.000001 / 000001.sz → 000001.sz（文件名）"""
    c = str(code).strip().lower()
    if "." in c:
        a, b = c.split(".", 1)
        return f"{a}.{b}" if a.isdigit() else f"{b}.{a}"
    return f"{c}.sz" if c[0] in "03" else f"{c}.sh"


def to_bs_code(code):
    """任意写法 → baostock 的 sz.000001"""
    p = to_path_code(code)
    num, ex = p.split(".")
    return f"{ex}.{num}"


def read_universe(path):
    if not path or not Path(path).exists():
        return None
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(f"票池文件读不了：{path}（{e}）")
    if isinstance(raw, dict):
        for k in ("stocks", "codes", "universe"):
            if isinstance(raw.get(k), list):
                raw = raw[k]
                break
        else:
            raw = [v for v in raw.values() if isinstance(v, list) and v and isinstance(v[0], (str, dict))]
            raw = raw[0] if raw else []
    out = []
    for x in raw:
        code = x.get("code") if isinstance(x, dict) else x
        if code:
            out.append(str(code))
    return out


def bs_universe(day):
    """baostock 全市场 A 股清单（上市中，按代码排序）。"""
    import baostock as bs
    rs = bs.query_stock_basic()
    codes = []
    while rs.next():
        code, _name, _ipo, out_date, typ, status = rs.get_row_data()[:6]
        if typ != "1" or status != "1" or out_date:
            continue
        if code.startswith(PREFIX_A):
            codes.append(code)
    return sorted(set(codes))


def write_csv_gz(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(rows)
    os.replace(tmp, path)


def fetch_bs(codes, start, end, out, force):
    import baostock as bs
    lg = bs.login()
    if lg.error_code != "0":
        sys.exit(f"baostock 登录失败：{lg.error_msg}")
    t0 = time.time()
    ok = skipped = empty = 0
    fails = []
    try:
        for i, code in enumerate(codes, 1):
            p = out / (to_path_code(code) + ".csv.gz")
            if p.exists() and not force:
                skipped += 1
                continue
            rows = []
            for attempt in range(4):
                rs = bs.query_history_k_data_plus(
                    to_bs_code(code), ",".join(FIELDS),
                    start_date=start, end_date=end, frequency="d", adjustflag="3")
                if rs.error_code == "0":
                    while rs.next():
                        r = rs.get_row_data()
                        if r[5]:            # close 为空 = 停牌/无数据，跳过
                            rows.append(r)
                    break
                time.sleep(1.5 * (attempt + 1))
            if not rows:
                empty += 1
                fails.append((code, rs.error_msg))
            else:
                write_csv_gz(p, rows)
                ok += 1
            if i % 20 == 0 or i == len(codes):
                el = time.time() - t0
                eta = el / i * (len(codes) - i)
                print(f"[{i}/{len(codes)}] ok={ok} skip={skipped} empty={empty} "
                      f"{el:.0f}s ETA {eta:.0f}s", flush=True)
    finally:
        bs.logout()
    return ok, skipped, empty, fails


def secid(code):
    p = to_path_code(code)
    num, ex = p.split(".")
    return ("1." if ex == "sh" else "0.") + num


def fetch_em_one(code, beg, end):
    url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?"
           f"secid={secid(code)}&fields1=f1,f2,f3,f4,f5&fields2=f51,f52,f53,f54,f55,f56,f57"
           f"&klt=101&fqt=1&beg={beg}&end={end}&lmt=10000")
    last = None
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers=UA)
            with OPENER.open(req, timeout=12) as r:
                d = json.load(r)
            ks = (d.get("data") or {}).get("klines") or []
            out = []
            for s in ks:
                f = s.split(",")
                if len(f) < 6:
                    continue
                close = float(f[2])
                if min(float(f[1]), close, float(f[3]), float(f[4])) <= 0:
                    continue
                pre = last if last else close
                last = close
                vol = float(f[5]) * 100      # 东财是「手」→ 股
                out.append([f[0], to_bs_code(code), f[1], f[3], f[4], f[2],
                            f"{pre:.4f}", f"{vol:.0f}", f[6] if len(f) > 6 else "",
                            "", "1", f"{(close / pre - 1) * 100:.6f}", "0"])
            return out, None
        except Exception as e:
            if i == 3:
                return [], f"{type(e).__name__}: {e}"
            time.sleep(1.5 * (i + 1))


def fetch_em(codes, start, end, out, force, workers):
    from concurrent.futures import ThreadPoolExecutor
    beg, endc = start.replace("-", ""), end.replace("-", "")
    todo = [c for c in codes if force or not (out / (to_path_code(c) + ".csv.gz")).exists()]
    skipped = len(codes) - len(todo)
    ok, empty, fails = 0, 0, []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (code, rows, err) in enumerate(ex.map(
                lambda c: (c, *fetch_em_one(c, beg, endc)), todo), 1):
            if err or not rows:
                empty += 1
                fails.append((code, err or "no rows"))
            else:
                write_csv_gz(out / (to_path_code(code) + ".csv.gz"), rows)
                ok += 1
            if i % 20 == 0 or i == len(todo):
                el = time.time() - t0
                print(f"[{i}/{len(todo)}] ok={ok} skip={skipped} empty={empty} "
                      f"{el:.0f}s ETA {el / i * (len(todo) - i):.0f}s", flush=True)
    return ok, skipped, empty, fails


def main(argv=None):
    ap = argparse.ArgumentParser(description="日线下载（默认 baostock 不复权）")
    ap.add_argument("--start", default="2019-01-01")
    ap.add_argument("--end", default=time.strftime("%Y-%m-%d"))
    ap.add_argument("--out", default=str(DATA / "all_daily_bs"))
    ap.add_argument("--universe", default=str(DATA / "universe.json"))
    ap.add_argument("--workers", type=int, default=4, help="仅 --src em 生效（baostock 单会话串行）")
    ap.add_argument("--limit", type=int, default=0, help="只下前 N 只（小样本验收用）")
    ap.add_argument("--src", choices=["baostock", "em"], default="baostock")
    ap.add_argument("--force", action="store_true", help="已存在的文件也重下")
    a = ap.parse_args(argv)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    codes = read_universe(a.universe)
    if codes is None:
        if a.src != "baostock":
            sys.exit("--src em 需要现成票池：请给 --universe 或先用 baostock 生成")
        import baostock as bs
        bs.login()
        try:
            codes = bs_universe(a.end)
        finally:
            bs.logout()
        uni = Path(a.universe)
        uni.parent.mkdir(parents=True, exist_ok=True)
        uni.write_text(json.dumps({"source": "baostock.query_stock_basic", "stocks": codes},
                                  ensure_ascii=False, indent=0), encoding="utf-8")
        print(f"票池：{len(codes)} 只 → {uni}")
    if a.limit:
        codes = codes[:a.limit]
        print(f"小样本：只取前 {len(codes)} 只")
    print(f"区间 {a.start} ~ {a.end}，后端 {a.src}，输出 {out}")

    if a.src == "baostock":
        ok, skipped, empty, fails = fetch_bs(codes, a.start, a.end, out, a.force)
    else:
        print("⚠ em 后端为前复权且字段不全（turn/isST/tradestatus 缺失），不要用于因子回测")
        ok, skipped, empty, fails = fetch_em(codes, a.start, a.end, out, a.force, a.workers)

    print(f"完成：写入 {ok}，跳过 {skipped}，无数据 {empty}")
    if fails:
        print("失败样本：", fails[:10])
    return 0 if ok or skipped else 1


if __name__ == "__main__":
    sys.exit(main())
