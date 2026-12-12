"""PBO：回测过拟合概率（CSCV，组合对称交叉验证）。

方法出处（公式与定义均照原文，不自行发挥）：
    Bailey, D. H., Borwein, J., López de Prado, M., & Zhu, Q. (2016).
    The Probability of Backtest Overfitting. *Journal of Computational Finance* 20(4).
    DOI 10.21314/JCF.2016.322

原文口径（§3 "The CSCV Method"）：

1. 把 T×N 的收益矩阵 M（T 期、N 个候选配置）按**时间顺序**切成 S 个连续、等长的块
   （S 为偶数，T 不被 S 整除时从最早的那端丢掉余数，保证各块等长）。
2. 枚举「S/2 块做样本内（IS）、剩下 S/2 块做样本外（OOS）」的全部组合
   c ∈ C(S, S/2)，共 C(S,S/2) 种。
3. 对每个组合：
   - 在 IS 上算每个候选的性能指标（原文用 Sharpe），n* = IS 表现最好的候选；
   - 在 OOS 上算同一指标并排名 ω̄_c（1 = 最差，N = 最好），归一化 λ_c = ω̄_c / (N+1)；
   - 若 λ_c < 1/2（IS 最优者掉到 OOS 中位数以下），记一次过拟合事件。
4. PBO = 过拟合事件在全部组合中的频率。
   原文同时给出 logit λ_c = ln(λ_c / (1-λ_c)) 的分布（中位数 ≤ 0 与 λ 中位数 ≤ 0.5 等价）。

本模块的实现约定：
- 性能指标默认 `sharpe` = 子样本期收益均值 / 标准差（不年化；比较在同一个子样本内进行，
  年化因子 √252 只差一个正常数，不影响名次与 λ）。
- S 大时组合数 C(S,S/2) 会爆（S=20 → 184756，S=24 → 2704156）。`max_combos` 以内直接**枚举**；
  超过时用固定 seed 的**无放回随机抽样**，并在返回值的 `sampling` 字段里写明用了哪种、抽了多少。
  S=16 的 C(16,8)=12870 < 默认 50000，永远是枚举。
- 为保证速度，IS/OOS 的均值/方差用「块级和 + 平方和」拼：每个块只算一次 sum / sumsq，
  组合的 IS 聚合只是 8 个向量的加法，12870 个组合 × N 列是毫秒级。
- NaN 约定：调用方负责按行去 NaN；子样本内若某列收益恒定（标准差 0）导致 Sharpe 无定义，
  该列在 IS 里按 -inf 参与选优、在 OOS 排名里按最差处理（rank 0）。返回值的 `degenerate`
  记这类事件的次数，便于判断结论是不是被一堆常数序列撑起来的。
"""
from __future__ import annotations

import math
from itertools import combinations
from math import comb

import numpy as np


def _sharpe_from_agg(s, ss, n):
    """由列和、列平方和、行数算每列每期 Sharpe。"""
    n = float(n)
    if n < 2:
        return np.full(s.shape, np.nan)
    mean = s / n
    var = (ss - n * mean ** 2) / (n - 1.0)
    sd = np.sqrt(np.clip(var, 0.0, None))
    out = np.full(s.shape, np.nan)
    ok = sd > 0
    out[ok] = mean[ok] / sd[ok]
    return out


def block_bounds(t, s):
    """等长切块（丢掉最早端的余数）。返回 [(start, end), ...]，长度 S。"""
    if s % 2 != 0 or s < 2:
        raise ValueError(f"S 必须是 >=2 的偶数，收到 {s}")
    if s > t:
        raise ValueError(f"S={s} 大于观测期数 T={t}，无法切块")
    m = t // s
    drop = t - m * s
    return [(drop + i * m, drop + (i + 1) * m) for i in range(s)]


def _metrics(block_sum, block_sumsq, n):
    return _sharpe_from_agg(block_sum, block_sumsq, n)


