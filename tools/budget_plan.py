#!/usr/bin/env python3
"""budget_plan：先做算术，再决定挖多少个表达式（BRIEF49 §A）。

问题：DSR 惩罚试验次数 N，而样本外窗口 T 决定「能看见多大的 Sharpe」。
两者乘起来会给出一条硬边界——不是调参能绕过的。本工具把这条边界算出来：

    DSR ≥ target  ⟺  换个写法（见 `qvcore/stats.py` 的公式）：
        sr·√(T−1) / √(1 − γ₃·sr + (γ₄−1)/4·sr²)  ≥  Z(N) + Φ⁻¹(target)
    其中 sr 是**每期** Sharpe，T 是期数，Z(N) 是 N 次标准正态试验的最大期望
    （Bailey & López de Prado 2014 的 SR₀/√Var 项）。

因为 N 只通过 Z(N) 出现且 Z 随 N 单调增，反解「给定 T 和最小年化 Sharpe，N 最多多少」
只要在 N 上二分；反解「给定 T 和 N，最小可检测 Sharpe」在 Sharpe 上二分。

口径（与 `qvcore/stats.py` 完全一致，不另立一套）：
- 一律调用 `expected_max_sharpe` / `deflated_sharpe` 实算，**不复制公式**；
- `sr_variance=None` → 用单个 SR 估计量的渐近方差兜底（`sharpe_se`），
  这是「只有一条策略、没有 N 条试验的 Sharpe 分布」时的保守取法，报告里要写明；
- skew/kurt 默认 0 / 3（正态），可用 `--skew/--kurt` 换成真实净值的矩。

运行：

    uv run python tools/budget_plan.py                 # 默认表（T×SR_ann 的 N 上限 + SR₀ 表）
    uv run python tools/budget_plan.py --years 3 --n 100   # 单点追问：这组预算能看多大 Sharpe
    uv run python tools/budget_plan.py --markdown      # 输出可直接贴进 BRIEF 的 md 表
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qvcore.stats import (  # noqa: E402
    annual_to_period,
    deflated_sharpe,
    expected_max_sharpe,
    period_to_annual,
    sharpe_se,
)

TARGET = 0.95          # docs/DSR.md 的判决线
N_CAP = 10_000_000     # 二分上界（再大也没有实操意义）


def _sr_var(sr_per, n_obs, skew, kurt, sr_variance=None):
    if sr_variance is not None:
        return float(sr_variance)
    return sharpe_se(sr_per, n_obs, skew, kurt) ** 2


def dsr_of(sr_ann, years, n_trials, skew=0.0, kurt=3.0, sr_variance=None):
    """给定年化 Sharpe / 样本外年数 / 试验次数 → DSR。"""
    n_obs = max(int(round(years * 252)), 2)
    sr = annual_to_period(sr_ann)
    var = _sr_var(sr, n_obs, skew, kurt, sr_variance)
    dsr, _ = deflated_sharpe(sr, n_trials, n_obs, skew, kurt, var)
    return dsr


def sr0_ann(years, n_trials, sr_ann_for_var=1.0, skew=0.0, kurt=3.0, sr_variance=None):
    """N 次试验下「纯靠运气」能到多大年化 Sharpe（SR₀）。"""
    n_obs = max(int(round(years * 252)), 2)
    sr = annual_to_period(sr_ann_for_var)
    var = _sr_var(sr, n_obs, skew, kurt, sr_variance)
    return period_to_annual(expected_max_sharpe(var, n_trials))


def max_n(sr_ann, years, target=TARGET, skew=0.0, kurt=3.0, sr_variance=None):
    """给定 T 与最小可检测年化 Sharpe，返回仍能过 target 的最大 N（做不到返回 0）。"""
    if dsr_of(sr_ann, years, 2, skew, kurt, sr_variance) < target:
        return 0
    lo, hi = 2, N_CAP
    if dsr_of(sr_ann, years, hi, skew, kurt, sr_variance) >= target:
        return hi
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if dsr_of(sr_ann, years, mid, skew, kurt, sr_variance) >= target:
            lo = mid
        else:
            hi = mid - 1
    return lo


def min_sr(years, n_trials, target=TARGET, skew=0.0, kurt=3.0, sr_variance=None):
    """给定 T 与 N，返回能过 target 的最小年化 Sharpe（做不到返回 None）。"""
    lo, hi = -4.0, 20.0
    if dsr_of(hi, years, n_trials, skew, kurt, sr_variance) < target:
        return None
    if dsr_of(lo, years, n_trials, skew, kurt, sr_variance) >= target:
        return lo
    for _ in range(200):
        mid = (lo + hi) / 2
        if dsr_of(mid, years, n_trials, skew, kurt, sr_variance) >= target:
            hi = mid
        else:
            lo = mid
    return hi


def _fmt_n(n):
    return "不可能" if n == 0 else f"{n:,}"


def _plain(head, rows):
    w = [max(len(str(r[i])) for r in [head] + rows) for i in range(len(head))]
    out = ["  ".join(str(head[i]).ljust(w[i]) for i in range(len(head))),
           "  ".join("-" * w[i] for i in range(len(head)))]
    out += ["  ".join(str(r[i]).ljust(w[i]) for i in range(len(head))) for r in rows]
    return "\n".join(out)


def table_max_n(years_list, sr_list, target, md, skew=0.0, kurt=3.0, sr_variance=None):
    rows = []
    for t in years_list:
        rows.append([f"{t:g} 年"] + [_fmt_n(max_n(s, t, target, skew, kurt, sr_variance))
                             for s in sr_list])
    head = ["样本外 T"] + [f"SR={s:g}" for s in sr_list]
    if md:
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        out += ["| " + " | ".join(r) + " |" for r in rows]
        return "\n".join(out)
    return _plain(head, rows)


def table_sr0(years_list, n_list, ref_sr, target, md, skew=0.0, kurt=3.0, sr_variance=None):
    rows = []
    for t in years_list:
        rows.append([f"{t:g} 年"] + [f"{sr0_ann(t, n, ref_sr, skew, kurt, sr_variance):.2f}"
                             for n in n_list])
    head = ["样本外 T"] + [f"N={n:,}" for n in n_list]
    if md:
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        out += ["| " + " | ".join(r) + " |" for r in rows]
        return "\n".join(out)
    return _plain(head, rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="DSR 预算算术：先算 N 上限，再定 pop×gens")
    ap.add_argument("--target", type=float, default=TARGET, help="DSR 判决线（默认 0.95）")
    ap.add_argument("--years", type=float, default=3.0, help="单点追问用：样本外年数")
    ap.add_argument("--n", type=int, default=100, help="单点追问用：试验次数 N")
    ap.add_argument("--sr-var", type=float, default=None,
                    help="跨试验 Sharpe 方差（不填则用单估计量渐近方差兜底）")
    ap.add_argument("--skew", type=float, default=0.0, help="期收益偏度（默认 0）")
    ap.add_argument("--kurt", type=float, default=3.0, help="期收益峰度（正态=3，默认 3）")
    ap.add_argument("--ref-sr", type=float, default=1.0, help="算 SR₀ 时用于估方差的年化 Sharpe")
    ap.add_argument("--years-list", default="1,2,3,5,10", help="表格行：样本外年数")
    ap.add_argument("--sr-list", default="0.5,1,1.5,2,2.5,3", help="表格列：年化 Sharpe")
    ap.add_argument("--n-list", default="10,30,100,300,1000,2000", help="SR₀ 表的 N")
    ap.add_argument("--markdown", action="store_true", help="输出 md 表（贴 BRIEF 用）")
    a = ap.parse_args(argv)

    years_list = [float(x) for x in a.years_list.split(",") if x.strip()]
    sr_list = [float(x) for x in a.sr_list.split(",") if x.strip()]
    n_list = [int(x) for x in a.n_list.split(",") if x.strip()]

    print(f"# 口径：DSR target={a.target:g}，skew={a.skew:g}，kurt={a.kurt:g}，"
          f"sr_variance={'经验值 ' + str(a.sr_var) if a.sr_var is not None else '渐近兜底'}"
          f"（ref_sr={a.ref_sr:g}）")
    print()
    print(f"## 表 1：给定 T 与「期望能检测到的最小年化 Sharpe」，N 的上限")
    print(table_max_n(years_list, sr_list, a.target, a.markdown, a.skew, a.kurt, a.sr_var))
    print()
    print(f"## 表 2：给定 T 与 N，「纯靠运气」能达到的年化 Sharpe 上限 SR₀")
    print(table_sr0(years_list, n_list, a.ref_sr, a.target, a.markdown, a.skew, a.kurt, a.sr_var))
    print()
    ms = min_sr(a.years, a.n, a.target, a.skew, a.kurt, a.sr_var)
    print(f"## 单点追问：T={a.years:g} 年、N={a.n} → "
          f"最小可检测年化 Sharpe = {'—' if ms is None else f'{ms:.3f}'}")
    print(f"    SR₀(T={a.years:g}, N={a.n}) = "
          f"{sr0_ann(a.years, a.n, a.ref_sr, a.skew, a.kurt, a.sr_var):.3f}（年化）")
    print(f"    对照：SR=1.0 时 DSR(T={a.years:g}, N={a.n}) = "
          f"{dsr_of(1.0, a.years, a.n, a.skew, a.kurt, a.sr_var):.4f}")
    print(f"    对照：SR=2.0 时 DSR(T={a.years:g}, N={a.n}) = "
          f"{dsr_of(2.0, a.years, a.n, a.skew, a.kurt, a.sr_var):.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
