#!/usr/bin/env python3
"""扫 runs/*/summary.json，按 Bailey & López de Prado (2014) 的 DSR 做多重检验校正。

  uv run python tools/dsr_report.py                 # 默认 N = runs 数量
  uv run python tools/dsr_report.py --trials 23     # 按 BRIEF 数量算
  uv run python tools/dsr_report.py --top 10        # 只看最好的 10 条
  uv run python tools/dsr_report.py --json          # 机器可读

判决口径写死（见 docs/DSR.md）：
  DSR ≥ 0.95 显著 ｜ 0.90 ≤ DSR < 0.95 边缘 ｜ DSR < 0.90 不显著

口径说明（数字要能核对）：
- summary.json 里的 sharpe 是**年化**值（`qvcore/core.py::metrics` 按 √252 放大）；
  这里先除以 √252 换成每期 Sharpe 才代入 DSR 公式。
- n_obs = len(nav.csv) - 1（日收益个数），skew / kurt 由 nav.csv 的日收益实算。
- Var(SR) 优先用「跨试验 Sharpe 的经验方差」（文献原意）；试验少于 2 条时用渐近方差兜底。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qvcore.stats import (  # noqa: E402
    annual_to_period, deflated_sharpe, moments, period_to_annual, sharpe_se, verdict,
)

RUNS = ROOT / "runs"


def load_runs(runs_dir=RUNS):
    """读所有 run 的 Sharpe / 期数 / 矩，返回 (list[dict], list[被跳过的 run])。"""
    out, skipped = [], []
    for p in sorted(runs_dir.glob("*/summary.json")):
        if p.parent.name.startswith("wf_"):
            continue    # walk-forward 目录不是单配置实验，不计入台试用数 N
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            skipped.append((p.parent.name, "summary.json 读不了"))
            continue
        strat = s.get("strat") or {}
        sharpe = strat.get("sharpe")
        if sharpe is None:
            skipped.append((p.parent.name, "无 strat.sharpe"))
            continue
        nav = p.parent / "nav.csv"
        if not nav.exists():
            skipped.append((p.parent.name, "无 nav.csv"))
            continue
        try:
            navs = pd.read_csv(nav, index_col=0, parse_dates=True).iloc[:, 0]
        except Exception:
            skipped.append((p.parent.name, "nav.csv 读不了"))
            continue
        rets = navs.pct_change().dropna()
        if len(rets) < 2:
            skipped.append((p.parent.name, f"nav 只有 {len(navs)} 行"))
            continue
        _, _, skew, kurt = moments(rets.to_numpy())
        out.append({
            "run": p.parent.name,
            "name": s.get("strategy") or p.parent.name,
            "sharpe_ann": float(sharpe),
            "sharpe_per": annual_to_period(sharpe),
            "n_obs": int(len(rets)),
            "skew": skew,
            "kurt": kurt,
            "cagr": strat.get("cagr"),
            "excess_cagr": s.get("excess_cagr"),
            "maxdd": strat.get("maxdd"),
        })
    return out, skipped


def sr_variance_empirical(rows, key="sharpe_per"):
    """跨试验 Sharpe 的样本方差（文献原意）；试验不足 2 条返回 None。"""
    xs = [r[key] for r in rows if r.get(key) is not None]
    if len(xs) < 2:
        return None
    mean = sum(xs) / len(xs)
    return sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)


def evaluate(rows, n_trials, var_mode="empirical"):
    """给每条 run 算 (dsr, sr0)，原地写入 rows。var_mode: empirical | asymptotic。"""
    var = sr_variance_empirical(rows) if var_mode == "empirical" else None
    for r in rows:
        sv = var if var is not None else None
        dsr, sr0 = deflated_sharpe(
            r["sharpe_per"], n_trials, r["n_obs"], r["skew"], r["kurt"], sr_variance=sv,
        )
        r["dsr"] = dsr
        r["sr0_per"] = sr0
        r["sr0_ann"] = period_to_annual(sr0) if math.isfinite(sr0) else float("-inf")
        r["verdict"] = verdict(dsr)
        r["sr_var_source"] = var_mode if var is not None else "asymptotic"
    return rows


def dedupe(rows):
    """按策略标签去重，保留 Sharpe 最好的那条（标签不同 = 配置不同）。"""
    best = {}
    for r in rows:
        k = r["name"]
        if k not in best or r["sharpe_ann"] > best[k]["sharpe_ann"]:
            best[k] = r
    return list(best.values())


def main(argv=None):
    ap = argparse.ArgumentParser(description="DSR（Deflated Sharpe Ratio）报表")
    ap.add_argument("--runs", default=str(RUNS), help="runs 目录")
    ap.add_argument("--trials", type=int, default=None, help="试验次数 N，默认 = runs 数量")
    ap.add_argument("--top", type=int, default=15, help="按 Sharpe 排序只显示前 N 条，0=全显示")
    ap.add_argument("--unique", action="store_true", help="按策略标签去重后只看最好的一条")
    ap.add_argument("--var", choices=("empirical", "asymptotic"), default="empirical",
                    help="Var(SR) 取法：经验（跨试验方差）或渐近（单估计量标准误）")
    ap.add_argument("--periods", type=int, default=252, help="年化期数，日频 252")
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    a = ap.parse_args(argv)

    rows, skipped = load_runs(Path(a.runs))
    if not rows:
        sys.exit(f"{a.runs} 下没有可用的 run（需要 summary.json + nav.csv）")
    n_runs = len(rows)
    n_trials = a.trials or n_runs
    rows = evaluate(rows, n_trials, a.var)

    grouped = dedupe(rows)
    shown = grouped if a.unique else rows
    shown = sorted(shown, key=lambda r: -r["sharpe_ann"])
    table_rows = shown if not a.top else shown[: a.top]

    if a.json:
        print(json.dumps({
            "n_runs": n_runs,
            "n_unique_configs": len(grouped),
            "n_trials": n_trials,
            "var_mode": a.var,
            "sr_var_used": (rows[0]["sr_var_source"] if rows else None),
            "thresholds": {"significant": 0.95, "marginal": 0.90},
            "rows": table_rows,
        }, ensure_ascii=False, indent=1))
        return 0

    var_used = rows[0]["sr_var_source"]
    print(f"runs={n_runs}  去重配置={len(grouped)}  N(试验)={n_trials}  Var(SR)={var_used}"
          + (f"  跳过={len(skipped)}" if skipped else ""))
    for nm, why in skipped:
        print(f"  ⚠ 跳过 {nm}：{why}")
    print(f"判决线：DSR ≥ 0.95 显著 ｜ 0.90~0.95 边缘 ｜ < 0.90 不显著")
    print()
    head = f"{'策略':<26}{'run':<22}{'Sharpe':>8}{'门槛SR':>8}{'DSR':>8}{'判决':>8}"
    print(head)
    print("-" * len(head))
    for r in table_rows:
        thr = f"{r['sr0_ann']:.3f}" if math.isfinite(r["sr0_ann"]) else "-inf"
        print(f"{r['name'][:24]:<26}{r['run'][:20]:<22}"
              f"{r['sharpe_ann']:>8.3f}{thr:>8}{r['dsr']:>8.3f}{r['verdict']:>8}")

    # 对 N 的敏感性：同一个 Sharpe，试验次数不同结论会完全相反，必须一起报出来
    best = sorted(rows, key=lambda r: -r["sharpe_ann"])[0]
    print()
    print(f"N 敏感性（以最高 Sharpe 的 {best['name']} / {best['run']} 为例）：")
    print(f"  {'N':>5}{'门槛SR(年化)':>14}{'DSR':>8}{'判决':>8}")
    for nt in sorted({1, len(grouped), 9, 23, n_runs, 100}):
        if nt < 1:
            continue
        dsr, sr0 = deflated_sharpe(best["sharpe_per"], nt, best["n_obs"],
                                   best["skew"], best["kurt"],
                                   sr_variance=sr_variance_empirical(rows))
        thr = f"{period_to_annual(sr0):.3f}" if math.isfinite(sr0) else "-inf"
        tag = "  ← 去重配置" if nt == len(grouped) else ("  ← runs" if nt == n_runs else "")
        print(f"  {nt:>5}{thr:>14}{dsr:>8.3f}{verdict(dsr):>8}{tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
