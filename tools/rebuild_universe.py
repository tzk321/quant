#!/usr/bin/env python3
"""重建全量票池（含退市）→ $QV_DATA/universe_all.json + universe.json

幸存者偏差的根源是「只有当前存活清单」。本脚本把三个来源并成一份全量清单：

  1. 本地已有日线：data/all_daily_bs/*.csv.gz 的文件名（历史上下载过的全部代码，含已退市）
  2. baostock query_stock_basic：上市中（status=1 且 outDate 为空）→ alive
  3. 同一接口的退市股（status=0 或 outDate 非空）→ delisted

分类规则：
  alive    = baostock 当前上市清单
  delisted = baostock 退市清单 ∪ (本地有数据但 baostock 已不在上市清单里)
             —— 后者是为了兜住 baostock 元数据缺行但本地确实有历史行情的情况

用法：
  python tools/rebuild_universe.py                # 联网重建（推荐）
  python tools/rebuild_universe.py --offline      # 不联网：alive/delisted 沿用现有 universe_all.json
  python tools/rebuild_universe.py --check        # 只打印差异，不写文件
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qvcore.paths import DATA  # noqa: E402
import dl_daily as dd  # noqa: E402


def local_codes(data_dir):
    """data/all_daily_bs/*.csv.gz → 代码集合（6 位）。"""
    codes = set()
    for f in glob.glob(str(Path(data_dir) / "all_daily_bs" / "*.csv.gz")):
        base = os.path.basename(f)
        if base.startswith("."):
            continue
        codes.add(base.split(".")[0])
    return codes


def main(argv=None):
    ap = argparse.ArgumentParser(description="重建全量票池（含退市）")
    ap.add_argument("--data", default=str(DATA), help="数据目录（默认 $QV_DATA）")
    ap.add_argument("--offline", action="store_true", help="不联网，沿用现有 universe_all.json 的 alive/delisted")
    ap.add_argument("--check", action="store_true", help="只打印，不写文件")
    a = ap.parse_args(argv)

    data_dir = Path(a.data)
    loc = local_codes(data_dir)
    print(f"本地日线：{len(loc)} 只（{data_dir / 'all_daily_bs'}）")

    old = data_dir / "universe_all.json"
    if a.offline:
        if not old.exists():
            sys.exit("--offline 需要现成的 universe_all.json")
        raw = {}
        try:
            raw = json.loads(old.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            sys.exit(f"读不了 {old}：{e}")
        alive = [str(x) for x in raw.get("alive", [])] or [str(x) for x in raw.get("stocks", [])]
        dead = [(str(x.get("code", x)), str(x.get("out_date", ""))) for x in raw.get("delisted", [])]
        source = "offline：沿用 universe_all.json"
    else:
        alive, dead = dd.bs_stock_basic()
        source = "baostock.query_stock_basic（含退市）"
    alive_set = set(alive)
    dead_set = {c for c, _ in dead} | (loc - alive_set)

    have_dead = dead_set & loc
    alive_nodata = alive_set - loc
    print(f"baostock 上市：{len(alive_set)} 只；退市：{len(dead_set)} 只"
          f"（其中本地有行情 {len(have_dead)} 只）")
    print(f"上市但本地无数据：{len(alive_nodata)} 只（make data 会补）")
    print(f"合计全量：{len(alive_set | dead_set)} 只")

    if a.check:
        return 0
    dmap = dict(dead)
    dead_list = [(c, dmap.get(c, "")) for c in sorted(dead_set)]
    dd.write_universe(sorted(alive_set), dead_list, source=source)
    print(f"→ {data_dir / 'universe_all.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
