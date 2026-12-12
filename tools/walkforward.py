#!/usr/bin/env python3
"""Walk-forward：滚动切窗、训练窗选参、测试窗只用选出的参数跑，拼出真样本外净值。

  uv run python tools/walkforward.py --strategy factor --train 24 --test 6 --step 12
  uv run python tools/walkforward.py --strategy factor --train 24 --test 6 --step 6 --max-folds 2

规则（写死）：
- 只支持 `factor`，候选集固定 9 个组合：holdings ∈ (30,50,70) × ma_window ∈ (160,200,250)。
- 每个 fold：对 9 个候选各跑一次 [train_start, test_end]（参数是常数，跑长窗再切片，
  与跑两个短窗等价，见 docs/WALKFORWARD.md §1），用 **train 段** 的 Sharpe 选最优，
  取该候选 **test 段** 的净值接到总曲线上。选参只看 train，测试段对选参是干净的样本外。
- 输出 `runs/wf_<时间戳>/`：`summary.json` / `nav.csv` / `folds.csv`。

速度：一次 run ≈ 24 秒（warm 缓存）。4 个 fold × 9 候选 ≈ 14 分钟。
结果按 (参数, 起止日) 缓存在 `~/.cache/qvcache/wf_runs/`，重跑同样的 fold 组合是秒级。
加 `--no-cache` 可强制重算。
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import sys
import time
from pathlib import Path

import pickle as _pkl  # 只用于本项目自己的回测结果缓存（同 qvstrategies/factor.py 的 load_pool 口径）

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qvcore.core import metrics  # noqa: E402
from qvcore.paths import CACHE  # noqa: E402

HOLDINGS = (30, 50, 70)
MA_WINDOWS = (160, 200, 250)
CANDIDATES = [{"holdings": h, "ma_window": m} for h in HOLDINGS for m in MA_WINDOWS]
CACHE_DIR = CACHE / "wf_runs"


def _cache_key(strategy, kw):
    blob = json.dumps({"s": strategy, "kw": {k: str(v) for k, v in sorted(kw.items())}},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def run_window(strategy, kw, use_cache=True):
    """跑一次回测，返回 (summary, nav, bench_nav)。结果带磁盘缓存。

    bench_nav 是 run() 内部自己算的等权基准（把 factor.metrics 包一层截获第二次调用），
    与 summary.json 里的 bench 完全同源，不是外挂的 bench.csv。
    """
    key = _cache_key(strategy, kw)
    pk = CACHE_DIR / f"{key}.pkl"
    if use_cache and pk.exists():
        try:
            with open(pk, "rb") as f:
                return _pkl.load(f)
        except Exception:
            pass

    import importlib
    mod = importlib.import_module(f"qvstrategies.{strategy}")
    orig = mod.metrics
    cap = []

    def _rec(nav, freq="D"):
        cap.append(nav)
        return orig(nav, freq=freq)

    mod.metrics = _rec
    try:
        buf = io.StringIO()
        t0 = time.time()
        with contextlib.redirect_stdout(buf):
            out = mod.run(**kw)
        secs = time.time() - t0
    finally:
        mod.metrics = orig
    out = tuple(out) + (None, None, None)
    summary, nav = out[0], out[2]
    bench = cap[1] if len(cap) > 1 else None
    if use_cache:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = pk.with_suffix(".tmp")
            with open(tmp, "wb") as f:
                _pkl.dump((summary, nav, bench), f)
            tmp.replace(pk)
        except OSError:
            pass    # 缓存写不了不影响结果，只是下次要重算
    print(f"    run {kw.get('holdings')}/{kw.get('ma_window')} "
          f"{kw.get('start')}~{kw.get('end')} → {secs:.0f}s", flush=True)
    return summary, nav, bench


def seg_ret(nav):
    if nav is None or len(nav) < 2:
        return float("nan")
    return float(nav.iloc[-1] / nav.iloc[0] - 1)


def seg_sharpe(nav):
    if nav is None or len(nav) < 3:
        return float("nan")
    m = metrics(nav, "D")
    return m.get("sharpe", float("nan"))


def month_starts(start, end):
    """按月首生成边界（含末尾的 end）。"""
    ms = list(pd.date_range(pd.Timestamp(start).replace(day=1), pd.Timestamp(end), freq="MS"))
    ms.append(pd.Timestamp(end))
    return ms


def build_folds(months, train, test, step, max_folds=0):
    """months 是月首列表；train/test/step 单位=月。测试窗必须完整落在数据内。"""
    n = len(months) - 1     # 完整月数
    folds = []
    k = 0
    while True:
        tr0 = 12 * 0 + k * step
        tr1 = tr0 + train
        te1 = tr1 + test
        if te1 > n:
            break
        folds.append({
            "fold": len(folds) + 1,
            "train_start": months[tr0],
            "train_end": months[tr1],
            "test_start": months[tr1],
            "test_end": months[te1],
        })
        k += 1
        if max_folds and len(folds) >= max_folds:
            break
    return folds


def main(argv=None):
    ap = argparse.ArgumentParser(description="Walk-forward 样本外验证")
    ap.add_argument("--strategy", default="factor", choices=["factor"],
                    help="目前只支持 factor（候选集与评估都是为它写死的）")
    ap.add_argument("--train", type=int, default=24, help="训练窗长度（月）")
    ap.add_argument("--test", type=int, default=6, help="测试窗长度（月）")
    ap.add_argument("--step", type=int, default=6, help="滚动步长（月）；等于 test 时样本外段连续")
    ap.add_argument("--start", default="2020-12-01")
    ap.add_argument("--end", default=None, help="默认取数据末日")
    ap.add_argument("--max-folds", type=int, default=0, help="只跑前 N 个 fold（冒烟用，0=全部）")
    ap.add_argument("--set", action="append", default=[], help="固定参数 k=v（arm/risk 等）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args(argv)

    base = {}
    for it in a.set:
        k, _, v = it.partition("=")
        try:
            v = json.loads(v)
        except json.JSONDecodeError:
            pass
        base[k] = v
    base.setdefault("arm", "size")
    base.setdefault("risk", "trend")

    from qvstrategies.factor import load_pool
    end = a.end or str(max(df["date"].max() for df in load_pool().values()).date())
    months = month_starts(a.start, end)
    folds = build_folds(months, a.train, a.test, a.step, a.max_folds)
    if not folds:
        sys.exit(f"数据跨度不够：{a.start}~{end} 装不下 train={a.train} + test={a.test}")

    stamp = time.strftime("%Y%m%d-%H%M")
    out = Path(a.out) if a.out else ROOT / "runs" / f"wf_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    print(f"策略={a.strategy} {base}  train={a.train} test={a.test} step={a.step} "
          f"fold={len(folds)}  输出={out}")

    rows, oos_nav_parts, bench_parts, fixed_parts = [], [], [], []
    for f in folds:
        print(f"  fold {f['fold']}/{len(folds)}  train {f['train_start'].date()}~{f['train_end'].date()} "
              f"test {f['test_start'].date()}~{f['test_end'].date()}", flush=True)
        best = None
        for cand in CANDIDATES:
            kw = dict(base, start=str(f["train_start"].date()), end=str(f["test_end"].date()), **cand)
            summary, nav, bench = run_window(a.strategy, kw, use_cache=not a.no_cache)
            if nav is None:
                continue
            is_nav = nav[nav.index < f["test_start"]]
            oos_nav = nav[nav.index >= f["test_start"]]
            cand_eval = {
                "cand": cand, "nav": oos_nav, "bench": bench,
                "is_sharpe": seg_sharpe(is_nav), "is_ret": seg_ret(is_nav),
                "oos_sharpe": seg_sharpe(oos_nav), "oos_ret": seg_ret(oos_nav),
                "n_is_days": int(len(is_nav)),
            }
            if cand["holdings"] == 50 and cand["ma_window"] == 200:
                # 同一测试窗、固定默认参数（不选参）的对照腿，用于判「选参到底有没有加分」
                fixed_parts.append(oos_nav / oos_nav.iloc[0])
            if best is None or (cand_eval["is_sharpe"] == cand_eval["is_sharpe"]
                                and cand_eval["is_sharpe"] > best["is_sharpe"]):
                best = cand_eval
        if best is None:
            sys.exit(f"fold {f['fold']} 没有任何候选跑成功")
        oos = best["nav"]
        oos = oos / oos.iloc[0]
        oos_nav_parts.append(oos)
        if best["bench"] is not None:
            bb = best["bench"]
            bb = bb[bb.index >= f["test_start"]]
            if len(bb) > 1:
                bench_parts.append(bb / bb.iloc[0])
        rows.append({
            **{k: str(v.date()) for k, v in f.items() if k != "fold"},
            "fold": f["fold"],
            "chosen_holdings": best["cand"]["holdings"],
            "chosen_ma_window": best["cand"]["ma_window"],
            "is_sharpe": round(best["is_sharpe"], 3),
            "is_ret": round(best["is_ret"], 4),
            "oos_sharpe": round(best["oos_sharpe"], 3),
            "oos_ret": round(best["oos_ret"], 4),
            "n_is_days": best["n_is_days"],
        })
        print(f"    → 选 holdings={best['cand']['holdings']} ma={best['cand']['ma_window']} "
              f"IS Sharpe {best['is_sharpe']:.3f} / OOS Sharpe {best['oos_sharpe']:.3f} "
              f"/ OOS 收益 {best['oos_ret']:+.2%}", flush=True)

    def _stitch(parts):
        curve, lvl = [], 1.0
        for part in parts:
            seg = part / part.iloc[0]
            for ts, v in seg.items():
                curve.append((ts, lvl * float(v)))
            lvl = curve[-1][1]
        s = pd.Series(dict(curve))
        return s[~s.index.duplicated(keep="first")]

    # 拼接：各 fold 测试段首尾相接（step>test 时中间有空档，空档被丢掉，见文档）
    oos_nav = _stitch(oos_nav_parts)
    fixed_nav = _stitch(fixed_parts) if len(fixed_parts) == len(oos_nav_parts) else None
    bench_nav = None
    if len(bench_parts) == len(oos_nav_parts):
        curve, lvl = [], 1.0
        for part in bench_parts:
            seg = part / part.iloc[0]
            for ts, v in seg.items():
                curve.append((ts, lvl * float(v)))
            lvl = curve[-1][1]
        bench_nav = pd.Series(dict(curve))
        bench_nav = bench_nav[~bench_nav.index.duplicated(keep="first")]

    m_oos = metrics(oos_nav, "D")
    m_bench = metrics(bench_nav, "D") if bench_nav is not None else {}

    # 对照：同一段样本外区间，用默认参数（holdings=50, ma=200）一次性跑，看「不选参」差多少
    cmp_start, cmp_end = str(folds[0]["test_start"].date()), str(folds[-1]["test_end"].date())
    kw_def = dict(base, holdings=50, ma_window=200, start=cmp_start, end=cmp_end)
    print(f"  对照：默认参数 holdings=50/ma=200 跑同段 {cmp_start}~{cmp_end}", flush=True)
    s_def, nav_def, bench_def = run_window(a.strategy, kw_def, use_cache=not a.no_cache)
    m_def = metrics(nav_def, "D") if nav_def is not None else {}

    summary = {
        "kind": "walkforward",
        "strategy": f"factor {base.get('arm')}+{base.get('risk')}",
        "train_months": a.train, "test_months": a.test, "step_months": a.step,
        "candidates": CANDIDATES,
        "n_folds": len(folds),
        "oos_span": [str(oos_nav.index[0].date()), str(oos_nav.index[-1].date())],
        "oos": m_oos,
        "oos_bench": m_bench,
        "oos_excess_cagr": round(m_oos.get("cagr", 0) - m_bench.get("cagr", 0), 4) if m_bench else None,
        "fixed_params_same_windows": {
            "params": {"holdings": 50, "ma_window": 200},
            "strat": metrics(fixed_nav, "D") if fixed_nav is not None else {},
        },
        "same_span_default_params": {"params": {"holdings": 50, "ma_window": 200},
                                     "span": [cmp_start, cmp_end],
                                     "strat": m_def,
                                     "bench": (s_def or {}).get("bench")},
        "mean_is_sharpe": round(sum(r["is_sharpe"] for r in rows) / len(rows), 3),
        "mean_oos_sharpe": round(sum(r["oos_sharpe"] for r in rows) / len(rows), 3),
        "folds": rows,
        "generated": stamp,
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    nav_df = pd.DataFrame({"nav": oos_nav})
    if bench_nav is not None:
        nav_df["bench"] = bench_nav
    if fixed_nav is not None:
        nav_df["nav_fixed_50_200"] = fixed_nav
    nav_df.to_csv(out / "nav.csv", index_label="date")
    pd.DataFrame(rows).to_csv(out / "folds.csv", index=False)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("folds", "candidates")},
                     ensure_ascii=False, indent=1))
    print("→", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
