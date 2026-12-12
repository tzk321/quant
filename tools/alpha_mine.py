#!/usr/bin/env python3
"""alpha_mine：表达式树遗传编程（GP）挖截面因子。

v2（BRIEF49）相对 v1（BRIEF48）改了四处，口径与 `docs/ALPHA-MINING.md` 同步：

1. **覆盖率前置检查**：训练段各截面「因子有效值 / 全池有效股票数」的中位数 < `--min-coverage`
   → 适应度直接判无效（不进候选池），不再依赖验证段事后挡。
2. **已知暴露中性化**：残差因子 = 每截面 `rank(F)` 对 `[1, rank(size), rank(pb), rank(turn)]`
   做 OLS 的残差；**选优与判决都走残差 IC / 残差组合**。防重复集合加上
   `size/pb/turn/vol60/mom120`（`--known-corr`），拦「重新发现已知暴露」。
3. **换手惩罚**：适应度 = `rank IC − λ × 训练段月度换手`，λ 默认 0.01（`--lam`）；
   λ=0/0.01/0.02 三档只做**同批表达式的排序敏感性报告**，不重跑 GP（重跑会改变 N）。
4. **引擎一致**：`daily_nav` 复用主引擎 `qvcore.trading` 的一字涨停剔除 / 跌停顺延 /
   `path_with_sales`，并支持基准 200 日均线的 trend 风控，`--engine {limit,simple}` 默认 limit。

预算：`--max-n`（默认 100）硬校验 `pop × gens`，超了直接退出（BRIEF49 §A 的算术结论）。

口径与 `docs/ALPHA-MINING.md` 一致，改这里要同步改文档：

- **不引第三方库**：GP 与算子全部自写（numpy/pandas/scipy 之外不新增依赖）。
  明确不用 `gplearn`——它的适应度、去重、预算都不可审计，而「试了多少次」正是 DSR 的输入。
- **算子集固定**（17 个）：`rank, zscore, ts_mean, ts_std, ts_sum, delta, pct, ts_rank,
  ts_min, ts_max, corr, add, sub, mul, div, neg, log, abs`。
- **终端集固定**：`open/high/low/close/volume/amount/turn/vwap/preclose/pctChg`
  + 财务 `pb/roe/gm/nm/yoy_rev/yoy_np`（按 `NOTICE_DATE` 对齐，复用 `factor.load_fin` / `factor._pit`）。
- **窗口只允许** `{5,10,20,60,120}`，全部**向后看**（只用 t 及之前），没有居中/全样本统计量。
- **适应度写死**：训练段**截面 rank IC 的均值**，目标是 **t+1 开盘买、t+2 开盘卖的 1 日收益**
  （`OP[t+2]/OP[t+1]-1`，不是 close-to-close——后者含 t→t+1 隔夜跳空，那时还没下单），
  训练段每 `--ic-step`（默认 5）个交易日取一个截面。二选一里选 IC 而不是分组 Sharpe：
  IC 的估计噪声更小，且直接对应「因子是否单调」。
- **防重复**：与已入选因子 |平均截面 rank 相关| > 0.7 的候选直接淘汰。
- **搜索预算固定**：`population=200, generations=10` → 2000 个槽位；实际**不同表达式**个数
  （去重后）才是 DSR 里的 N，写进 `summary.json` 的 `search_budget.n_for_dsr`。

运行：

    uv run python tools/alpha_mine.py --dry          # 1 代冒烟（预算照抄，只是提前停）
    uv run python tools/alpha_mine.py                # 完整 10 代
    uv run python tools/alpha_mine.py --pop 200 --gens 10 --seed 0 --jobs 8
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qvcore.core import RUNS, metrics, period_cost  # noqa: E402
from qvcore.pbo import cscv, verdict as pbo_verdict  # noqa: E402
from qvcore.stats import deflated_sharpe, moments, verdict as dsr_verdict  # noqa: E402
from qvcore.trading import path_with_sales, sell_plan  # noqa: E402
from qvstrategies.factor import (  # noqa: E402
    _panel,
    _pit,
    load_fin,
    load_listing,
    load_pool,
)

TERMINALS = (
    "open", "high", "low", "close", "volume", "amount", "turn", "vwap", "preclose", "pctChg",
    "pb", "roe", "gm", "nm", "yoy_rev", "yoy_np",
)
UNARY = ("rank", "zscore", "neg", "log", "abs")
TS1 = ("ts_mean", "ts_std", "ts_sum", "delta", "pct", "ts_rank", "ts_min", "ts_max")
BINARY = ("add", "sub", "mul", "div")
TS2 = ("corr",)
WINDOWS = (5, 10, 20, 60, 120)
MAX_DEPTH = 4
MAX_NODES = 12

# 预注册切分（BRIEF49-alpha-mine-v2.md §3）：训练段拟合、验证段选优、测试段一次都不碰
TRAIN = ("2020-12-01", "2022-12-31")
VALID = ("2023-01-01", "2023-12-31")
TEST = ("2024-01-01", "2026-12-11")
PANEL_START = "2020-01-01"

# BRIEF49 §B2：中性化用的已知暴露（方向统一为「越大越好」）
NEUTRALIZE = ("size", "pb", "turn")
# BRIEF49 §B2：防重复集合（已知因子）
KNOWN = ("size", "pb", "turn", "vol60", "mom120")

MIN_CS = 100        # 一个截面至少多少只股票才算 IC
MIN_DAYS = 30       # 一个窗口至少多少个截面才算有效


# ---------------------------------------------------------------- 表达式树

def _children(e):
    op = e[0]
    if op in UNARY or op in TS1:
        return [e[1]]
    if op in BINARY or op in TS2:
        return [e[1], e[2]]
    return []


def _rebuild(e, ch):
    op = e[0]
    if op in TS1:
        return (op, ch[0], e[2])
    if op in UNARY:
        return (op, ch[0])
    if op in BINARY:
        return (op, ch[0], ch[1])
    if op in TS2:
        return (op, ch[0], ch[1], e[3])
    raise ValueError(e)


def walk(e, prefix=()):
    """[(path, subtree), ...]；path 是 0/1 下标元组。"""
    out = [(prefix, e)]
    for i, c in enumerate(_children(e)):
        out.extend(walk(c, prefix + (i,)))
    return out


def size(e):
    return len(walk(e))


def put(e, path, new):
    if not path:
        return new
    ch = list(_children(e))
    i = path[0]
    ch[i] = put(ch[i], path[1:], new)
    return _rebuild(e, ch)


def to_str(e):
    op = e[0]
    if op in TERMINALS:
        return op
    if op in UNARY:
        return f"{op}({to_str(e[1])})"
    if op in TS1:
        return f"{op}({to_str(e[1])},{e[2]})"
    if op in BINARY:
        return f"{op}({to_str(e[1])},{to_str(e[2])})"
    if op in TS2:
        return f"corr({to_str(e[1])},{to_str(e[2])},{e[3]})"
    raise ValueError(e)


def random_expr(rng, depth=0, max_depth=MAX_DEPTH):
    if depth >= max_depth or (depth > 0 and rng.random() < 0.25):
        return (str(rng.choice(TERMINALS)),)
    r = rng.random()
    if r < 0.30:
        return (str(rng.choice(UNARY)), random_expr(rng, depth + 1, max_depth))
    if r < 0.55:
        return (str(rng.choice(TS1)), random_expr(rng, depth + 1, max_depth), int(rng.choice(WINDOWS)))
    if r < 0.90:
        return (str(rng.choice(BINARY)), random_expr(rng, depth + 1, max_depth),
                random_expr(rng, depth + 1, max_depth))
    return ("corr", random_expr(rng, depth + 1, max_depth),
            random_expr(rng, depth + 1, max_depth), int(rng.choice(WINDOWS)))


def rand_node_limited(rng):
    """生成不超过 MAX_NODES 的树（过大就重抽）。"""
    for _ in range(50):
        e = random_expr(rng)
        if size(e) <= MAX_NODES:
            return e
    return (str(rng.choice(TERMINALS)),)


# ---------------------------------------------------------------- 算子实现
# 全部 T×N：行=时间、列=股票。时间维度算子只看 t 及之前。

def _cs_rank(x):
    """截面分位（每行独立，NaN 保持 NaN），输出 (0,1)。"""
    finite = np.isfinite(x)
    n = finite.sum(axis=1)
    filled = np.where(finite, x, np.inf)
    order = np.argsort(filled, axis=1, kind="stable")
    r = np.empty(x.shape, dtype=np.float32)
    np.put_along_axis(r, order, np.arange(x.shape[1], dtype=np.float32)[None, :], axis=1)
    r = (r + 0.5) / np.maximum(n, 1)[:, None]
    r[~finite] = np.nan
    return r


def _cs_z(x):
    finite = np.isfinite(x)
    n = finite.sum(axis=1)
    xf = np.where(finite, x, 0.0).astype(np.float64)
    mu = xf.sum(axis=1) / np.maximum(n, 1)
    d = np.where(finite, x - mu[:, None], 0.0)
    sd = np.sqrt((d * d).sum(axis=1) / np.maximum(n - 1, 1))
    out = np.where(finite, d / np.maximum(sd, 1e-12)[:, None], np.nan)
    out[sd <= 0] = np.nan
    return out.astype(np.float32)


def _cum0(x):
    z = np.zeros((1, x.shape[1]), dtype=np.float64)
    return np.concatenate([z, np.cumsum(x, axis=0, dtype=np.float64)], axis=0)


def _win_sum_cnt(x, w):
    """窗口 [t-w+1, t] 的和与有效计数（NaN 不计入和）。"""
    xf = np.where(np.isfinite(x), x, 0.0).astype(np.float64)
    m = np.isfinite(x).astype(np.float64)
    cs, cm = _cum0(xf), _cum0(m)
    s = np.full(x.shape, np.nan, dtype=np.float64)
    c = np.zeros(x.shape, dtype=np.float64)
    s[w - 1:] = cs[w:] - cs[:-w]
    c[w - 1:] = cm[w:] - cm[:-w]
    return s, c


def _min_periods(w):
    """窗口内最少有效值：w<=5 要求全满，长窗允许 20% 缺失（停牌日）。"""
    return w if w <= 5 else max(2, int(math.ceil(w * 0.8)))


def _ts_mean(x, w):
    s, c = _win_sum_cnt(x, w)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = s / c
    out[c < _min_periods(w)] = np.nan
    return out.astype(np.float32)


def _ts_sum(x, w):
    s, c = _win_sum_cnt(x, w)
    out = np.where(c >= _min_periods(w), s, np.nan)
    return out.astype(np.float32)


def _ts_std(x, w):
    s, c = _win_sum_cnt(x, w)
    q = np.where(np.isfinite(x), x, 0.0).astype(np.float64) ** 2
    cq = _cum0(q)
    ss = np.full(x.shape, np.nan, dtype=np.float64)
    ss[w - 1:] = cq[w:] - cq[:-w]
    with np.errstate(invalid="ignore", divide="ignore"):
        var = ss / c - (s / c) ** 2
    out = np.sqrt(np.clip(var, 0.0, None))
    out[c < _min_periods(w)] = np.nan
    return out.astype(np.float32)


def _shift(x, w):
    out = np.full(x.shape, np.nan, dtype=np.float32)
    out[w:] = x[:-w]
    return out


def _ts_delta(x, w):
    return _safe(x - _shift(x, w))


def _ts_pct(x, w):
    prev = _shift(x, w)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = x / prev - 1.0
    out[np.abs(prev) < 1e-12] = np.nan
    return _safe(out)


def _ts_minmax(x, w, is_min):
    if w <= 1:
        return x.copy()
    cnt = _win_sum_cnt(x, w)[1]
    fill = np.inf if is_min else -np.inf
    xf = np.where(np.isfinite(x), x, fill).astype(np.float32)
    out = np.full(x.shape, np.nan, dtype=np.float32)
    win = np.lib.stride_tricks.sliding_window_view(xf, w, axis=0)   # 视图，不复制
    step = max(1, int(2.0e7 // max(1, x.shape[1] * w)))
    for lo in range(0, win.shape[0], step):
        hi = min(lo + step, win.shape[0])
        blk = win[lo:hi]
        out[lo + w - 1:hi + w - 1] = blk.min(axis=-1) if is_min else blk.max(axis=-1)
    out[cnt < _min_periods(w)] = np.nan
    return out


def _ts_rank(x, w):
    """当前值在过去 w 期中的分位（(小于它的个数)/(有效数-1)）。"""
    if w <= 1:
        return np.full(x.shape, 0.5, dtype=np.float32)
    out = np.full(x.shape, np.nan, dtype=np.float32)
    win = np.lib.stride_tricks.sliding_window_view(x, w, axis=0)
    step = max(1, int(1.0e7 // max(1, x.shape[1] * w)))
    for lo in range(0, win.shape[0], step):
        hi = min(lo + step, win.shape[0])
        blk = win[lo:hi]
        cur = x[lo + w - 1:hi + w - 1][:, :, None]
        valid = np.isfinite(blk)
        less = np.where(valid, blk < cur, False).sum(axis=-1)
        cnt = valid.sum(axis=-1)
        with np.errstate(invalid="ignore", divide="ignore"):
            v = less / np.maximum(cnt - 1, 1)
        v[cnt < _min_periods(w)] = np.nan
        out[lo + w - 1:hi + w - 1] = v
    return out


def _ts_corr(x, y, w):
    """滚动 Pearson（只在 x、y 同时有效的样本上算）。"""
    good = (np.isfinite(x) & np.isfinite(y)).astype(np.float64)
    xf = np.where(good > 0, x, 0.0).astype(np.float64)
    yf = np.where(good > 0, y, 0.0).astype(np.float64)
    arrs = [_cum0(v) for v in (xf, yf, xf * xf, yf * yf, xf * yf, good)]

    def win(c):
        o = np.full(x.shape, np.nan)
        o[w - 1:] = c[w:] - c[:-w]
        return o

    sx, sy, sxx, syy, sxy, n = (win(c) for c in arrs)
    with np.errstate(invalid="ignore", divide="ignore"):
        mx, my = sx / n, sy / n
        num = sxy / n - mx * my
        vx = sxx / n - mx ** 2
        vy = syy / n - my ** 2
        out = num / np.sqrt(np.clip(vx, 0, None) * np.clip(vy, 0, None))
    out[n < _min_periods(w)] = np.nan
    return np.clip(_safe(out), -1.0, 1.0)


def _safe(x):
    out = np.asarray(x, dtype=np.float32)
    out[~np.isfinite(out)] = np.nan
    return out


def evaluate(e, fields, cache=None):
    """表达式 → T×N 因子矩阵；同一表达式内的子表达式用 cache 复用。"""
    if cache is None:
        cache = {}
    if e in cache:
        return cache[e]
    op = e[0]
    if op in TERMINALS:
        v = fields[op]
    elif op == "rank":
        v = _cs_rank(evaluate(e[1], fields, cache))
    elif op == "zscore":
        v = _cs_z(evaluate(e[1], fields, cache))
    elif op == "neg":
        v = _safe(-evaluate(e[1], fields, cache))
    elif op == "log":
        x = evaluate(e[1], fields, cache)
        with np.errstate(invalid="ignore", divide="ignore"):
            v = _safe(np.where(x > 0, np.log(x), np.nan))
    elif op == "abs":
        v = _safe(np.abs(evaluate(e[1], fields, cache)))
    elif op == "add":
        v = _safe(evaluate(e[1], fields, cache) + evaluate(e[2], fields, cache))
    elif op == "sub":
        v = _safe(evaluate(e[1], fields, cache) - evaluate(e[2], fields, cache))
    elif op == "mul":
        v = _safe(evaluate(e[1], fields, cache) * evaluate(e[2], fields, cache))
    elif op == "div":
        a, b = evaluate(e[1], fields, cache), evaluate(e[2], fields, cache)
        with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
            v = _safe(np.where(np.abs(b) > 1e-9, a / b, np.nan))
    elif op == "ts_mean":
        v = _ts_mean(evaluate(e[1], fields, cache), e[2])
    elif op == "ts_std":
        v = _ts_std(evaluate(e[1], fields, cache), e[2])
    elif op == "ts_sum":
        v = _ts_sum(evaluate(e[1], fields, cache), e[2])
    elif op == "delta":
        v = _ts_delta(evaluate(e[1], fields, cache), e[2])
    elif op == "pct":
        v = _ts_pct(evaluate(e[1], fields, cache), e[2])
    elif op == "ts_rank":
        v = _ts_rank(evaluate(e[1], fields, cache), e[2])
    elif op == "ts_min":
        v = _ts_minmax(evaluate(e[1], fields, cache), e[2], True)
    elif op == "ts_max":
        v = _ts_minmax(evaluate(e[1], fields, cache), e[2], False)
    elif op == "corr":
        v = _ts_corr(evaluate(e[1], fields, cache), evaluate(e[2], fields, cache), e[3])
    else:
        raise ValueError(f"未知算子 {op}")
    cache[e] = v
    return v


# ---------------------------------------------------------------- 截面 IC

def _masked_rank(a, valid):
    filled = np.where(valid, a, np.inf).astype(np.float64)
    order = np.argsort(filled, axis=1, kind="stable")
    r = np.empty(a.shape, dtype=np.float64)
    np.put_along_axis(r, order, np.arange(a.shape[1], dtype=np.float64)[None, :], axis=1)
    r[~valid] = np.nan
    return r


def _rows_corr(A, B, valid, cnt):
    ar = _masked_rank(A, valid)
    br = _masked_rank(B, valid)
    with np.errstate(invalid="ignore"):
        ma = np.nansum(ar, axis=1) / cnt
        mb = np.nansum(br, axis=1) / cnt
    da = np.where(valid, ar - ma[:, None], 0.0)
    db = np.where(valid, br - mb[:, None], 0.0)
    num = (da * db).sum(axis=1)
    den = np.sqrt((da * da).sum(axis=1) * (db * db).sum(axis=1))
    out = np.full(len(num), np.nan)
    ok = den > 0
    out[ok] = num[ok] / den[ok]
    return out


def ic_rows(F, fwd, days=None, chunk=256):
    """逐截面 rank IC 序列（NaN 表示该截面样本不足）。"""
    X = F if days is None else F[days]
    Y = fwd if days is None else fwd[days]
    out = np.full(len(X), np.nan)
    for lo in range(0, len(X), chunk):
        hi = min(lo + chunk, len(X))
        A, B = X[lo:hi], Y[lo:hi]
        valid = np.isfinite(A) & np.isfinite(B)
        cnt = valid.sum(axis=1)
        keep = cnt >= MIN_CS
        if not keep.any():
            continue
        res = _rows_corr(A[keep], B[keep], valid[keep], cnt[keep])
        out[lo:hi][keep] = res
    return out


def mean_ic(F, fwd, days):
    s = ic_rows(F, fwd, days)
    ok = np.isfinite(s)
    if ok.sum() < MIN_DAYS:
        return None
    return float(np.mean(s[ok]))


def rank_corr(F1, F2, days):
    """两个因子在 days 上的平均截面 rank 相关（防重复）。"""
    A, B = F1[days], F2[days]
    valid = np.isfinite(A) & np.isfinite(B)
    cnt = valid.sum(axis=1)
    keep = cnt >= MIN_CS
    if keep.sum() < MIN_DAYS:
        return 0.0
    r = _rows_corr(A[keep], B[keep], valid[keep], cnt[keep])
    ok = np.isfinite(r)
    return float(np.mean(r[ok])) if ok.any() else 0.0


# GP 工作进程共享的全局状态（fork 前设好，子进程只读）
G = {}


def coverage_median(F, days, pool_cnt, ac):
    """B1：训练段每个截面「因子有效值数 / 全池有效股票数」的**中位数**。

    分子只数「因子有效且当日有价」的股票：财务类终端会被 `_pit` 向后填充到退市之后，
    若不与 `close` 取交，覆盖率会算出 >100% 的假数（第一版 dry 就踩到了）。
    """
    cnt = (np.isfinite(F) & np.isfinite(ac)).sum(axis=1).astype(np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        cov = cnt[days] / np.maximum(pool_cnt[days], 1)
    good = cnt[days] > 0
    if good.sum() < MIN_DAYS:
        return 0.0
    return float(np.median(cov[good]))


def turnover_fast(F, me_idx, n):
    """训练段月度 top-n 名册的平均替换率（月轴预先算好，口径同 `monthly_turnover`）。"""
    prev, reps = None, []
    for S in me_idx:
        score = F[S].astype(np.float64)
        idx = np.flatnonzero(_elig(G["pa"], S, score))
        if idx.size < n:
            continue
        cols = set(idx[np.argsort(-score[idx], kind="stable")][:n].tolist())
        if prev is not None:
            reps.append(len(cols - prev) / len(cols))
        prev = cols
    return float(np.mean(reps)) if reps else None


def _fitness_chunk(exprs):
    """单个表达式 → {fit, ic, turnover, coverage}；覆盖率不足 / 无效 → None。"""
    out = []
    days, pool, ac = G["train_days"], G["pool_cnt"], G["pa"]["AC"]
    for e in exprs:
        try:
            F = evaluate(e, G["fields"])
            cov = coverage_median(F, days, pool, ac)
            if cov < G["min_coverage"]:      # B1：覆盖率前置，退化表达式直接淘汰
                out.append(None)
                continue
            ic = mean_ic(F, G["fwd"], days)
            if ic is None:
                out.append(None)
                continue
            to = turnover_fast(F, G["train_me"], G["n_pos"])
            # B3：适应度 = 训练段 rank IC − λ × 训练段月度换手
            out.append({"ic": ic, "turnover": to, "coverage": cov,
                        "fit": ic - G["lam"] * (to or 0.0)})
        except (ValueError, MemoryError):
            out.append(None)
    return out


# ---------------------------------------------------------------- 面板

def build_fields(start=PANEL_START, end=None):
    """返回 (fields, cal, codes, pa)。pa 持有回测要用的原始面板数组。"""
    pool = load_pool()
    fin = load_fin()
    listing = load_listing()
    if listing is None:
        raise SystemExit("缺 data/listing.json（上市/退市日表，见 BRIEF47）；资格口径依赖它")
    start = pd.Timestamp(start)
    end = pd.Timestamp(end) if end else max(df["date"].max() for df in pool.values())
    cal = pd.DatetimeIndex(sorted({d for df in pool.values() for d in df["date"] if start <= d <= end}))
    codes, OP, AC, AH, AL, AMT, VOL, TURN, PRE, PCT, RAW, MC, ST, TS, AGE, AGED, OUT, LIMUP, LIMDN = _panel(
        pool, cal, "open", listing, "day")
    del pool, AGE
    F = {name: _pit(codes, fin, cal, name) for name in
         ("bps", "roe", "gm", "nm", "yoy_rev", "yoy_np", "np_ttm", "rev_ttm")}
    del fin
    with np.errstate(invalid="ignore", divide="ignore"):
        fields = {
            "open": OP, "high": AH, "low": AL, "close": AC,
            "volume": VOL, "amount": AMT, "turn": TURN,
            "vwap": _safe(AMT / VOL), "preclose": PRE, "pctChg": PCT,
            "pb": _safe(-RAW.astype(np.float64) / F["bps"].astype(np.float64)),
            "roe": F["roe"], "gm": F["gm"], "nm": F["nm"],
            "yoy_rev": F["yoy_rev"], "yoy_np": F["yoy_np"],
        }
    pa = {"AC": AC, "OP": OP, "RAW": RAW, "MC": MC, "ST": ST, "TS": TS, "AGED": AGED, "OUT": OUT,
          "LIMUP": LIMUP, "LIMDN": LIMDN}
    return fields, cal, codes, pa


def known_factors(fields, pa):
    """B2 的已知暴露：size/pb/turn/vol60/mom120（方向统一为「分数越高越好」）。

    size = −流通市值（与小市值因子同向）；vol60 = ts_std(pctChg,60)（与 factor.py 的 rolling(60).std()
    同量级，`min_periods` 略严：本工具要求 ceil(0.8w)=48，factor.py 是 40）；mom120 = pct(close,120)。
    只用于**相关性与中性化**（rank 口径），不直接影响回测口径。
    """
    return {
        "size": _safe(-pa["MC"].astype(np.float64)),
        "pb": fields["pb"],
        "turn": fields["turn"],
        "vol60": _ts_std(fields["pctChg"], 60),
        "mom120": _ts_pct(fields["close"], 120),
    }


def rank_design(fields, pa):
    """中性化回归子的截面 rank：size / pb / turn（顺序与 NEUTRALIZE 一致）。"""
    return np.stack([_cs_rank(known_factors(fields, pa)[k]) for k in NEUTRALIZE], axis=2)


def residualize(F, design, chunk=256):
    """B2：每截面把 rank(F) 对 [1, rank(size), rank(pb), rank(turn)] 做 OLS，返回残差。

    只在该截面「因子与三个回归子都有效」的股票上拟合，残差也只写回这些位置。
    残差因子再参与 top-n 选股与 IC，因此它**不含** size/pb/turn 的一阶线性暴露。
    """
    R = np.full(F.shape, np.nan, dtype=np.float32)
    rk = _cs_rank(F)
    for lo in range(0, F.shape[0], chunk):
        hi = min(lo + chunk, F.shape[0])
        y = rk[lo:hi].astype(np.float64)
        X3 = design[lo:hi].astype(np.float64)
        valid = np.isfinite(y) & np.isfinite(X3).all(axis=2)
        for i in range(hi - lo):
            m = valid[i]
            if m.sum() < MIN_CS:
                continue
            A = np.column_stack([np.ones(m.sum()), X3[i][m]])
            beta, *_ = np.linalg.lstsq(A, y[i][m], rcond=None)
            R[lo + i, m] = (y[i][m] - A @ beta).astype(np.float32)
    return R


# ---------------------------------------------------------------- GP 主循环

def _fit(v):
    """memo 里的适应度（None → −inf，进不了精英也进不了候选）。"""
    return v["fit"] if v else -np.inf


def run_gp(fields, fwd, train_days, pop, gens, seed, jobs, elite=5, log=print):
    rng = np.random.default_rng(seed)
    memo = {}           # 表达式字符串 → {fit, ic, turnover, coverage}（None=无效）；跳代复用
    exprs = {}          # 表达式字符串 → 表达式对象
    population = [rand_node_limited(rng) for _ in range(pop)]
    best = (-np.inf, None, None)

    def evaluate_batch(items):
        todo, keys = [], []
        for e in items:
            k = to_str(e)
            if k in memo:
                continue
            memo[k] = None
            exprs[k] = e
            todo.append(e)
            keys.append(k)
        if not todo:
            return
        if jobs > 1:
            from multiprocessing import get_context
            n = min(jobs, len(todo))
            bounds = np.linspace(0, len(todo), n + 1).astype(int)
            chunks = [todo[bounds[i]:bounds[i + 1]] for i in range(n)]
            with get_context("fork").Pool(n) as pool:
                res = pool.map(_fitness_chunk, chunks)
            flat = [v for part in res for v in part]
        else:
            flat = _fitness_chunk(todo)
        for k, v in zip(keys, flat):
            memo[k] = v

    for gen in range(gens):
        t0 = time.time()
        evaluate_batch(population)
        scored = sorted(((memo[to_str(e)], to_str(e), e) for e in population),
                        key=lambda x: -_fit(x[0]))
        gen_best = scored[0]
        if _fit(gen_best[0]) > best[0]:
            best = (_fit(gen_best[0]), gen_best[1], gen_best[2])
        fit_s = f"{_fit(gen_best[0]):+.4f}" if gen_best[0] else "无效"
        ic_s = f"{gen_best[0]['ic']:+.4f}" if gen_best[0] else "—"
        to = gen_best[0]["turnover"] if gen_best[0] else None
        to_s = f"{to:.3f}" if to is not None else "—"
        log(f"  gen {gen + 1:2d}/{gens}  最佳适应度={fit_s}（IC={ic_s} 换手={to_s}）"
            f"  不同表达式={len(memo)}  {time.time() - t0:.0f}s\n           {gen_best[1]}")
        if gen == gens - 1:
            break
        nxt = [e for _, _, e in scored[:elite]]

        def tour():
            cand = [scored[int(rng.integers(len(scored)))] for _ in range(3)]
            cand = [c for c in cand if c[0] is not None] or cand
            return max(cand, key=lambda x: _fit(x[0]))[2]

        while len(nxt) < pop:
            p1 = tour()
            nodes = walk(p1)
            if rng.random() < 0.7:
                p2 = tour()
                child = put(p1, nodes[int(rng.integers(len(nodes)))][0],
                            walk(p2)[int(rng.integers(size(p2)))][1])
            else:
                child = put(p1, nodes[int(rng.integers(len(nodes)))][0], random_expr(rng, depth=2))
            nxt.append(child if size(child) <= MAX_NODES else rand_node_limited(rng))
        population = nxt
    return best, memo, exprs


# ---------------------------------------------------------------- 回测/评估

def month_ends(cal, start=None, end=None):
    me = pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values
    idx = [int(np.flatnonzero(cal == pd.Timestamp(x))[0]) for x in me]
    if start:
        idx = [i for i in idx if cal[i] >= pd.Timestamp(start)]
    if end:
        idx = [i for i in idx if cal[i] <= pd.Timestamp(end)]
    return idx


def _elig(pa, S, score, age_min=365):
    return (np.isfinite(pa["RAW"][S]) & np.isfinite(score) & (pa["ST"][S] == 0)
            & (pa["TS"][S] == 1) & (pa["RAW"][S] >= 1.0)
            & (pa["AGED"][S] >= age_min) & (pa["OUT"][S] == 0))


def daily_nav(F, cal, pa, n=50, cost=True, start=None, end=None, age_min=365,
              limit=True, trend=0, want_bench=False):
    """月度调仓、等权 top-n、开盘价成交的组合净值（BRIEF49 §B4）。

    成交建模**直接复用主引擎** `qvcore.trading`（与 `factor.py` 同一套函数）：

    - `limit=True`：买入日一字涨停（`LIMUP`，来自 `factor._panel` 的 `limit_flags_open`）
      剔除该票、不补位；卖出日跌停用 `sell_plan` 顺延最多 5 个交易日；
      持仓期内永久无行情（退市）按最后一个有价日收盘清仓。
    - `limit=False`：BRIEF48 的简化口径（不建模涨跌停/退市），只用于量化建模差异。
    - `trend=w`：基准（同池等权）净值低于其 w 日均线时，该期权重 = 0（对齐 `factor.py risk=trend`
      的方向；`factor.py` 逐日判定，本工具在调仓日判定）。
    - 持仓路径统一走 `path_with_sales`：`limit=False` 时 `sx` 全等于卖出日，
      与旧口径逐位一致，差异只来自成交建模本身。

    返回 `(nav, bench)`；`want_bench=False` 时 bench 为 None。
    """
    AC, OP = pa["AC"], pa["OP"]
    LIMUP, LIMDN = pa["LIMUP"], pa["LIMDN"]
    T = len(cal)
    want_bench = bool(want_bench or trend)
    me_all = month_ends(cal, None, end)
    me = me_all
    if start:                                # 首个信号月取 start 之前最近的那个月末，
        k0 = next((i for i, j in enumerate(me_all) if cal[j] >= pd.Timestamp(start)), len(me_all))
        me = me_all[max(k0 - 1, 0):]         # 这样样本外从 start 后第一个交易日就开始有仓位
    if len(me) < 3:
        return pd.Series(dtype=float), None
    nav, bench = 1.0, 1.0
    nav_pts = [(cal[me[0]], 1.0)]
    bench_pts = [(cal[me[0]], 1.0)]
    prev, w_prev = [], 0.0
    for k in range(len(me) - 1):
        S, b = me[k], me[k] + 1
        if b >= T:
            break
        nxt = me[k + 1] + 1
        partial = nxt >= T
        x = T - 1 if partial else nxt
        score = F[S].astype(np.float64)
        idx = np.flatnonzero(_elig(pa, S, score, age_min))
        if idx.size < n:
            continue

        if want_bench:                       # 基准 = 同池等权（factor.py 的 bench 口径）
            eb = OP[b, idx].astype(np.float64)
            bok = np.isfinite(eb) & (eb > 0)
            ib, entb = idx[bok], eb[bok]
            if len(ib):
                exb = (AC[x, ib] if partial else OP[x, ib]).astype(np.float64)
                badb = ~np.isfinite(exb)
                if badb.any():
                    exb[badb] = AC[x, ib[badb]].astype(np.float64)
                badb = ~np.isfinite(exb)
                if badb.any():
                    exb[badb] = entb[badb]
                with np.errstate(invalid="ignore", divide="ignore"):
                    vb = np.nanmean(AC[b:x + 1][:, ib].astype(np.float64) / entb[None, :], axis=1)
                for i, t in enumerate(range(b, x + 1)):
                    if np.isfinite(vb[i]):
                        bench_pts.append((cal[t], bench * float(vb[i])))
                bench *= 1 + float(np.mean(exb / entb - 1))
                bench_pts[-1] = (cal[x], bench)

        w = 1.0
        if trend:                            # 组合层趋势：基准 vs w 日均线
            bh = pd.Series(dict(bench_pts))
            bh = bh[~bh.index.duplicated(keep="last")].reindex(cal[:S + 1]).ffill()
            ma = bh.rolling(int(trend), min_periods=int(trend)).mean()
            if np.isfinite(ma.iloc[-1]) and bh.iloc[-1] < ma.iloc[-1]:
                w = 0.0

        cols = idx[np.argsort(-score[idx], kind="stable")][:n]
        entry = OP[b, cols].astype(np.float64)
        good = np.isfinite(entry) & (entry > 0)
        cols, entry = cols[good], entry[good]
        if limit and len(cols):              # 一字涨停买不进 → 剔除，不补位
            keep = LIMUP[b, cols] != 1
            cols, entry = cols[keep], entry[keep]
        if not len(cols):
            continue
        px0 = (AC[x, cols] if partial else OP[x, cols]).astype(np.float64)
        bad = ~np.isfinite(px0)
        if bad.any():
            px0[bad] = AC[x, cols[bad]].astype(np.float64)
        bad = ~np.isfinite(px0)
        if bad.any():
            px0[bad] = entry[bad]
        if limit:
            sx, exitp, _ = sell_plan(AC, LIMDN, x, cols, px0, T - 1)
            for i, c in enumerate(cols):     # 退市：最后有价日按收盘清仓
                have = np.flatnonzero(np.isfinite(AC[b:, int(c)]))
                if not len(have):
                    continue
                last = b + int(have[-1])
                if last < x:
                    sx[i] = last
                    exitp[i] = float(AC[last, int(c)])
        else:
            sx = np.full(len(cols), x, dtype=np.int64)
            exitp = px0
        t_sell = int(max(x, int(sx.max())))

        vp = path_with_sales(AC, b, t_sell, cols, entry, sx, exitp)
        prev_v = 1.0
        for i, t in enumerate(range(b, t_sell + 1)):
            v = float(vp[i])
            if np.isfinite(v):
                if prev_v > 0 and v > 0 and w > 0:
                    nav *= 1 + w * (v / prev_v - 1.0)
                nav_pts.append((cal[t], nav))
                prev_v = v
        replaced = 1.0 if not prev else len(set(cols.tolist()) - set(prev)) / len(cols)
        cost_w = max(w, w_prev) if k > 0 else w
        if cost:
            c = period_cost(replaced, cal[t_sell], first=(k == 0), capital=0, n_pos=n)
            if cost_w > 0:
                nav *= 1 - cost_w * c
        nav_pts[-1] = (cal[t_sell], nav)
        prev, w_prev = cols.tolist(), w

    def _trim(sr):
        """裁到 [start, end] 并归一到首点 = 1（首个信号月末只用来定仓位，不算进样本外）。"""
        sr = sr[~sr.index.duplicated(keep="last")]
        if start:
            sr = sr[sr.index >= pd.Timestamp(start)]
            if len(sr):
                sr = sr / float(sr.iloc[0])
        return sr

    s = _trim(pd.Series(dict(nav_pts)))
    bs = _trim(pd.Series(dict(bench_pts))) if want_bench else None
    return s, bs


def monthly_turnover(F, cal, pa, n=50, start=None, end=None):
    """月度 top-n 名册的平均替换率（近似换手，未计涨跌停）。

    **本函数是参考实现**（可读性优先）：适应度里的换手用 `turnover_fast`（同一口径，月轴预先算好），
    报告里要核对时用这个版本复算。
    """
    prev, reps = None, []
    for S in month_ends(cal, start, end):
        score = F[S].astype(np.float64)
        idx = np.flatnonzero(_elig(pa, S, score))
        if idx.size < n:
            continue
        cols = set(idx[np.argsort(-score[idx], kind="stable")][:n].tolist())
        if prev is not None:
            reps.append(len(cols - prev) / len(cols))
        prev = cols
    return float(np.mean(reps)) if reps else None


def combo(F1, F2, w1):
    """两个因子的 rank 加权组合（两边都有效才给分）。"""
    return _safe(w1 * _cs_rank(F1) + (1.0 - w1) * _cs_rank(F2))


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="GP 因子挖掘 v2（覆盖率前置 + 已知暴露中性化 + 换手惩罚）")
    ap.add_argument("--pop", type=int, default=20, help="种群大小（默认 20，BRIEF49 预注册）")
    ap.add_argument("--gens", type=int, default=5, help="代数（默认 5，pop×gens=搜索槽位）")
    ap.add_argument("--max-n", type=int, default=100,
                    help="搜索预算 N 上限；pop×gens 超过它直接退出（BRIEF49 §A）")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--dry", action="store_true", help="只跑 1 代（预算照抄，提前停；不能当结论）")
    ap.add_argument("--lam", type=float, default=0.01,
                    help="换手惩罚系数：适应度 = rankIC − lam×月度换手（默认 0.01，写死）")
    ap.add_argument("--lam-report", default="0,0.01,0.02",
                    help="λ 敏感性报告的取值（只用 --lam 选优，其余同批表达式重排序）")
    ap.add_argument("--min-coverage", type=float, default=0.5,
                    help="训练段各截面有效值占全池比例的中位数下限（默认 0.5，前置淘汰）")
    ap.add_argument("--known-corr", type=float, default=0.7,
                    help="与 size/pb/turn/vol60/mom120 的 |rank corr| 淘汰阈值（默认 0.7）")
    ap.add_argument("--dedupe", type=float, default=0.7, help="与已入选因子 rank 相关的淘汰阈值")
    ap.add_argument("--engine", choices=("limit", "simple"), default="limit",
                    help="成交建模：limit=复用 qvcore.trading 的涨跌停/退市（默认），simple=旧简化口径")
    ap.add_argument("--trend", type=int, default=200,
                    help="size+trend 基线的基准均线长度，0=不加趋势（默认 200）")
    ap.add_argument("--top", type=int, default=40, help="候选池里取前 N 个做去重/验证")
    ap.add_argument("--keep", type=int, default=25, help="去重后最多保留几个候选（PBO 列数）")
    ap.add_argument("--n", type=int, default=50, help="组合持仓数")
    ap.add_argument("--ic-step", type=int, default=5, help="训练段每几步取一个截面算 IC")
    ap.add_argument("--panel-start", default=PANEL_START)
    ap.add_argument("--out", default=None, help="输出目录（默认 runs/mine2_<时间戳>）")
    a = ap.parse_args(argv)

    if a.pop * a.gens > a.max_n:
        sys.exit(f"预算超限：pop×gens = {a.pop}×{a.gens} = {a.pop * a.gens} > max-n={a.max_n}。"
                 f"BRIEF49 §A 的算术不允许这个搜索规模；确需超预算请显式调大 --max-n 并改 BRIEF。")

    gens = 1 if a.dry else a.gens
    limit = a.engine == "limit"
    out = Path(a.out) if a.out else RUNS / f"mine2_{time.strftime('%Y%m%d-%H%M')}"
    out.mkdir(parents=True, exist_ok=True)
    t_start = time.time()

    print(f"[1/5] 建面板 + 已知暴露（{a.panel_start} 起，v6 缓存，引擎={a.engine}）…")
    fields, cal, codes, pa = build_fields(a.panel_start)
    T, N = len(cal), len(codes)
    known = known_factors(fields, pa)
    design = rank_design(fields, pa)
    pool_cnt = np.isfinite(pa["AC"]).sum(axis=1).astype(np.float64)
    # 预测目标：t 日收盘后出信号 → t+1 开盘买 → t+2 开盘卖的 1 日收益。
    # 不用 close-to-close：那会把 t→t+1 的隔夜跳空算进标签，而隔夜跳空在我们下单之前就发生了。
    fwd = np.full_like(pa["AC"], np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        fwd[:-2] = pa["OP"][2:] / pa["OP"][1:-1] - 1.0
    fwd = _safe(fwd)

    def idx_at(s, side="left"):
        """日期 → 交易日下标；非交易日自动落到下一个（left）/上一个（right-1）交易日。"""
        arr = cal.values.astype("datetime64[D]")
        d = np.datetime64(pd.Timestamp(s).date())
        i = int(np.searchsorted(arr, d, side=side))
        return min(max(i if side == "left" else i - 1, 0), T - 1)

    tr = (idx_at(TRAIN[0]), idx_at(TRAIN[1], "right"))
    va = (idx_at(VALID[0]), idx_at(VALID[1], "right"))
    te = (idx_at(TEST[0]), idx_at(TEST[1], "right"))
    splits_real = {"train": [str(cal[tr[0]].date()), str(cal[tr[1]].date())],
                   "valid": [str(cal[va[0]].date()), str(cal[va[1]].date())],
                   "test": [str(cal[te[0]].date()), str(cal[te[1]].date())]}
    train_days = np.arange(tr[0], tr[1] + 1, a.ic_step)
    valid_days = np.arange(va[0], va[1] + 1, a.ic_step)
    test_days = np.arange(te[0], te[1] + 1, a.ic_step)
    train_me = month_ends(cal, TRAIN[0], TRAIN[1])
    print(f"      面板 T={T} N={N}  训练/验证/测试 = "
          f"{cal[tr[0]].date()}~{cal[tr[1]].date()} / {cal[va[0]].date()}~{cal[va[1]].date()} / "
          f"{cal[te[0]].date()}~{cal[te[1]].date()}")
    print(f"      训练段 IC 截面 = {len(train_days)}，调仓月 = {len(train_me)}；"
          f"覆盖率门槛 = {a.min_coverage:.0%}（中位数）；λ = {a.lam}")

    G.clear()
    G.update({"fields": fields, "fwd": fwd, "train_days": train_days, "pa": pa,
              "train_me": train_me, "n_pos": a.n, "lam": a.lam,
              "min_coverage": a.min_coverage, "pool_cnt": pool_cnt})

    print(f"[2/5] GP 搜索：population={a.pop} generations={gens}（声明 {a.gens}）seed={a.seed} jobs={a.jobs}")
    best, memo, exprs = run_gp(fields, fwd, train_days, a.pop, gens, a.seed, a.jobs)
    ok = {k: v for k, v in memo.items() if v}
    distinct = len(ok)
    print(f"      预算槽位={a.pop * gens}  不同表达式={len(memo)}  有效(过覆盖率)={distinct}"
          f"  用时 {(time.time() - t_start) / 60:.1f} 分钟")
    if distinct > a.max_n:
        print(f"      ⚠ 有效表达式 {distinct} > max-n={a.max_n}：DSR 的 N 照实记 {distinct}，"
              f"并写进 summary（预注册的 N≤100 未达成，如实记录）")

    print("[3/5] 去重（含 5 个已知暴露）+ 验证段原 IC / 残差 IC…")
    cands = sorted(ok.items(), key=lambda kv: -kv[1]["fit"])[: a.top]
    picked, rejected = [], {"known_exposure": 0, "picked_dup": 0, "no_valid_ic": 0}
    for expr_s, m in cands:
        e = exprs[expr_s]
        F = evaluate(e, fields)
        corr_known = {k: abs(rank_corr(F, known[k], train_days)) for k in KNOWN}
        kmax = max(corr_known.values())
        if kmax > a.known_corr:
            rejected["known_exposure"] += 1
            continue
        dup = max((abs(rank_corr(F, p["F"], train_days)) for p in picked), default=0.0)
        if dup > a.dedupe:
            rejected["picked_dup"] += 1
            continue
        R = residualize(F, design)
        vic_res = mean_ic(R, fwd, valid_days)
        if vic_res is None:
            rejected["no_valid_ic"] += 1
        picked.append({"expr": expr_s, "size": size(e), "F": F, "R": R,
                       "train_ic": m["ic"], "train_turnover": m["turnover"],
                       "coverage": m["coverage"], "fit": m["fit"],
                       "valid_ic_raw": mean_ic(F, fwd, valid_days), "valid_ic_res": vic_res,
                       "corr_known": corr_known, "corr_known_max": kmax,
                       "dup_with_picked": dup})
        if len(picked) >= a.keep:
            break
    print(f"      候选池 {len(picked)} 列（淘汰原因：已知暴露 {rejected['known_exposure']}、"
          f"已入选重复 {rejected['picked_dup']}、验证段无残差 IC {rejected['no_valid_ic']}）")
    if not picked:
        sys.exit("候选池为空（全部被覆盖率/已知暴露/去重淘汰），本次挖掘无结果（如实记录，不调阈值重跑）")

    usable = [p for p in picked if p["valid_ic_res"] is not None]
    if not usable:
        sys.exit("候选在验证段全部无残差 IC，本次挖掘无结果")
    final = max(usable, key=lambda p: p["valid_ic_res"])

    print("[4/5] 测试段（样本外，3 年）+ 同引擎基线 + 组合对照…")
    te_start, te_end = TEST[0], str(cal[te[1]].date())
    size_score = known["size"]

    def run_nav(score, start=te_start, end=te_end, trend=0, want_bench=False):
        nav, bench = daily_nav(score, cal, pa, n=a.n, cost=True, start=start, end=end,
                              limit=limit, trend=trend, want_bench=want_bench)
        return nav, (None if bench is None else bench)

    nav_res, _ = run_nav(final["R"])
    nav_raw, _ = run_nav(final["F"])
    nav_size, _ = run_nav(size_score)
    nav_sizetrend, bench_st = run_nav(size_score, trend=a.trend) if a.trend else (None, None)
    # E 组：50/50 与 IC 加权（权重只用训练/验证段，不碰测试段）
    w_ic = None
    if final["valid_ic_res"] is not None and final["valid_ic_res"] > 0:
        size_vic = mean_ic(size_score, fwd, valid_days)
        if size_vic is not None and size_vic > 0:
            w_ic = final["valid_ic_res"] / (final["valid_ic_res"] + size_vic)
    scores = {"A_gp_resid": final["R"], "B_size": size_score,
              "C_rank50": combo(final["R"], size_score, 0.5)}
    if w_ic is not None:
        scores["D_rank_ic_weight"] = combo(final["R"], size_score, w_ic)
    metrics_out, navs = {}, {}
    for name, sc in scores.items():
        nv, _ = run_nav(sc)
        navs[name] = nv
        metrics_out[name] = metrics(nv, "D")
    if nav_sizetrend is not None:
        navs["E_size_trend"] = nav_sizetrend
        metrics_out["E_size_trend"] = metrics(nav_sizetrend, "D")

    m_res = metrics_out["A_gp_resid"]
    m_raw = metrics(nav_raw, "D")
    m_size = metrics_out["B_size"]
    m_st = metrics_out.get("E_size_trend") or {}

    # ---- 六条门槛（BRIEF49 §D）
    def year_ret(m, y):
        return (m.get("by_year") or {}).get(int(y))

    def excess_pp(y):
        a_, b_ = year_ret(m_res, y), year_ret(m_size, y)
        if a_ is None or b_ is None:
            return None
        return round((a_ - b_) * 100, 2)

    gates = {}
    gates["1_coverage"] = {"value": round(final["coverage"], 4), "pass": final["coverage"] >= a.min_coverage}
    gates["2_excess_pp"] = {"value": round((m_res.get("cagr", 0) - m_size.get("cagr", 0)) * 100, 2),
                            "pass": (m_res.get("cagr", 0) - m_size.get("cagr", 0)) >= 0.05}
    gates["3_sharpe"] = {"value": m_res.get("sharpe"), "pass": (m_res.get("sharpe") or -9) > 1.0}
    gates["4_maxdd"] = {"value": m_res.get("maxdd"), "baseline": m_size.get("maxdd"),
                        "pass": (m_res.get("maxdd") or -9) > (m_size.get("maxdd") or 0)}
    gates["5_year_excess"] = {"2025": excess_pp("2025"), "2026": excess_pp("2026"),
                              "pass": all((excess_pp(y) or -1) > 0 for y in ("2025", "2026"))}

    # ---- PBO：候选池 ≥ 20 列才算数（BRIEF49 门槛 6）
    pbo_out = None
    cand_rets = {}
    for p in picked:
        if p["R"] is None:
            continue
        nv, _ = daily_nav(p["R"], cal, pa, n=a.n, cost=True, start=TRAIN[0], end=te_end, limit=limit)
        if len(nv) > 100:
            cand_rets[p["expr"]] = nv
    if len(cand_rets) >= 2:
        dfr = pd.DataFrame(cand_rets).sort_index()
        dfr = dfr.ffill().pct_change()
        dfr = dfr.dropna(how="any")
        if len(dfr) > 16 * 10:
            res = cscv(dfr.to_numpy(), s=16)
            pbo_out = {"pbo": round(res["pbo"], 4), "verdict": pbo_verdict(res["pbo"]),
                       "n_candidates": res["n"], "t": res["t"], "n_combos": res["n_combos"],
                       "sampling": res["sampling"], "logit_median": round(res["logit_median"], 4),
                       "metric": res["metric"], "min_cols_required": 20,
                       "meaningful": res["n"] >= 20,
                       "window": [str(dfr.index[0].date()), str(dfr.index[-1].date())]}
            dfr.to_csv(out / "candidates_nav.csv", index_label="date")
    gates["6_pbo"] = {"value": None if pbo_out is None else pbo_out["pbo"],
                      "n_candidates": None if pbo_out is None else pbo_out["n_candidates"],
                      "pass": bool(pbo_out and pbo_out["pbo"] <= 0.50 and pbo_out["n_candidates"] >= 20)}

    # ---- DSR：只记录（BRIEF49 §D：T=3/N=100 时最小可检测 SR=2.43，当门槛等于偷偷抬高门槛）
    dsr_out = None
    if m_res.get("sharpe") is not None and len(nav_res) > 30:
        r = nav_res.pct_change().dropna()
        _, _, skew, kurt = moments(r.to_numpy())
        sr_per = float(r.mean() / r.std(ddof=1))
        dsr, sr0 = deflated_sharpe(sr_per, max(distinct, 2), len(r), skew, kurt)
        dsr_out = {"dsr": round(dsr, 4), "verdict": dsr_verdict(dsr),
                   "sr0_ann": round(sr0 * math.sqrt(252), 4),
                   "sharpe_ann": round(sr_per * math.sqrt(252), 3),
                   "n_trials": distinct, "n_obs": len(r),
                   "role": "只记录、不作通过条件（BRIEF49 §D）"}

    # ---- λ 敏感性：同一批已评估表达式重排序（不重跑 GP，不改 N）
    lam_rows = []
    for lam in [float(x) for x in str(a.lam_report).split(",") if x.strip()]:
        ranked = sorted(ok.items(), key=lambda kv: -(kv[1]["ic"] - lam * (kv[1]["turnover"] or 0.0)))
        top_s, top_m = ranked[0]
        row = {"lam": lam, "top1": top_s, "top1_train_ic": round(top_m["ic"], 5),
               "top1_turnover": None if top_m["turnover"] is None else round(top_m["turnover"], 3),
               "top1_is_final": top_s == final["expr"],
               "spearman_vs_lam_primary": round(float(
                   pd.Series([kv[1]["ic"] - a.lam * (kv[1]["turnover"] or 0.0) for kv in ranked]).corr(
                       pd.Series([kv[1]["ic"] - lam * (kv[1]["turnover"] or 0.0) for kv in ranked]),
                       method="spearman")), 4)}
        if top_s != final["expr"]:
            Fe = evaluate(exprs[top_s], fields)
            Re = residualize(Fe, design)
            row["top1_valid_ic_res"] = None if mean_ic(Re, fwd, valid_days) is None else \
                round(mean_ic(Re, fwd, valid_days), 5)
            nv, _ = run_nav(Re)
            row["top1_test_sharpe"] = metrics(nv, "D").get("sharpe")
            row["note"] = "诊断用的额外样本外查看，不参与判决、不计入 DSR 的 N"
        lam_rows.append(row)

    # ---- 落盘
    rows = []
    for p in picked:
        tic_res = mean_ic(p["R"], fwd, test_days) if p["R"] is not None else None
        rows.append({
            "expr": p["expr"], "size": p["size"],
            "fitness": round(p["fit"], 5), "train_ic": round(p["train_ic"], 5),
            "train_turnover": None if p["train_turnover"] is None else round(p["train_turnover"], 3),
            "coverage_train_median": round(p["coverage"], 4),
            "valid_ic_raw": None if p["valid_ic_raw"] is None else round(p["valid_ic_raw"], 5),
            "valid_ic_res": None if p["valid_ic_res"] is None else round(p["valid_ic_res"], 5),
            "test_ic_res_full": None if tic_res is None else round(tic_res, 5),
            "corr_known": {k: round(v, 3) for k, v in p["corr_known"].items()},
            "max_rank_corr_with_picked": round(p["dup_with_picked"], 3),
        })
    gates["passed"] = sum(1 for k, v in gates.items() if isinstance(v, dict) and v.get("pass"))
    gates["n_gates"] = 6
    summary = {
        "tool": "alpha_mine", "version": "v2(BRIEF49)",
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "search_budget": {
            "population": a.pop, "generations_declared": a.gens, "generations_run": gens,
            "slots": a.pop * gens, "max_n": a.max_n,
            "distinct_expressions_evaluated": len(memo),
            "valid_expressions": distinct,
            "n_for_dsr": distinct,
            "dry": bool(a.dry),
            "budget_plan": "T=3 年、N=100 → 最小可检测年化 Sharpe=2.426（tools/budget_plan.py）",
        },
        "data": {"panel_start": a.panel_start, "panel_end": str(cal[-1].date()),
                 "T": T, "N": N, "cache": "daily_all_v6"},
        "splits": {"declared": {"train": list(TRAIN), "valid": list(VALID), "test": list(TEST)},
                   "actual": splits_real, "ic_step": a.ic_step},
        "fitness": f"train 段 rank IC − λ×月度换手（λ={a.lam}），覆盖率门槛 {a.min_coverage:.0%}（中位数）",
        "neutralization": {"regressors": list(NEUTRALIZE), "method": "每截面 rank(F) 对 [1,rank(size),rank(pb),rank(turn)] OLS 取残差",
                           "selection": "验证段残差 IC 最高者；测试段组合用残差因子"},
        "known_corr_gate": {"factors": list(KNOWN), "threshold": a.known_corr},
        "engine": {"mode": a.engine, "limit_model": bool(limit), "trend_ma": a.trend,
                   "reused": ["qvcore.trading.limit_flags_open(via factor._panel)",
                              "qvcore.trading.sell_plan", "qvcore.trading.path_with_sales",
                              "qvcore.core.period_cost"]},
        "operators": list(UNARY + TS1 + BINARY) + list(TS2),
        "windows": list(WINDOWS), "terminals": list(TERMINALS),
        "max_depth": MAX_DEPTH, "max_nodes": MAX_NODES, "dedupe_threshold": a.dedupe,
        "gp_best": ({"expr": best[1], "fitness": round(best[0], 5)} if best[1] else None),
        "rejected": rejected,
        "picked": rows,
        "final": {"expr": final["expr"], "train_ic": round(final["train_ic"], 5),
                  "valid_ic_raw": None if final["valid_ic_raw"] is None else round(final["valid_ic_raw"], 5),
                  "valid_ic_res": round(final["valid_ic_res"], 5),
                  "coverage_train_median": round(final["coverage"], 4),
                  "turnover_monthly": None if final["train_turnover"] is None else round(final["train_turnover"], 3),
                  "corr_known": {k: round(v, 3) for k, v in final["corr_known"].items()},
                  "n": a.n, "engine": a.engine},
        "test": {"window": [te_start, te_end],
                 "A_gp_resid": m_res, "A_raw_factor": m_raw,
                 "B_size": m_size, "E_size_trend": m_st or None,
                 "C_rank50": metrics_out.get("C_rank50"),
                 "D_rank_ic_weight": metrics_out.get("D_rank_ic_weight"),
                 "D_weight_gp": None if w_ic is None else round(w_ic, 3)},
        "gates": gates,
        "dsr": dsr_out,
        "pbo_candidates": pbo_out,
        "lam_sensitivity": lam_rows,
        "elapsed_min": round((time.time() - t_start) / 60, 1),
    }

    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "factors.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    ic = {"date": [str(d.date()) for d in cal]}
    for p in picked:
        ic[p["expr"]] = np.round(ic_rows(p["F"], fwd), 6)
        ic["resid::" + p["expr"]] = np.round(ic_rows(p["R"], fwd), 6) if p["R"] is not None else np.nan
    pd.DataFrame(ic).to_csv(out / "ic_series.csv", index=False)

    print(f"→ {out}")
    print(f"  最终因子（验证段残差 IC 选优）：{final['expr']}")
    print(f"    训练 IC={final['train_ic']:+.4f}  训练换手={final['train_turnover']}  "
          f"覆盖率={final['coverage']:.0%}  验证残差 IC={final['valid_ic_res']:+.4f}")
    print(f"    与已知暴露最大 |corr|={final['corr_known_max']:.2f} "
          f"({max(final['corr_known'], key=final['corr_known'].get)})")
    print(f"  A 残差组合（test）：Sharpe={m_res.get('sharpe')}  CAGR={m_res.get('cagr')}  MaxDD={m_res.get('maxdd')}")
    print(f"  B size 基线（test）：Sharpe={m_size.get('sharpe')}  CAGR={m_size.get('cagr')}  MaxDD={m_size.get('maxdd')}")
    if m_st:
        print(f"  E size+trend（test）：Sharpe={m_st.get('sharpe')}  CAGR={m_st.get('cagr')}  MaxDD={m_st.get('maxdd')}")
    for nm in ("C_rank50", "D_rank_ic_weight"):
        if metrics_out.get(nm):
            mm = metrics_out[nm]
            print(f"  {nm}（test）：Sharpe={mm.get('sharpe')}  CAGR={mm.get('cagr')}  MaxDD={mm.get('maxdd')}")
    print("  门槛：" + "  ".join(f"{k}={'✓' if v.get('pass') else '✗'}"
                             for k, v in gates.items() if isinstance(v, dict) and "pass" in v))
    print(f"  → {gates['passed']}/{gates['n_gates']} 通过")
    if dsr_out:
        print(f"  DSR(N={dsr_out['n_trials']}, n_obs={dsr_out['n_obs']})={dsr_out['dsr']}"
              f"  SR₀={dsr_out['sr0_ann']}  （只记录）")
    if pbo_out:
        print(f"  候选池 PBO({pbo_out['n_candidates']} 列, S=16)={pbo_out['pbo']}"
              f"  → {pbo_out['verdict']}{'' if pbo_out['meaningful'] else '（<20 列，本轮判无意义）'}")
    return 0


def parse_expr(s):
    """把 to_str 的输出解析回表达式树（只认本工具的算子/终端）。"""
    s = s.strip()
    if s in TERMINALS:
        return (s,)
    i = s.index("(")
    op, rest = s[:i], s[i + 1:-1]
    if op in UNARY:
        return (op, parse_expr(rest))
    if op in TS1:
        a, w = rest.rsplit(",", 1)
        return (op, parse_expr(a), int(w))
    if op in BINARY:
        a, b = _split2(rest)
        return (op, parse_expr(a), parse_expr(b))
    if op == "corr":
        a, b, w = rest.rsplit(",", 2)
        return (op, parse_expr(a), parse_expr(b), int(w))
    raise ValueError(f"无法解析表达式：{s}")


def _split2(s):
    depth = 0
    for i, ch in enumerate(s):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            return s[:i], s[i + 1:]
    raise ValueError(f"无法切分二元表达式：{s}")


if __name__ == "__main__":
    sys.exit(main())
