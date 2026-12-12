"""涨跌停 / 停牌的成交建模（factor 与 smallcap 共用）。

口径（详见 docs/METHODS.md §6.5 与 docs/LIMIT-IMPACT.md）：

- 板幅：主板 10%；ST/*ST 5%；创业板（30 开头）2020-08-24 起 20%，之前 10%；
  科创板（68 开头）20%。20% 板块的 ST 股在改革后同样是 20%（现实如此），
  只有 10% 板块的 ST 才是 5%（创业板改革前的 ST 也走 5%）。
- 判定（两套，`limit_mode` 选）：
  - `open`（默认）：**一字板**。开盘价已经贴住涨跌停价 → 买不到/卖不掉。
    `open >= preclose ×(1+板幅/100) − 0.005` 判一字涨停，`open <= preclose ×(1−板幅/100) + 0.005`
    判一字跌停（0.005 元 = 0.01 元报价步长的一半，吸收交易所按分四舍五入的误差）。
    收盘涨停但当天开过板、开盘买得进的票不再被误剔。缺 `preclose` 或 `open<=0` 时回退 pct 判定。
  - `pct`（旧口径）：当日 `pctChg >= 板幅 - 0.2` 视为涨停，`pctChg <= -板幅 + 0.2` 视为跌停
    （0.2 用来吸收四舍五入与停牌前后的小数误差）。收在涨停就当作买不到，偏保守。
- 买入：买入日涨停 → 该票剔除，不补下一名，等权分母同步缩小。
- 卖出：卖出日跌停 → 顺延到下一个「非跌停且有价」的交易日，最多 5 个交易日；
  顺延不了就按卖出日收盘价计，视作持有到区间末。
"""
import numpy as np

# 创业板注册制改革：涨跌幅从 10% 放宽到 20% 的生效日
CHINEXT_REFORM = np.datetime64("2020-08-24")
EPS = 0.2          # pct 口径的判定容差（百分点）
PX_TOL = 0.005     # open 口径的判定容差（元）= 0.01 元报价步长的一半
MAX_DELAY = 5      # 跌停卖不出，最多顺延几个交易日
MODES = ("open", "pct")


def band_pct(code, days, is_st):
    """逐日涨跌停幅度（百分点）。days: datetime64[D] 数组；is_st: 0/1 数组。"""
    n = len(days)
    code = str(code)
    if code.startswith("68"):
        band = np.full(n, 20.0)
    elif code.startswith("30"):
        band = np.where(days >= CHINEXT_REFORM, 20.0, 10.0)
    else:
        band = np.full(n, 10.0)
    st = np.asarray(is_st).astype(float) == 1
    if st.any():
        # 20% 板块的 ST 仍是 20%；10% 板块的 ST 是 5%
        st_band = np.where(band >= 20.0, 20.0, 5.0)
        band = np.where(st, st_band, band)
    return band


def limit_flags(pct, band):
    """pct 口径：→ (limup, limdn) int8 数组。pct 为 NaN（无数据）时标记为 0。"""
    pct = np.asarray(pct, dtype=np.float64)
    band = np.asarray(band, dtype=np.float64)
    with np.errstate(invalid="ignore"):
        up = pct >= band - EPS
        dn = pct <= -band + EPS
    return (up & np.isfinite(pct)).astype(np.int8), (dn & np.isfinite(pct)).astype(np.int8)


def limit_flags_open(pre, op, band, pct, tol=PX_TOL):
    """open 口径（一字板）：开盘价贴住涨跌停价 → (limup, limdn) int8。

    涨跌停价 = 前收 ×(1 ± 板幅/100)，交易所按 0.01 元四舍五入，所以用价格绝对容差
    `tol`（默认 0.005 = 半步长）吃掉舍入误差。
    缺 preclose / open<=0 / 非有限 的位回退到 pct 口径（数据没覆盖到的地方不硬判）。
    """
    pre = np.asarray(pre, dtype=np.float64)
    op = np.asarray(op, dtype=np.float64)
    band = np.asarray(band, dtype=np.float64)
    pct = np.asarray(pct, dtype=np.float64)
    ok = np.isfinite(pre) & (pre > 0) & np.isfinite(op) & (op > 0)
    with np.errstate(invalid="ignore"):
        up = ok & (op >= pre * (1.0 + band / 100.0) - tol)
        dn = ok & (op <= pre * (1.0 - band / 100.0) + tol)
    if not ok.all():                      # 逐位回退，不整列回退
        up_p, dn_p = limit_flags(pct, band)
        up = np.where(ok, up, up_p == 1)
        dn = np.where(ok, dn, dn_p == 1)
    return up.astype(np.int8), dn.astype(np.int8)


def limit_flags_mode(mode, pct, band, op=None, pre=None):
    """按 `limit_mode` 选口径。`pct` 恒可用；`open` 需要 op/pre，缺了就退回 pct。"""
    if mode == "pct" or op is None or pre is None:
        return limit_flags(pct, band)
    if mode != "open":
        raise ValueError(f"limit_mode 只能是 {MODES}，收到 {mode!r}")
    return limit_flags_open(pre, op, band, pct)


def sell_plan(ac, limdn, x, cols, px0, t_end, limit=True, max_delay=MAX_DELAY):
    """给出期望卖出日 x 与首选出场价 px0，返回 (sx, px, delayed)。

    ac    : (T, N) 后复权收盘矩阵
    limdn : (T, N) int8 跌停标记
    x     : 期望卖出日的行号（cal 索引）
    px0   : 每只票的首选出场价（部分期用 AC[x]，否则用 OP[x]）
    t_end : 数据末行号（顺延不能越过它）

    跌停卖不出时顺延；顺延不了按 AC[x]（卖出日收盘）计，视作持有到区间末。
    """
    n = len(cols)
    sx = np.full(n, int(x), dtype=np.int64)
    px = np.asarray(px0, dtype=np.float64).copy()
    if not limit or n == 0:
        return sx, px, np.zeros(n, dtype=bool)
    for i, j in enumerate(cols):
        if limdn[x, j] != 1:
            continue
        for t in range(int(x) + 1, min(int(x) + 1 + max_delay, int(t_end) + 1)):
            if limdn[t, j] == 1 or not np.isfinite(ac[t, j]):
                continue
            sx[i] = t
            px[i] = float(ac[t, j])
            break
        else:                                    # 5 日内都卖不出：按卖出日收盘计
            if np.isfinite(ac[x, j]):
                px[i] = float(ac[x, j])
    return sx, px, sx > int(x)


def path_with_sales(ac, b, t_end, cols, ent, sx, px):
    """持仓期日频净值路径：卖出日**之后**按卖出价冻结，不再跟随行情。

    sx 全等于 t_end 时（没顺延、没退市）结果与旧的 `_path`（AC 到卖出日）逐位一致：
    这样涨跌停开关之外的口径不变，对比表只反映成交建模本身的差异。
    返回长度 t_end-b+1 的数组（等权，NaN 位用 nanmean 剔除，与旧口径一致）。
    """
    seg = ac[b:t_end + 1][:, cols].astype(np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = seg / np.asarray(ent, dtype=np.float64)[None, :]
        day = np.arange(b, t_end + 1)[:, None]
        sold = day > np.asarray(sx, dtype=np.int64)[None, :]      # 严格大于：卖出日仍按当日价
        fin = np.broadcast_to(np.asarray(px, dtype=np.float64)[None, :] / ent[None, :], r.shape)
        r = np.where(sold, fin, r)
        v = np.nanmean(r, axis=1)
    return np.where(np.isfinite(v), v, np.nan)
