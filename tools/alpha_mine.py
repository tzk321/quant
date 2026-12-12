#!/usr/bin/env python3
"""alpha_mine：表达式树遗传编程（GP）挖截面因子。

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

# 预注册切分（BRIEF48-alpha-mine.md）：训练段拟合、验证段选优、测试段一次都不碰
TRAIN = ("2021-01-04", "2024-12-31")
VALID = ("2025-01-01", "2025-12-31")
TEST = ("2026-01-01", "2026-12-31")
PANEL_START = "2020-01-01"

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


def _fitness_chunk(exprs):
    out = []
    for e in exprs:
        try:
            F = evaluate(e, G["fields"])
            out.append(mean_ic(F, G["fwd"], G["train_days"]))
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
    del pool, AGE, LIMUP, LIMDN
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
    pa = {"AC": AC, "OP": OP, "RAW": RAW, "MC": MC, "ST": ST, "TS": TS, "AGED": AGED, "OUT": OUT}
    return fields, cal, codes, pa


# ---------------------------------------------------------------- GP 主循环

def run_gp(fields, fwd, train_days, pop, gens, seed, jobs, elite=5, log=print):
    rng = np.random.default_rng(seed)
    G.update({"fields": fields, "fwd": fwd, "train_days": train_days})
    memo = {}           # 表达式字符串 → 适应度（None=无效）；跨代复用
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
                        key=lambda x: -x[0] if x[0] is not None else np.inf)
        gen_best = scored[0]
        if gen_best[0] is not None and gen_best[0] > best[0]:
            best = gen_best
        ic_s = f"{gen_best[0]:+.4f}" if gen_best[0] is not None else "无效"
        log(f"  gen {gen + 1:2d}/{gens}  最佳 IC={ic_s}  不同表达式={len(memo)}  "
            f"{time.time() - t0:.0f}s\n           {gen_best[1]}")
        if gen == gens - 1:
            break
        nxt = [e for _, _, e in scored[:elite]]

        def tour():
            cand = [scored[int(rng.integers(len(scored)))] for _ in range(3)]
            cand = [c for c in cand if c[0] is not None] or cand
            return max(cand, key=lambda x: x[0] if x[0] is not None else -np.inf)[2]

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


def daily_nav(F, cal, pa, n=50, cost=True, start=None, end=None, age_min=365):
    """月度调仓、等权 top-n、开盘价成交的简化回测（口径见 docs/ALPHA-MINING.md §5）。

    与 `factor.py` 的差别：不建模涨跌停、无趋势风控。用于同引擎对照，
    不与主回测表的数字混用。
    """
    AC, OP = pa["AC"], pa["OP"]
    me = month_ends(cal, start, end)
    if len(me) < 3:
        return pd.Series(dtype=float)
    nav, prev = 1.0, []
    pts = [(cal[me[0]], 1.0)]
    for k in range(len(me) - 1):
        S, b, x = me[k], me[k] + 1, min(me[k + 1] + 1, len(cal) - 1)
        if b >= len(cal):
            break
        score = F[S].astype(np.float64)
        idx = np.flatnonzero(_elig(pa, S, score, age_min))
        if idx.size < n:
            continue
        cols = idx[np.argsort(-score[idx], kind="stable")][:n]
        entry = OP[b, cols].astype(np.float64)
        good = np.isfinite(entry) & (entry > 0)
        cols, entry = cols[good], entry[good]
        if not len(cols):
            continue
        path = AC[b:x + 1][:, cols].astype(np.float64) / entry[None, :]
        v = np.nanmean(path, axis=1)
        prev_v = 1.0
        for i, t in enumerate(range(b, x + 1)):
            if np.isfinite(v[i]) and prev_v > 0 and v[i] > 0:
                nav *= v[i] / prev_v
                prev_v = v[i]
                pts.append((cal[t], nav))
        c = 0.0
        if cost:
            replaced = 1.0 if not prev else len(set(cols.tolist()) - set(prev)) / len(cols)
            c = period_cost(replaced, cal[x], first=(k == 0), capital=0, n_pos=n)
        nav *= 1 - c
        if pts and pts[-1][0] == cal[x]:
            pts[-1] = (cal[x], nav)
        else:
            pts.append((cal[x], nav))
        prev = cols.tolist()
    s = pd.Series(dict(pts))
    return s[~s.index.duplicated(keep="last")]


def monthly_turnover(F, cal, pa, n=50, start=None, end=None):
    """月度 top-n 名册的平均替换率（近似换手，未计涨跌停）。"""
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


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="GP 因子挖掘（表达式树，自写）")
    ap.add_argument("--pop", type=int, default=200)
    ap.add_argument("--gens", type=int, default=10)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--dry", action="store_true", help="只跑 1 代（预算照抄，提前停）")
    ap.add_argument("--top", type=int, default=30, help="候选池里取前 N 个做去重/验证")
    ap.add_argument("--n", type=int, default=50, help="组合持仓数")
    ap.add_argument("--ic-step", type=int, default=5, help="训练段每几步取一个截面算 IC")
    ap.add_argument("--dedupe", type=float, default=0.7, help="与已入选因子 rank 相关的淘汰阈值")
    ap.add_argument("--panel-start", default=PANEL_START)
    ap.add_argument("--out", default=None, help="输出目录（默认 runs/mine_<时间戳>）")
    a = ap.parse_args(argv)

    gens = 1 if a.dry else a.gens
    out = Path(a.out) if a.out else RUNS / f"mine_{time.strftime('%Y%m%d-%H%M')}"
    t_start = time.time()
    print(f"[1/4] 建面板（{a.panel_start} 起，v6 缓存）…")
    fields, cal, codes, pa = build_fields(a.panel_start)
    T, N = len(cal), len(codes)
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
    print(f"      面板 T={T} N={N}  训练/验证/测试 = "
          f"{cal[tr[0]].date()}~{cal[tr[1]].date()} / {cal[va[0]].date()}~{cal[va[1]].date()} / "
          f"{cal[te[0]].date()}~{cal[te[1]].date()}")
    print(f"      训练段 IC 截面 = {len(train_days)} 个（每 {a.ic_step} 个交易日取一个）")

    print(f"[2/4] GP 搜索：population={a.pop} generations={gens} seed={a.seed} jobs={a.jobs}")
    best, memo, exprs = run_gp(fields, fwd, train_days, a.pop, gens, a.seed, a.jobs)
    distinct = sum(1 for v in memo.values() if v is not None)
    print(f"      预算槽位={a.pop * gens}  不同表达式={len(memo)}  有效={distinct}"
          f"  用时 {(time.time() - t_start) / 60:.1f} 分钟")

    print("[3/4] 去重 + 验证段评估…")
    cands = sorted(((v, k) for k, v in memo.items() if v is not None), reverse=True)[: a.top]
    picked = []
    for ic, expr_s in cands:
        e = exprs[expr_s]
        F = evaluate(e, fields)
        dup = max((abs(rank_corr(F, p[2], train_days)) for p in picked), default=0.0)
        if dup > a.dedupe:
            continue
        vic = mean_ic(F, fwd, valid_days)
        picked.append((e, expr_s, F, ic, vic, dup))
        if len(picked) >= 10:
            break
    if not picked:
        sys.exit("没有通过去重的候选，本次挖掘无结果（如实记录，不要调阈值重跑）")

    picked_valid = [p for p in picked if p[4] is not None]
    if not picked_valid:
        sys.exit("候选在验证段全部无有效 IC，本次挖掘无结果")
    final = max(picked_valid, key=lambda p: p[4])

    print("[4/4] 测试段（样本外）评估 + 同引擎基线…")
    te_start, te_end = TEST[0], str(cal[te[1]].date())
    nav_f = daily_nav(final[2], cal, pa, n=a.n, cost=True, start=te_start, end=te_end)
    m_f = metrics(nav_f, "D")
    size_f = _safe(-pa["MC"].astype(np.float64))
    nav_b = daily_nav(size_f, cal, pa, n=a.n, cost=True, start=te_start, end=te_end)
    m_b = metrics(nav_b, "D")
    ref = {"note": "主回测引擎 factor size+trend N=50 全区间（含涨跌停/趋势风控），不与本引擎直接对比",
           "source": "README 基线表 2026-12-12"}
    try:
        base = sorted((ROOT / "runs").glob("*_factor"))[-1]
        j = json.loads((base / "summary.json").read_text(encoding="utf-8"))["strat"]
        ref.update({"sharpe": j.get("sharpe"), "cagr": j.get("cagr"), "period": j.get("period"),
                    "run": base.name})
    except (OSError, KeyError, ValueError):
        pass

    # PBO：把「最终候选池」当成一组策略，用 CSCV 问「按训练/验证 IC 挑最好」会不会挑到样本外垫底的。
    # 候选池 = 通过防重复筛选的 picked（不超过 --top 个），每个候选都用同一引擎跑全区间。
    pbo_out = None
    cand_rets = {}
    for e, expr_s, F, *_ in picked:
        nv = daily_nav(F, cal, pa, n=a.n, cost=True, start=TRAIN[0], end=te_end)
        if len(nv) > 100:
            cand_rets[expr_s] = nv.pct_change().dropna()
    if len(cand_rets) >= 2:
        dfr = pd.DataFrame(cand_rets).dropna(how="any")
        if len(dfr) > 16 * 10:
            res = cscv(dfr.to_numpy(), s=16)
            pbo_out = {"pbo": round(res["pbo"], 4), "verdict": pbo_verdict(res["pbo"]),
                       "n_candidates": res["n"], "t": res["t"], "n_combos": res["n_combos"],
                       "sampling": res["sampling"], "logit_median": round(res["logit_median"], 4),
                       "metric": res["metric"],
                       "window": [str(dfr.index[0].date()), str(dfr.index[-1].date())]}
            pd.DataFrame(cand_rets).to_csv(out / "candidates_nav.csv")

    dsr_out = None
    if m_f.get("sharpe") is not None and len(nav_f) > 30:
        r = nav_f.pct_change().dropna()
        _, _, skew, kurt = moments(r.to_numpy())
        sr_per = float(r.mean() / r.std(ddof=1))
        dsr, sr0 = deflated_sharpe(sr_per, max(distinct, 2), len(r), skew, kurt)
        dsr_out = {"dsr": round(dsr, 4), "verdict": dsr_verdict(dsr),
                   "sr0_ann": round(sr0 * math.sqrt(252), 4),
                   "sharpe_ann": round(sr_per * math.sqrt(252), 3),
                   "n_trials": distinct, "n_obs": len(r)}

    rows = []
    for e, expr_s, F, ic, vic, dup in picked:
        tic = mean_ic(F, fwd, test_days)
        rows.append({
            "expr": expr_s, "size": size(e), "train_ic": round(ic, 5),
            "valid_ic": None if vic is None else round(vic, 5),
            "test_ic_full": None if tic is None else round(tic, 5),
            "max_rank_corr_with_picked": round(dup, 3),
            "turnover_monthly": round(monthly_turnover(F, cal, pa, n=a.n,
                                                       start=TRAIN[0], end=VALID[1]) or 0, 3),
        })
    summary = {
        "tool": "alpha_mine",
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "search_budget": {
            "population": a.pop, "generations_declared": a.gens, "generations_run": gens,
            "slots": a.pop * gens,
            "distinct_expressions_evaluated": len(memo),
            "valid_expressions": distinct,
            "n_for_dsr": distinct,
            "dry": bool(a.dry),
        },
        "data": {"panel_start": a.panel_start, "panel_end": str(cal[-1].date()),
                 "T": T, "N": N, "cache": "daily_all_v6"},
        "splits": {"declared": {"train": list(TRAIN), "valid": list(VALID), "test": list(TEST)},
                   "actual": splits_real, "ic_step": a.ic_step},
        "fitness": "train 段截面 rank IC 均值（目标 = t+1 开盘买、t+2 开盘卖的 1 日收益，每 ic_step 日取一个截面）",
        "operators": list(UNARY + TS1 + BINARY) + list(TS2),
        "windows": list(WINDOWS), "terminals": list(TERMINALS),
        "max_depth": MAX_DEPTH, "max_nodes": MAX_NODES, "dedupe_threshold": a.dedupe,
        "gp_best": ({"expr": best[1], "train_ic": round(best[0], 5)} if best[1] else None),
        "picked": rows,
        "final": {"expr": final[1], "valid_ic": round(final[4], 5),
                  "test_portfolio": m_f, "n": a.n,
                  "engine": "alpha_mine.daily_nav（月度、等权、开盘成交、扣成本、无涨跌停建模）"},
        "baseline_same_engine": {"expr": "size(-mc)", "test_portfolio": m_b},
        "baseline_reference": ref,
        "dsr": dsr_out,
        "pbo_candidates": pbo_out,
        "elapsed_min": round((time.time() - t_start) / 60, 1),
    }

    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "factors.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    ic = {"date": [str(d.date()) for d in cal]}
    for e, expr_s, F, *_ in picked:
        ic[expr_s] = np.round(ic_rows(F, fwd), 6)
    pd.DataFrame(ic).to_csv(out / "ic_series.csv", index=False)

    print(f"→ {out}")
    print(f"  最终因子：{final[1]}")
    print(f"  训练 IC={final[3]:+.4f}  验证 IC={final[4]:+.4f}")
    print(f"  测试段（同引擎）：Sharpe={m_f.get('sharpe')}  CAGR={m_f.get('cagr')}  MaxDD={m_f.get('maxdd')}")
    print(f"  基线（同引擎）：  Sharpe={m_b.get('sharpe')}  CAGR={m_b.get('cagr')}  MaxDD={m_b.get('maxdd')}")
    if dsr_out:
        print(f"  DSR(N={dsr_out['n_trials']})={dsr_out['dsr']}  → {dsr_out['verdict']}")
    if pbo_out:
        print(f"  候选池 PBO({pbo_out['n_candidates']} 列, S=16)={pbo_out['pbo']}"
              f"  → {pbo_out['verdict']}")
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
