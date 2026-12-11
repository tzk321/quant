"""把一次 run 渲染成 reports/<run名>.md，并返回路径。

只读 run 目录，不重算任何指标：summary.json 是唯一口径，nav.csv / trades.csv 只做补充展示。
"""
import json
from pathlib import Path

import pandas as pd

from qvcore.paths import REPORTS, RUNS


def _load_json(p):
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _pct(x, nd=2):
    if x is None:
        return "—"
    try:
        return f"{float(x) * 100:.{nd}f}%"
    except (TypeError, ValueError):
        return str(x)


def _num(x, nd=3):
    if x is None:
        return "—"
    try:
        return f"{float(x):.{nd}f}"
    except (TypeError, ValueError):
        return str(x)


def build(run_dir):
    """run_dir: runs/xxx 路径（str | Path）。返回写出的 md 路径。"""
    d = Path(run_dir)
    if not d.is_absolute():
        d = RUNS / d
    if not d.exists():
        raise FileNotFoundError(f"没有这个 run：{d}")
    s = _load_json(d / "summary.json")
    nav = None
    navp = d / "nav.csv"
    if navp.exists():
        nav = pd.read_csv(navp, index_col=0, parse_dates=True).iloc[:, 0]
    trades = None
    tp = d / "trades.csv"
    if tp.exists():
        try:
            trades = pd.read_csv(tp)
        except pd.errors.EmptyDataError:
            trades = None

    lines = [f"# {s.get('strategy') or d.name}", ""]
    lines += [f"- run：`{d.name}`", f"- 目录：`{d}`"]
    if s.get("arm"):
        lines.append(f"- 因子/口径：`{s['arm']}`")
    if s.get("rebalance"):
        lines.append(f"- 调仓：{s['rebalance']}")
    lines.append("")

    st, bm = s.get("strat") or {}, s.get("bench") or {}
    if st:
        lines += ["## 绩效", "", "| 指标 | 策略 | 基准 |", "|---|---:|---:|"]
        lines.append(f"| 总收益 | {_pct(st.get('total'))} | {_pct(bm.get('total'))} |")
        lines.append(f"| 年化 CAGR | {_pct(st.get('cagr'))} | {_pct(bm.get('cagr'))} |")
        lines.append(f"| Sharpe | {_num(st.get('sharpe'))} | {_num(bm.get('sharpe'))} |")
        lines.append(f"| 最大回撤 | {_pct(st.get('maxdd'))} | {_pct(bm.get('maxdd'))} |")
        if s.get("excess_cagr") is not None:
            lines.append(f"| 超额 CAGR | {_pct(s['excess_cagr'])} | — |")
        period = st.get("period") or []
        if len(period) == 2:
            lines.append(f"| 区间 | {period[0]} ~ {period[1]} | — |")
        lines.append("")

    by_year = s.get("by_year") or st.get("by_year") or {}
    if by_year:
        lines += ["## 分年", "", "| 年 | 策略 | 基准 | 超额(pp) |", "|---|---:|---:|---:|"]
        for y in sorted(by_year):
            v = by_year[y]
            if isinstance(v, dict):
                lines.append(f"| {y} | {_pct(v.get('strat'))} | {_pct(v.get('bench'))} | "
                             f"{_num(v.get('excess_pp'), 2)} |")
            else:
                lines.append(f"| {y} | {_pct(v)} | — | — |")
        lines.append("")

    if s.get("rebal") is not None:
        lines += ["## 调仓", "",
                  f"- 期数：{s.get('rebal')}",
                  f"- 平均换手：{_pct(s.get('avg_replaced'), 1)}", ""]

    if trades is not None and len(trades):
        lines += [f"## 成交明细（前 10 / 共 {len(trades)}）", "",
                  "```", trades.head(10).to_string(index=False), "```", ""]

    if nav is not None and len(nav) > 1:
        r = nav.pct_change().dropna()
        lines += ["## 净值", "",
                  f"- 交易日：{len(nav)}",
                  f"- 日胜率：{_pct((r > 0).mean(), 1)}",
                  f"- 最好/最差单日：{_pct(r.max())} / {_pct(r.min())}", ""]

    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / f"{d.name}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
