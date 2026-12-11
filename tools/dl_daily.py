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
  python tools/dl_daily.py --inc --end 2026-12-10   # 已存在的文件只补最后几天

票池文件（--universe）几种写法都认：
  ["000001", "600000"]            / {"stocks": [...]} / {"alive": [...], "delisted": [...]}
  [{"code": "000001"}, ...]
不指定时优先读 $QV_DATA/universe_all.json，其次 universe.json；两个都不存在时
新生成一份「baostock 全市场 A 股清单（**含退市**）」，并同时写 universe_all.json
（权威，alive/delisted 分开列）与 universe.json（兼容视图，同口径）。
--limit 只取前 N 只（小样本试用）。
"""
import argparse
import csv
import datetime as dt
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
            # universe_all.json 的新写法：alive / delisted 分开列
            parts = [raw.get(k) for k in ("alive", "delisted") if isinstance(raw.get(k), list)]
            if parts:
                raw = [x for part in parts for x in part]
            else:
                raw = [v for v in raw.values() if isinstance(v, list) and v and isinstance(v[0], (str, dict))]
                raw = raw[0] if raw else []
    out = []
    for x in raw:
        code = x.get("code") if isinstance(x, dict) else x
        if code:
            out.append(str(code))
    return out


def _num(code):
    """sh.600000 / 600000.sh / 600000 → 600000（6 位数字代码）。"""
    return to_path_code(code).split(".")[0]


def bs_stock_basic():
    """baostock 全市场 A 股基础信息 → (alive, delisted=[(code, out_date)])。

    query_stock_basic 会连退市股一起返回（status=0 或 outDate 非空），
    这正是治理幸存者偏差要的东西。
    """
    import baostock as bs
    ok = bs.login()
    if ok.error_code != "0":
        sys.exit(f"baostock 登录失败：{ok.error_msg}")
    alive, dead = [], []
    try:
        rs = bs.query_stock_basic()
        if rs.error_code != "0":
            sys.exit(f"query_stock_basic 失败：{rs.error_msg}")
        while rs.next():
            code, _name, _ipo, out_date, typ, status = rs.get_row_data()[:6]
            if typ != "1" or not code.startswith(PREFIX_A):
                continue
            if status == "1" and not out_date:
                alive.append(_num(code))
            else:
                dead.append((_num(code), out_date or ""))
    finally:
        bs.logout()
    return sorted(set(alive)), sorted(set(dead))


def bs_universe(day=None, include_delisted=True):
    """全市场 A 股清单（默认含退市，按代码排序）。"""
    alive, dead = bs_stock_basic()
    if not include_delisted:
        return alive
    return sorted(set(alive) | {c for c, _ in dead})


def write_universe(alive, dead, source="baostock.query_stock_basic"):
    """写两个票池文件（★ 是全量单一口径）：

      data/universe_all.json  {count, alive, delisted, stocks}   ← 权威
      data/universe.json      {count, stocks, note}              ← 兼容视图，指向全量

    dead 是 [(code, out_date)]。start 给定且 dead 早于它时，仍写进文件（不影响清单完整性），
    下载端自己决定要不要拉：早于回测起点的退市股拉下来也只有空数据。
    """
    alive = sorted(set(alive))
    dead = sorted(set(dead))
    allc = sorted(set(alive) | {c for c, _ in dead})
    gen = time.strftime("%Y-%m-%d %H:%M:%S")
    DATA.mkdir(parents=True, exist_ok=True)
    full = {"generated": gen, "source": source, "count": len(allc),
            "alive": alive, "delisted": [{"code": c, "out_date": d} for c, d in dead],
            "stocks": allc}
    (DATA / "universe_all.json").write_text(
        json.dumps(full, ensure_ascii=False, indent=0), encoding="utf-8")
    compat = {"generated": gen, "source": source + "（全量，含退市）", "count": len(allc),
              "note": "与 data/universe_all.json 同口径；权威文件是 universe_all.json",
              "stocks": allc}
    (DATA / "universe.json").write_text(
        json.dumps(compat, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"票池：{len(allc)} 只（上市 {len(alive)} + 退市 {len(dead)}）"
          f" → {DATA / 'universe_all.json'} / universe.json")
    return allc


def write_csv_gz(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(rows)
    os.replace(tmp, path)


def read_csv_gz(path):
    """读已有文件 → (末行日期, 全部数据行)；空文件/坏表头返回 (None, [])。"""
    try:
        with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
            r = csv.reader(f)
            if next(r, None) != FIELDS:
                return None, []
            rows = [row for row in r if row and row[0]]
    except (OSError, EOFError, gzip.BadGzipFile):
        return None, []
    return (rows[-1][0] if rows else None), rows


def next_day(d):
    return (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()


def append_csv_gz(path, new_rows):
    """把 new_rows 并进已有文件（整份重写，表头只出现一次）。

    校验：新行日期严格大于旧末行、新行之间不重复且递增。返回 (旧末行, 新增行数)。
    """
    last, old = read_csv_gz(path)
    if not old:
        raise ValueError(f"{path.name}: 旧文件无数据行，无法追加")
    dates = [r[0] for r in new_rows]
    if any(d <= last for d in dates):
        raise ValueError(f"{path.name}: 新行 {min(dates)} 未晚于旧末行 {last}")
    if len(dates) != len(set(dates)):
        raise ValueError(f"{path.name}: 新行日期重复")
    if any(dates[i] >= dates[i + 1] for i in range(len(dates) - 1)):
        raise ValueError(f"{path.name}: 新行日期非递增")
    write_csv_gz(path, old + new_rows)
    return last, len(new_rows)


def fetch_bs(codes, start, end, out, force, inc=False):
    import baostock as bs
    lg = bs.login()
    if lg.error_code != "0":
        sys.exit(f"baostock 登录失败：{lg.error_msg}")
    t0 = time.time()
    ok = skipped = empty = appended = uptodate = 0
    fails = []
    try:
        for i, code in enumerate(codes, 1):
            p = out / (to_path_code(code) + ".csv.gz")
            q_start = start
            if p.exists() and not force:
                last = read_csv_gz(p)[0] if inc else None
                if not inc:
                    skipped += 1
                    continue
                if last is None:            # 文件坏了：整份重下
                    pass
                elif last >= end:           # 已经到 end，不用补
                    uptodate += 1
                    continue
                else:
                    q_start = max(start, next_day(last))
            rows = []
            rs = None
            for attempt in range(4):
                rs = bs.query_history_k_data_plus(
                    to_bs_code(code), ",".join(FIELDS),
                    start_date=q_start, end_date=end, frequency="d", adjustflag="3")
                if rs.error_code == "0":
                    while rs.next():
                        r = rs.get_row_data()
                        if r[5]:            # close 为空 = 停牌/无数据，跳过
                            rows.append(r)
                    break
                time.sleep(1.5 * (attempt + 1))
            if not rows:
                if p.exists() and not force and inc and q_start > start:
                    uptodate += 1     # 没有更新的交易日（停牌/窗口内无 bar）
                else:
                    empty += 1
                    fails.append((code, rs.error_msg if rs else "no result"))
            elif p.exists() and not force and inc and q_start > start:
                try:
                    append_csv_gz(p, rows)
                    appended += 1
                except ValueError as e:
                    fails.append((code, str(e)))
                    empty += 1
            else:
                write_csv_gz(p, rows)
                ok += 1
            if i % 20 == 0 or i == len(codes):
                el = time.time() - t0
                eta = el / i * (len(codes) - i)
                print(f"[{i}/{len(codes)}] ok={ok} inc={appended} skip={skipped} "
                      f"uptodate={uptodate} empty={empty} {el:.0f}s ETA {eta:.0f}s", flush=True)
    finally:
        bs.logout()
    return {"ok": ok, "skipped": skipped, "empty": empty,
            "appended": appended, "uptodate": uptodate, "fails": fails}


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


def fetch_em(codes, start, end, out, force, workers, inc=False):
    from concurrent.futures import ThreadPoolExecutor
    endc = end.replace("-", "")

    def plan(c):
        """→ (code, beg, 是否增量)；None 表示跳过。"""
        p = out / (to_path_code(c) + ".csv.gz")
        if force or not p.exists():
            return c, start.replace("-", ""), False
        if not inc:
            return None
        last = read_csv_gz(p)[0]
        if last is None or last >= end:
            return None
        return c, next_day(last).replace("-", ""), True

    plans = [x for x in (plan(c) for c in codes) if x]
    skipped = len(codes) - len(plans)
    ok = appended = empty = 0
    fails = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (code, rows, err, is_inc) in enumerate(ex.map(
                lambda t: (t[0], *fetch_em_one(t[0], t[1], endc), t[2]), plans), 1):
            if err or not rows:
                empty += 1
                fails.append((code, err or "no rows"))
            elif is_inc:
                try:
                    append_csv_gz(out / (to_path_code(code) + ".csv.gz"), rows)
                    appended += 1
                except ValueError as e:
                    empty += 1
                    fails.append((code, str(e)))
            else:
                write_csv_gz(out / (to_path_code(code) + ".csv.gz"), rows)
                ok += 1
            if i % 20 == 0 or i == len(plans):
                el = time.time() - t0
                print(f"[{i}/{len(plans)}] ok={ok} inc={appended} skip={skipped} empty={empty} "
                      f"{el:.0f}s ETA {el / i * (len(plans) - i):.0f}s", flush=True)
    return {"ok": ok, "skipped": skipped, "empty": empty,
            "appended": appended, "uptodate": 0, "fails": fails}


def main(argv=None):
    ap = argparse.ArgumentParser(description="日线下载（默认 baostock 不复权）")
    ap.add_argument("--start", default="2019-01-01")
    ap.add_argument("--end", default=time.strftime("%Y-%m-%d"))
    ap.add_argument("--out", default=str(DATA / "all_daily_bs"))
    ap.add_argument("--universe", default=None,
                    help="票池文件；不指定时优先 data/universe_all.json，其次 data/universe.json")
    ap.add_argument("--workers", type=int, default=4, help="仅 --src em 生效（baostock 单会话串行）")
    ap.add_argument("--limit", type=int, default=0, help="只下前 N 只（小样本验收用）")
    ap.add_argument("--all-delisted", action="store_true",
                    help="连退市早于 --start 的票也拉（默认跳过，它们在本区间内没有数据）")
    ap.add_argument("--src", choices=["baostock", "em"], default="baostock")
    ap.add_argument("--force", action="store_true", help="已存在的文件也重下（优先级高于 --inc）")
    ap.add_argument("--inc", action="store_true",
                    help="增量：文件已存在但末行早于 --end 时只补 (末行+1, end)，追加不重写历史")
    a = ap.parse_args(argv)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    uni_path = a.universe
    if uni_path is None:                      # 默认口径：全量（含退市）
        for name in ("universe_all.json", "universe.json"):
            if (DATA / name).exists():
                uni_path = str(DATA / name)
                break
    codes = read_universe(uni_path) if uni_path else None
    if codes is None:
        if a.src != "baostock":
            sys.exit("--src em 需要现成票池：请给 --universe 或先用 baostock 生成")
        alive, dead = bs_stock_basic()
        codes = write_universe(alive, dead)
        skip = [] if a.all_delisted else [c for c, d in dead if d and d < a.start]
        if skip:
            codes = [c for c in codes if c not in set(skip)]
            print(f"跳过 {len(skip)} 只早于 {a.start} 退市的票（--all-delisted 可全拉）")
    if a.limit:
        codes = codes[:a.limit]
        print(f"小样本：只取前 {len(codes)} 只")
    print(f"区间 {a.start} ~ {a.end}，后端 {a.src}，输出 {out}")

    if a.force and a.inc:
        print("--force 优先于 --inc：全部重下")
    if a.src == "baostock":
        st = fetch_bs(codes, a.start, a.end, out, a.force, a.inc and not a.force)
    else:
        print("⚠ em 后端为前复权且字段不全（turn/isST/tradestatus 缺失），不要用于因子回测")
        st = fetch_em(codes, a.start, a.end, out, a.force, a.workers, a.inc and not a.force)

    print(f"完成：写入 {st['ok']}，增量追加 {st['appended']}，跳过 {st['skipped']}，"
          f"已最新 {st['uptodate']}，无数据 {st['empty']}")
    if st["fails"]:
        print("失败样本：", st["fails"][:10])
    return 0 if (st["ok"] or st["appended"] or st["skipped"] or st["uptodate"]) else 1


if __name__ == "__main__":
    sys.exit(main())
