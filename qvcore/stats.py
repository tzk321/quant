"""统计工具：多重检验校正（Deflated Sharpe Ratio, Bailey & López de Prado 2014）。

口径约定（务必先读，全模块统一）：
- `sr` 一律是**每期** Sharpe = 期收益均值 / 期收益标准差。日频数据就是「日 Sharpe」。
  年化 Sharpe = 每期 Sharpe × √252，用 `annual_to_period()` / `period_to_annual()` 互换。
  文献公式里所有 SR 都是每期口径，混用年化值会算出离谱的门槛（差 15.9 倍）。
- `n_obs` 是期数 = 日收益个数 = `len(nav) - 1`。
- `skew` / `kurt` 是期收益的偏度与**非超额**峰度（正态时 kurt = 3.0；pandas 的
  `Series.kurt()` 返回超额峰度，要 +3 才是这里要的值）。

公式（Bailey & López de Prado, "The Deflated Sharpe Ratio", JPM 40(5), 2014）：
    SR₀ = √Var(SR) · [ (1-γ)·Φ⁻¹(1 - 1/N) + γ·Φ⁻¹(1 - 1/(N·e)) ],  γ = 0.5772…
    DSR = Φ( (SR - SR₀)·√(T-1) / √(1 - γ₃·SR + (γ₄-1)/4·SR²) )

Var(SR) 的含义是「N 次试验的 Sharpe 估计量之间的方差」。有两种取法，本模块都支持：
1. 经验值（推荐）：把 N 条真实试验的每期 Sharpe 收集起来算方差 —— 这是文献原意；
2. 兜底值：没有多条试验时，用单个 SR 估计量的渐近方差 `(1 - γ₃SR + (γ₄-1)/4·SR²)/(T-1)`。
取法不同结论会变，报告里必须写明用了哪个（`sr_variance=None` → 兜底）。
"""
from __future__ import annotations

import math

from scipy.stats import norm

EULER_GAMMA = 0.5772156649015329
PERIODS_PER_YEAR = 252


def annual_to_period(sr, periods=PERIODS_PER_YEAR):
    """年化 Sharpe → 每期 Sharpe。"""
    return float(sr) / math.sqrt(periods)


def period_to_annual(sr, periods=PERIODS_PER_YEAR):
    """每期 Sharpe → 年化 Sharpe。"""
    return float(sr) * math.sqrt(periods)


def sharpe_se(sr, n_obs, skew=0.0, kurt=3.0):
    """单个 Sharpe 估计量的渐近标准误（每期口径）。n_obs 是期数。"""
    t = max(int(n_obs) - 1, 1)
    var = (1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr ** 2) / t
    return math.sqrt(max(var, 0.0))


def expected_max_sharpe(sr_variance, n_trials):
    """N 次试验下、纯靠运气能达到的每期 Sharpe 上界 SR₀。

    n_trials <= 1 时不做校正，返回 -inf（DSR 恒为 1，等价于「只看这一条」）。
    """
    n = int(n_trials)
    if n <= 1:
        return float("-inf")
    quant = norm.ppf(1.0 - 1.0 / n)
    # Φ⁻¹(1 - 1/(N·e))：N·e 可能溢出，用 log 形式无必要，N 是整数不会大
    quant_e = norm.ppf(1.0 - 1.0 / (n * math.e))
    return math.sqrt(sr_variance) * ((1.0 - EULER_GAMMA) * quant + EULER_GAMMA * quant_e)


def deflated_sharpe(sr, n_trials, n_obs, skew=0.0, kurt=3.0, sr_variance=None):
    """Bailey & López de Prado (2014) 的 Deflated Sharpe Ratio。

    参数
    ----
    sr : 每期 Sharpe（不是年化！年化值先用 annual_to_period() 换过来）
    n_trials : 一共试了多少个配置。我们的场景 = runs 数量 或 BRIEF/去重后的配置数量
    n_obs : 期数（日收益个数）
    skew, kurt : 期收益的三阶矩（kurt 为正态峰度 3.0 口径）
    sr_variance : 跨试验 Sharpe 的方差；None 时用单估计量渐近方差兜底

    返回
    ----
    (dsr, sr_threshold)：
      dsr          = 「考虑多重检验后这个 Sharpe 仍显著」的概率，Φ 值域 (0, 1)
      sr_threshold = 「纯靠运气能达到的 Sharpe 上限」SR₀（**每期**口径，×√252 得年化）
    """
    sr = float(sr)
    n_obs = int(n_obs)
    if n_obs < 2:
        raise ValueError(f"n_obs 至少 2（收到 {n_obs}）")
    if sr_variance is None:
        sr_variance = sharpe_se(sr, n_obs, skew, kurt) ** 2
    sr0 = expected_max_sharpe(sr_variance, n_trials)
    denom = math.sqrt(max(1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr ** 2, 1e-12))
    if math.isinf(sr0) and sr0 < 0:
        return 1.0, sr0
    dsr = norm.cdf((sr - sr0) * math.sqrt(n_obs - 1) / denom)
    return float(dsr), float(sr0)


def verdict(dsr):
    """判决口径写死（见 docs/DSR.md）：0.95 / 0.90 两条线。"""
    if dsr >= 0.95:
        return "显著"
    if dsr >= 0.90:
        return "边缘"
    return "不显著"


def moments(returns):
    """期收益 → (均值, 标准差, 偏度, 正态口径峰度)。样本不足时退化为 (0, -) 安全值。"""
    import numpy as np

    r = np.asarray([x for x in returns if not math.isnan(x)], dtype=float)  # 去 NaN
    n = r.size
    if n < 4:
        return 0.0, 0.0, 0.0, 3.0
    mean = float(r.mean())
    sd = float(r.std(ddof=1))
    if sd == 0:
        return mean, 0.0, 0.0, 3.0
    z = (r - mean) / sd
    skew = float((z ** 3).mean())
    kurt = float((z ** 4).mean())  # 正态 = 3.0（非超额）
    return mean, sd, skew, kurt
