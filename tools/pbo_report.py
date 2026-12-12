#!/usr/bin/env python3
"""扫 runs/*/nav.csv 拼面板，按 Bailey/Borwein/López de Prado/Zhu (2016) 的 CSCV 算 PBO。

  uv run python tools/pbo_report.py                 # 默认：去重 + 覆盖率 90% + S=16 枚举
  uv run python tools/pbo_report.py --no-dedupe     # 不去重（同配置重跑也各算一列）
  uv run python tools/pbo_report.py --s 12          # 换切块数（S 必须偶数）
  uv run python tools/pbo_report.py --metric mean   # 敏感性命：改用子样本均值
  uv run python tools/pbo_report.py --json --out /tmp/pbo.json

判决口径写死（见 docs/PBO.md）：
  PBO ≥ 0.5 选优在骗自己 ｜ 0.35 ≤ PBO < 0.5 偏危险 ｜ PBO < 0.35 未见系统性过拟合。

面板构造口径（数字要能核对）：
- 每个 run 的 nav.csv 转成日收益，index 为日期；不同 run 日期取并集后**按行去 NaN**
  （`dropna(how="any")`），所以矩阵用的是一段所有候选都有的共同区间。
- 默认先按「nav 序列完全相同」去重（62 个 run 里大量是同一配置的重跑，duplicate 列会让
  N 虚高但又不增加信息）。--no-dedupe 保留全部 run。
- 默认要求候选至少覆盖共同区间的 90%（`--min-cov`），否则像 2024-01 才起跑的 run
  会把整段面板截短到 2024 年。被剔除的 run 会列出来。
- walk-forward 目录（`runs/wf_*`）不是单配置实验，默认跳过。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qvcore.pbo import cscv, verdict  # noqa: E402

RUNS = ROOT / "runs"


def _load_nav(path):
    """nav.csv → 日收益 Series（index=date）。坏文件返回 None。"""
    try:
        s = pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0].astype(float)
    except Exception:
        return None
    s = s[~s.index.duplicated(keep="last")].sort_index().dropna()
    if len(s) < 30 or (s <= 0).any():
        return None
    r = s.pct_change().dropna()
    return r if len(r) >= 20 else None


def load_candidates(runs_dir=RUNS, include_wf=False):
    """返回 (candidates: list[dict], skipped: list[(run, why)])。"""
    out, skipped = [], []
    for p in sorted(runs_dir.glob("*/nav.csv")):
        run = p.parent.name
        if run.startswith("wf_") and not include_wf:
            skipped.append((run, "walk-forward 目录，非单配置实验"))
            continue
        r = _load_nav(p)
        if r is None:
            skipped.append((run, "nav.csv 不可用（行数太少/非正/读不了）"))
            continue
        name = run
        sj = p.parent / "summary.json"
        if sj.exists():
            try:
                s = json.loads(sj.read_text(encoding="utf-8"))
                if s.get("strategy"):
                    name = s["strategy"]
            except (OSError, json.JSONDecodeError):
                pass
        out.append({
            "run": run,
            "name": name,
            "ret": r,
            "sharpe_ann": float(r.mean() / r.std(ddof=1) * np.sqrt(252)) if r.std(ddof=1) > 0 else None,
            "hash": hashlib.sha256(np.round(r.to_numpy(), 8).tobytes()).hexdigest()[:12],
        })
    return out, skipped


def dedupe(cands, by="nav"):
    """去重：by="nav" 按收益序列（1e-8 取整后相同），by="label" 按 summary 的策略标签。

    返回 (kept, dropped)。"""
    best, dropped = {}, []
    for c in cands:
        k = c["hash"] if by == "nav" else c["name"]
        if k not in best:
            best[k] = c
        else:
            # 保留 nav 更长（数据更新）的那条，等长时保留靠前的
            if len(c["ret"]) > len(best[k]["ret"]):
                dropped.append(best[k])
                best[k] = c
            else:
                dropped.append(c)
    return list(best.values()), dropped


def build_matrix(cands, min_cov=0.9):
    """拼 T×N 收益矩阵，按行去 NaN。返回 (M, dates, kept, dropped)。"""
    ser = {c["run"]: c["ret"] for c in cands}
    df = pd.DataFrame(ser).sort_index()
    lo = df.index.min()
    span = int((df.index >= lo).sum())
    kept, dropped = [], []
    for c in cands:
        n = int(df[c["run"]].notna().sum())
        if n / span >= min_cov:
            kept.append(c)
        else:
            dropped.append((c["run"], f"覆盖率 {n / span:.0%} < {min_cov:.0%}（{n}/{span} 期）"))
    if not kept:
        return None, None, [], dropped
    sub = df[[c["run"] for c in kept]].dropna(how="any")
    if sub.empty:
        return None, None, [], dropped
    # dropna 之后再检查一遍：共同区间内仍有列缺数据（正常不会发生）
    return sub.to_numpy(), sub.index, kept, dropped


def _fmt_q(q):
    return "  ".join(f"{x:+.2f}" for x in q)


def main(argv=None):
    ap = argparse.ArgumentParser(description="PBO（CSCV）报表")
    ap.add_argument("--runs", default=str(RUNS), help="runs 目录")
    ap.add_argument("--s", type=int, default=16, help="切块数（偶数，默认 16）")
    ap.add_argument("--metric", choices=("sharpe", "mean"), default="sharpe")
    ap.add_argument("--max-combos", type=int, default=50000, help="组合数上限，超过则随机抽样")
    ap.add_argument("--seed", type=int, default=0, help="随机抽样 seed")
    ap.add_argument("--min-cov", type=float, default=0.9, help="候选最低覆盖率（默认 0.9）")
    ap.add_argument("--dedupe", choices=("nav", "label", "none"), default="nav",
                    help="去重口径：nav=收益序列相同（默认）、label=策略标签相同、none=不去重")
    ap.add_argument("--include-wf", action="store_true", help="把 wf_* 目录也当候选")
    ap.add_argument("--top", type=int, default=0, help="候选明细只显示前 N 条（按被选中次数），0=全显示")
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    ap.add_argument("--out", default=None, help="JSON 写文件（配合 --json）")
    a = ap.parse_args(argv)

    cands, skipped = load_candidates(Path(a.runs), a.include_wf)
    if not cands:
        sys.exit(f"{a.runs} 下没有可用的 nav.csv")
    n_runs = len(cands)
    dropped_dup = []
    if a.dedupe != "none":
        cands, dropped_dup = dedupe(cands, a.dedupe)
    M, dates, kept, dropped_cov = build_matrix(cands, a.min_cov)
    if M is None:
        sys.exit("拼不出共同区间：所有候选的日期都不重叠，或去 NaN 后为空")

    res = cscv(M, s=a.s, max_combos=a.max_combos, seed=a.seed, metric=a.metric)
    rows = []
    for j, c in enumerate(kept):
        rows.append({
            "run": c["run"],
            "name": c["name"],
            "sharpe_ann": None if c["sharpe_ann"] is None else round(c["sharpe_ann"], 4),
            "is_best": int(res["is_best"][j]),
            "is_best_share": round(float(res["is_best"][j]) / res["n_combos"], 4),
            "oos_rank_median": float(res["oos_rank_median"][j]),
            "oos_lambda_median": round(float(res["oos_lambda_median"][j]), 4),
            "n_obs": len(c["ret"]),
        })
    rows.sort(key=lambda r: (-r["is_best"], -r["oos_lambda_median"]))
    if a.top:
        shown = rows[: a.top]
    else:
        shown = rows

    payload = {
        "n_runs": n_runs,
        "n_candidates": len(kept),
        "n_duplicates_dropped": len(dropped_dup),
        "n_low_coverage_dropped": len(dropped_cov),
        "pbo": round(res["pbo"], 4),
        "verdict": verdict(res["pbo"]),
        "s": res["s"],
        "t": res["t"],
        "rows_used": res["rows_used"],
        "rows_dropped_from_start": res["rows_dropped_from_start"],
        "n_combos": res["n_combos"],
        "sampling": res["sampling"],
        "metric": res["metric"],
        "degenerate": res["degenerate"],
        "logit_median": round(res["logit_median"], 4),
        "logit_q05_q25_q50_q75_q95": [round(x, 4) for x in res["logit_q"]],
        "window": [str(dates.min().date()), str(dates.max().date())],
        "candidates": shown,
        "dropped_duplicates": [c["run"] for c in dropped_dup],
        "dropped_low_coverage": [{"run": r, "why": w} for r, w in dropped_cov],
        "skipped": [{"run": r, "why": w} for r, w in skipped],
    }

    if a.json:
        txt = json.dumps(payload, ensure_ascii=False, indent=1)
        if a.out:
            Path(a.out).write_text(txt + "\n", encoding="utf-8")
            print(f"→ {a.out}")
        else:
            print(txt)
        return 0

    print(f"runs={n_runs}  候选={len(kept)}"
          + (f"  去重丢弃={len(dropped_dup)}" if dropped_dup else "")
          + (f"  覆盖率丢弃={len(dropped_cov)}" if dropped_cov else ""))
    print(f"矩阵：T={res['t']}  N={res['n']}  区间 {dates.min().date()} ~ {dates.max().date()}"
          f"  切块 S={res['s']}（每块 {res['rows_used'] // res['s']} 期，"
          f"最早端丢 {res['rows_dropped_from_start']} 期）")
    print(f"组合数={res['n_combos']}（{res['sampling']}）  指标={res['metric']}"
          + (f"  退化列次数={res['degenerate']}" if res["degenerate"] else ""))
    print(f"PBO = {res['pbo']:.4f}  →  {verdict(res['pbo'])}")
    print(f"logit λ 中位数 = {res['logit_median']:+.3f}   "
          f"分位(5/25/50/75/95) = {_fmt_q(res['logit_q'])}")
    print("判决线：PBO ≥ 0.5 选优在骗自己 ｜ 0.35~0.5 偏危险 ｜ < 0.35 未见系统性过拟合")
    for r, w in dropped_cov:
        print(f"  ⚠ 剔除 {r}：{w}")
    print()
    head = f"{'候选':<34}{'run':<22}{'Sharpe':>8}{'IS最优':>9}{'占比':>8}{'OOS名次中位':>12}{'λ中位':>8}"
    print(head)
    print("-" * len(head))
    for r in shown:
        sh = f"{r['sharpe_ann']:.3f}" if r["sharpe_ann"] is not None else "-"
        print(f"{r['name'][:32]:<34}{r['run'][:20]:<22}{sh:>8}"
              f"{r['is_best']:>9}{r['is_best_share']:>8.3f}"
              f"{r['oos_rank_median']:>12.0f}{r['oos_lambda_median']:>8.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