def cscv(M, s=16, max_combos=50000, seed=0, metric="sharpe"):
    """CSCV 主函数。

    参数
    ----
    M : array-like (T, N)：每列一个候选的期收益。不得含 NaN（调用方先按行清洗）。
    s : 切块数，偶数，默认 16（C(16,8)=12870，可枚举）。
    max_combos : 组合数上限；超过则随机抽样（seed 固定）。
    metric : "sharpe"（默认，原文口径）或 "mean"（原文兼容的简化指标，仅作敏感性对照）。

    返回 dict：
        pbo            过拟合概率（λ < 0.5 的组合占比）
        s, t, n        切块数、使用的期数、候选数
        n_combos       实际评估的组合数
        sampling       "exhaustive" 或 "random:<n>/<total>"
        metric         "sharpe" / "mean"
        logits         (n_combos,) logit λ_c
        is_best        (N,) 每个候选在 IS 中被选中（argmax）的次数
        oos_rank_median(N,) 每个候选在 OOS 中的名次中位数（1=最差，N=最好）
        oos_lambda_median(N,) 归一化后的同一量（λ = rank/(N+1)）
        degenerate     子样本内 Sharpe 无定义（常数序列）的列次数
        is_oos         每个组合的 (IS Sharpe 矩阵, OOS Sharpe 矩阵) 摘要不返回，避免膨胀
    """
    M = np.asarray(M, dtype=np.float64)
    if M.ndim != 2:
        raise ValueError(f"M 必须是二维矩阵，收到 shape={M.shape}")
    t, n = M.shape
    if n < 2:
        raise ValueError(f"候选数 N={n} < 2，PBO 无意义")
    if not np.isfinite(M).all():
        raise ValueError("M 含 NaN/Inf；请先在调用方按行清洗（dropna）")
    if metric not in ("sharpe", "mean"):
        raise ValueError(f"metric 只能是 sharpe / mean，收到 {metric!r}")

    bounds = block_bounds(t, s)
    m = bounds[0][1] - bounds[0][0]          # 每块行数
    bs = np.empty((s, n))
    bq = np.empty((s, n))
    for i, (lo, hi) in enumerate(bounds):
        seg = M[lo:hi]
        bs[i] = seg.sum(axis=0)
        bq[i] = (seg * seg).sum(axis=0)

    total = comb(s, s // 2)
    if total <= max_combos:
        combos = list(combinations(range(s), s // 2))
        sampling = "exhaustive"
    else:
        rng = np.random.default_rng(seed)
        seen = set()
        combos = []
        while len(combos) < max_combos:
            c = tuple(sorted(int(x) for x in rng.choice(s, s // 2, replace=False)))
            if c in seen:
                continue
            seen.add(c)
            combos.append(c)
        sampling = f"random:{max_combos}/{total}"

    logits = np.empty(len(combos))
    is_best = np.zeros(n, dtype=np.int64)
    oos_ranks = np.empty((len(combos), n))
    degenerate = 0
    nb = s // 2

    for k, c in enumerate(combos):
        mask = np.zeros(s, dtype=bool)
        mask[list(c)] = True
        s_is = bs[mask].sum(axis=0)
        q_is = bq[mask].sum(axis=0)
        s_oos = bs[~mask].sum(axis=0)
        q_oos = bq[~mask].sum(axis=0)
        if metric == "sharpe":
            v_is = _sharpe_from_agg(s_is, q_is, nb * m)
            v_oos = _sharpe_from_agg(s_oos, q_oos, nb * m)
        else:
            v_is = s_is / (nb * m)
            v_oos = s_oos / (nb * m)
        degenerate += int(np.isnan(v_is).sum() + np.isnan(v_oos).sum())

        # IS 最优（NaN 视作 -inf）
        vis = np.where(np.isfinite(v_is), v_is, -np.inf)
        star = int(np.argmax(vis))
        is_best[star] += 1

        # OOS 名次：1 = 最差，N = 最好；NaN 记 0（比最差还差）
        vo = np.where(np.isfinite(v_oos), v_oos, -np.inf)
        order = np.argsort(vo, kind="stable")
        rank = np.empty(n)
        rank[order] = np.arange(1, n + 1)
        rank[~np.isfinite(v_oos)] = 0.0
        oos_ranks[k] = rank

        lam = rank[star] / (n + 1.0)
        lam = min(max(lam, 1e-6), 1 - 1e-6)
        logits[k] = math.log(lam / (1.0 - lam))

    pbo = float(np.mean(logits < 0.0))
    return {
        "pbo": pbo,
        "s": int(s),
        "t": int(t),
        "n": int(n),
        "rows_used": int(m * s),
        "rows_dropped_from_start": int(t - m * s),
        "n_combos": len(combos),
        "sampling": sampling,
        "metric": metric,
        "logits": logits,
        "logit_median": float(np.median(logits)),
        "logit_q": [float(np.quantile(logits, q)) for q in (0.05, 0.25, 0.5, 0.75, 0.95)],
        "is_best": is_best,
        "oos_rank_median": np.median(oos_ranks, axis=0),
        "oos_lambda_median": np.median(oos_ranks, axis=0) / (n + 1.0),
        "degenerate": int(degenerate),
    }


def verdict(pbo):
    """判决线写死（见 docs/PBO.md）：0.5 是中位数分界，没有别的调参空间。"""
    if pbo >= 0.5:
        return "选优在骗自己"
    if pbo >= 0.35:
        return "偏危险"
    return "未见系统性过拟合"
