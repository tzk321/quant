#!/usr/bin/env python3
"""参数敏感性扫描：沿一个参数逐档跑回测，看是「参数平原」还是「孤立尖峰」。

  uv run python tools/sensitivity.py --strategy factor --param holdings --values 20,30,50,70,100
  uv run python tools/sensitivity.py --strategy factor --param ma_window --values 120,160,200,250
  uv run python tools/sensitivity.py --strategy factor \
      --param holdings --values 20,50,100 --param ma_window --values 160,200

判读标准（写死，见 docs/SENSITIVITY.md）：
  取 Sharpe 最高的那一档为最优；**如果最优档两侧任一相邻档的 Sharpe 掉超过 0.3，判「孤立尖峰」，不可信**；
  否则判「参数平原」。最优档落在扫描边界上时无法判定（缺一侧邻居），只报「边界最优」。

复用 `qv.py run` 的同一条路径：直接调用 `qvstrategies.<strategy>.run(**kw)`，不重写回测。
默认**不落盘**（不写 runs/），避免污染 `tools/dsr_report.py` 的试验次数 N；要留证据加 `--save`。
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SHARPE_DROP_LIMIT = 0.3   # 判「孤立尖峰」的阈值，写死


def parse_set(items):
    kw = {}
    for it in items or []:
        k, _, v = it.partition("=")
        if not _:
            sys.exit(f"--set 要 k=v：{it}")
        try:
            v = json.loads(v)
        except json.JSONDecodeError:
            pass
        kw[k] = v
    return kw


def coerce(text):
    """'20' -> 20, '0.25' -> 0.25, 'monthly' -> 'monthly'"""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def run_once(strategy, kw):
    """调一次策略，返回 summary（策略自己的 print 被吞掉，进度由本工具输出）。"""
    mod = importlib.import_module(f"qvstrategies.{strategy}")
    if not hasattr(mod, "run"):
        sys.exit(f"{strategy} 没有 run()")
    buf = io.StringIO()
    t0 = time.time()
    with contextlib.redirect_stdout(buf):
        out = mod.run(**kw)
    out = tuple(out) + (None, None, None)
    summary, trades, nav = out[0], out[1], out[2]
    return summary, trades, nav, time.time() - t0


def sweep(strategy, param, values, base, save=False):
    rows = []
    for i, v in enumerate(values, 1):
        kw = dict(base)
        kw[param] = v
        summary, trades, nav, secs = run_once(strategy, kw)
        strat = summary.get("strat") or {}
        row = {
            "param": param,
            "value": v,
            "sharpe": strat.get("sharpe"),
            "cagr": strat.get("cagr"),
            "maxdd": strat.get("maxdd"),
            "excess_cagr": summary.get("excess_cagr"),
            "bench_sharpe": (summary.get("bench") or {}).get("sharpe"),
            "secs": round(secs, 1),
        }
        rows.append(row)
        print(f"  [{i}/{len(values)}] {param}={v} → Sharpe {row['sharpe']} / "
              f"年化 {row['cagr']} / 超额 {row['excess_cagr']} / MaxDD {row['maxdd']} ({secs:.0f}s)")
        if save:
            from qvcore.core import save_run
            d = save_run(f"{strategy}_sens_{param}={v}", summary, trades, nav)
            row["run"] = str(d.relative_to(ROOT))
    return rows


def judge(rows):
    """返回 (判决, 说明)。最优 = Sharpe 最高那一档。"""
    ok = [r for r in rows if r["sharpe"] is not None]
    if not ok:
        return "无数据", "所有档位都没有 Sharpe"
    idx = max(range(len(ok)), key=lambda i: ok[i]["sharpe"])
    best = ok[idx]
    left = ok[idx - 1] if idx > 0 else None
    right = ok[idx + 1] if idx < len(ok) - 1 else None
    drops = {}
    for side, nb in (("左", left), ("右", right)):
        if nb is not None:
            drops[side] = round(best["sharpe"] - nb["sharpe"], 3)
    detail = (f"最优 {best['param']}={best['value']}（Sharpe {best['sharpe']}）；"
              + ("相邻档落差 " + "、".join(f"{k}{v:+.3f}" for k, v in drops.items()) if drops else "无相邻档")
              + "（正数=掉下去）")
    if left is None and right is None:
        return "无法判定", detail + "；只有一档"
    if left is None or right is None:
        worst = max(drops.values()) if drops else 0.0
        if worst > SHARPE_DROP_LIMIT:
            return "边界最优/可疑", detail + f"；最优落在扫描边界，唯一一侧已掉 {worst:.3f}，建议扩展范围"
        return "边界最优", detail + "；最优落在扫描边界，缺另一侧邻居，无法判定是否尖峰"
    if max(drops.values()) > SHARPE_DROP_LIMIT:
        return "孤立尖峰", detail + f"；单侧落差 > {SHARPE_DROP_LIMIT}，不可信"
    return "参数平原", detail + f"；两侧落差均 ≤ {SHARPE_DROP_LIMIT}"


def print_table(rows):
    head = (f"{'参数':<12}{'取值':>6}{'Sharpe':>8}{'年化':>8}{'超额':>8}"
            f"{'MaxDD':>9}{'基线Sharpe':>11}{'耗时s':>7}")
    print(head)
    print("-" * len(head))
    for r in rows:
        pc = lambda x, n=4: "-" if x is None else f"{x:.{n}f}"  # noqa: E731
        print(f"{str(r['param']):<12}{str(r['value']):>6}{pc(r['sharpe'], 3):>8}"
              f"{pc(r['cagr']):>8}{pc(r['excess_cagr']):>8}{pc(r['maxdd']):>9}"
              f"{pc(r['bench_sharpe'], 3):>11}{r['secs']:>7}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="参数敏感性扫描（参数平原 vs 孤立尖峰）")
    ap.add_argument("--strategy", default="factor")
    ap.add_argument("--param", action="append", default=[], help="要扫的参数名，可重复")
    ap.add_argument("--values", action="append", default=[], help="对应取值，逗号分隔，可重复")
    ap.add_argument("--set", action="append", default=[], help="固定参数 k=v，可多次")
    ap.add_argument("--save", action="store_true", help="把每条结果也写进 runs/（默认不写）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if not a.param:
        sys.exit("至少给一组 --param/--values，例：--param holdings --values 20,50,100")
    if len(a.param) != len(a.values):
        sys.exit(f"--param 与 --values 数量要配对（现在 {len(a.param)} vs {len(a.values)}）")

    base = parse_set(a.set)
    base.setdefault("start", "2020-12-01")
    if a.strategy == "factor":
        base.setdefault("arm", "size")
        base.setdefault("risk", "trend")

    print(f"策略={a.strategy}  固定参数={base}")
    all_rows, verdicts = [], []
    for param, vals in zip(a.param, a.values):
        values = [coerce(v.strip()) for v in vals.split(",") if v.strip()]
        print(f"\n== {param} ∈ {values} ==")
        rows = sweep(a.strategy, param, values, base, a.save)
        all_rows += rows
        v, detail = judge(rows)
        verdicts.append({"param": param, "values": values, "verdict": v, "detail": detail})
        print()

    if a.json:
        print(json.dumps({"strategy": a.strategy, "base": base,
                          "sharpe_drop_limit": SHARPE_DROP_LIMIT,
                          "sweeps": verdicts, "rows": all_rows},
                         ensure_ascii=False, indent=1))
        return 0

    for v in verdicts:
        print(f"== {v['param']} ===")
        print_table([r for r in all_rows if r["param"] == v["param"]])
        print(f"结论：{v['verdict']} —— {v['detail']}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
