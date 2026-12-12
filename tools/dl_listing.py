#!/usr/bin/env python3
"""上市/退市日表 → $QV_DATA/listing.json

用途：把 `AGE`（数据里的第几根 K 线）换成**真实上市日**，判「上市满 N 个自然日」。

为什么不能用行序号：数据从 2019-01-01 起算，2019 年前上市的老票行序号从 0 开始，
2020-12 只有约 480；而 2019 年下半年上市的票到 2020 年下半年就真满一年了。
行序号在两个方向上都错：老票被低估、新股被高估（要等数据里攒够 250 根才进池）。

数据源：baostock `query_stock_basic()` → 每只票的 ipoDate / outDate（一次调用全市场）。

输出格式（data/listing.json）：

    {"generated": "...", "source": "baostock.query_stock_basic",
     "count": 5568,
     "stocks": {"000001": {"ipo": "1991-04-03", "out": ""}, ...}}

`out` 为空字符串表示仍在上市。回测层用 `当日 >= ipo + 250 自然日` 判「上市满一年」，
用 `out` 非空且 `当日 > out` 判「已退市」。

用法：
  python tools/dl_listing.py                  # 全量重写
  python tools/dl_listing.py --inc            # 合并：保留旧条目，只补缺失 / 回填空的 out
  python tools/dl_listing.py --check          # 只打印统计，不写文件
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qvcore.paths import DATA  # noqa: E402
import dl_daily as dd  # noqa: E402

SOURCE = "baostock.query_stock_basic"


def fetch():
    """→ {code: {"ipo": 'YYYY-MM-DD', "out": 'YYYY-MM-DD'|''}}（A 股全市场，含退市）"""
    import baostock as bs
    lg = bs.login()
    if lg.error_code != "0":
        sys.exit(f"baostock 登录失败：{lg.error_msg}")
    out = {}
    try:
        rs = bs.query_stock_basic()
        if rs.error_code != "0":
            sys.exit(f"query_stock_basic 失败：{rs.error_msg}")
        while rs.next():
            code, _name, ipo, out_date, typ, _status = rs.get_row_data()[:6]
            if typ != "1" or not code.startswith(dd.PREFIX_A):
                continue
            out[dd._num(code)] = {"ipo": ipo or "", "out": out_date or ""}
    finally:
        bs.logout()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="上市/退市日表（baostock）")
    ap.add_argument("--data", default=str(DATA), help="数据目录（默认 $QV_DATA）")
    ap.add_argument("--inc", action="store_true",
                    help="合并模式：保留旧条目，补新代码、回填旧条目里空着的 out（不覆盖已有 ipo）")
    ap.add_argument("--check", action="store_true", help="只打印统计，不写文件")
    a = ap.parse_args(argv)

    data_dir = Path(a.data)
    p = data_dir / "listing.json"
    old = {}
    if p.exists():
        try:
            old = json.loads(p.read_text(encoding="utf-8")).get("stocks", {}) or {}
        except (OSError, json.JSONDecodeError) as e:
            sys.exit(f"读不了 {p}：{e}（去掉 --inc 可全量重写）")

    print("拉 baostock query_stock_basic …", flush=True)
    t0 = time.time()
    fresh = fetch()
    print(f"  拿到 {len(fresh)} 只，{time.time() - t0:.1f}s")

    if a.inc and old:
        merged = dict(old)
        added = back = changed = 0
        for c, v in fresh.items():
            o = merged.get(c)
            if o is None:
                merged[c] = v
                added += 1
            elif not o.get("out") and v.get("out"):
                o["out"] = v["out"]
                back += 1
            elif v.get("out") and o.get("out") != v.get("out"):
                o["out"] = v["out"]
                changed += 1
        print(f"  合并：新增 {added}，回填退市日 {back}，退市日更正 {changed}，保留旧条目 {len(merged) - len(added) - back - changed}")
        stocks = merged
    else:
        stocks = fresh

    n_dead = sum(1 for v in stocks.values() if v.get("out"))
    no_ipo = sum(1 for v in stocks.values() if not v.get("ipo"))
    print(f"合计 {len(stocks)} 只：上市中 {len(stocks) - n_dead}，已退市 {n_dead}，缺 ipoDate {no_ipo}")
    if a.check:
        return 0

    doc = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "source": SOURCE,
           "count": len(stocks), "stocks": dict(sorted(stocks.items()))}
    data_dir.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"→ {p}（{p.stat().st_size / 1024:.0f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
