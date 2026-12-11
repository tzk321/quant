#!/usr/bin/env python3
"""BRIEF40 · 把 paper/combo-plan.json 渲染成一页可照着点的清单 COMBO-REBAL.md。

所有数字都从 combo-plan.json 取，不在这里重算任何价格或权重 —— 改口径只改
combo_live.py，这个脚本只做排版。每月出完信号重跑：
    QV_ROOT=$PWD QV_DATA=$PWD/data QV_CACHE=$PWD/.cache/qvcache \\
        .venv/bin/python combo_live.py && .venv/bin/python mk_rebal.py
"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
from qvcore.paths import PAPER, ROOT

PLAN = PAPER / "combo-plan.json"
OUT = ROOT / "COMBO-REBAL.md"


def yuan(x):
    return f"{x:,.0f}"


def main():
    try:
        d = json.loads(PLAN.read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise SystemExit(f"读不到 {PLAN}：{e}；先跑 combo_live.py") from e
    a = d["legs"]["size_trend"]
    b = d["legs"]["div_lowvol"]
    amin = d["at_min_capital"]
    base = d["base"]
    rows = []
    w = rows.append

    w("# COMBO-REBAL · 50/50 组合照点清单")
    w("")
    w(f"> 由 `mk_rebal.py` 从 `paper/combo-plan.json` 生成（{d['ts']}），"
      f"价格取 {d['price_date']} 收盘。清单里每个数字都能在 json 里查到路径，见文末「复算索引」。")
    w("")
    w("## 最少需要多少本金")
    w("")
    w(f"**{yuan(d['min_capital'])} 元**（BRIEF40 口径：两腿各 50%，腿里 50 只每只都买 100 股的总价 ÷ 50% + 1000 元现金底仓，"
      f"取两腿里贵的那个；当前 `w_trend=0`，size 腿是现金，只受红利腿约束）。")
    w("")
    w("但这个口径只保证「总金额够」，不保证每只都真的买得到：50 只等权分钱，"
      "整百股向下取整，最后由腿里最贵那只决定。所以同一份名单还有两档更硬的数：")
    w("")
    w("| 本金 | 意味着什么 | 红利腿能买几只 | 出处 |")
    w("|---|---|---|---|")
    w(f"| {yuan(base)}（当前实盘） | 实盘本金 | {b['n_bought']}/{b['n_target']} | `base` / `legs.div_lowvol.n_bought` |")
    w(f"| {yuan(d['min_capital'])} | BRIEF40 均值口径下限 | {amin['div_lowvol']['n_bought']}/{b['n_target']} | `min_capital` / `at_min_capital` |")
    w(f"| {yuan(d['min_capital_full_lot'])} | 每只都买齐 100 股（等权 + 整百股的真实下限） | {b['n_target']}/{b['n_target']} | `min_capital_full_lot` |")
    w("")
    w(f"红利腿 50 只各买 100 股一共 **{yuan(b['one_lot_yuan'])} 元**，最贵一只一手 "
      f"**{yuan(b['max_lot_yuan'])} 元**；size 腿同口径 **{yuan(a['one_lot_yuan'])} 元**，最贵一手 "
      f"**{yuan(a['max_lot_yuan'])} 元**。")
    w("")
    w(f"trend 翻成 1（两腿都满仓）时：均值口径 **{yuan(d['min_capital_trend_on'])} 元**，"
      f"真买齐 **{yuan(d['min_capital_trend_on_full_lot'])} 元**。")
    w("")
    w("## 什么时候动")
    w("")
    w("1. 月末最后一个交易日收盘出信号（与回测同口径）")
    w("2. 下一交易日收盘按清单成交；股数一律取整百股，剩余留现金（留 1000 元底线）")
    w("3. size 腿的 `w_trend`：全市场等权指数在 MA200 上方 = 1（满仓 50 只），下方 = 0（这半仓全现金）")
    w("4. 红利腿始终满仓 50 只等权，不择时")
    w("5. 空仓那半仓（和买不起的余钱）走 GC001 逆回购")
    w("")
    w(f"本期口径：信号日 **{b['signal_date']}**，执行日 **{b['exec_date']}**"
      f"（size 腿 {a['signal_date']} → {a['exec_date']}，两腿同一期）。"
      f"清单价格是 {d['price_date']} 收盘，**真下单那天要按当日价重算股数**。")
    w("")
    w("## 一、size + 趋势腿（权重 50%）")
    w("")
    w(f"**w_trend = {a['w_trend']:.0f} → 本腿目标仓位 {a['weight_pct'] * a['w_trend']:.0f}%，"
      f"预算 {yuan(a['budget'])} 元，本期不买任何股票。**")
    w("")
    if a["w_trend"] == 0:
        w(f"这半仓 {yuan(b['budget'])} 元（(base − 1000) × 50%）全部做 GC001；"
          f"下面是 w 翻 1 时的目标名册（按 {d['price_date']} 价，"
          f"50 只各买 100 股共 {yuan(a['one_lot_yuan'])} 元），现在不用动。")
        w("")
        w("| # | 代码 | 名称 | 现价 | 一手 100 股 |")
        w("|---|---|---|---|---|")
        for i, t in enumerate(a["targets"], 1):
            w(f"| {i} | {t['code']} | {t['name'] or '—'} | {t['price']:.2f} | {yuan(t['lot_cost'])} |")
    else:
        w(f"预算 {yuan(a['budget'])} 元 ÷ {a['n_target']} 只 = 每只 {yuan(a['per_stock_budget'])} 元，"
          f"已买 {a['n_bought']}/{a['n_target']} 只，花掉 {yuan(a['used'])} 元。")
        w("")
        w("| # | 代码 | 名称 | 现价 | 股数 | 金额 |")
        w("|---|---|---|---|---|---|")
        for i, o in enumerate(a["orders"], 1):
            w(f"| {i} | {o['code']} | {o['name'] or '—'} | {o['price']:.2f} | {o['shares']} | {yuan(o['amount'])} |")
        if a["skipped"]:
            w("")
            w(f"买不起一手（每只预算不足）{len(a['skipped'])} 只：" +
              "、".join(f"{s['name']}({s['code']} {s['price']:.2f})" for s in a["skipped"]))
    w("")
    w("## 二、红利低波腿（权重 50%）")
    w("")
    w(f"预算 {yuan(b['budget'])} 元 ÷ {b['n_target']} 只 = 每只 {yuan(b['per_stock_budget'])} 元；"
      f"买得到 {b['n_bought']} 只，花 {yuan(b['used'])} 元。")
    w("")
    w(f"### 照这张买（{len(b['orders'])} 笔）")
    w("")
    w("| # | 代码 | 名称 | 现价 | 股数 | 金额 |")
    w("|---|---|---|---|---|---|")
    for i, o in enumerate(b["orders"], 1):
        w(f"| {i} | {o['code']} | {o['name']} | {o['price']:.2f} | {o['shares']} | {yuan(o['amount'])} |")
    w(f"| | | **合计** | | | **{yuan(b['used'])}** |")
    w("")
    w(f"### 这期买不起（{len(b['skipped'])} 只）")
    w("")
    w("每只等权预算 " + yuan(b["per_stock_budget"]) + " 元，下面这些一手就超过预算，"
      "本期空着，余钱进 GC001；本金上来后它们自动就能买（见开头三档）。")
    w("")
    w("| # | 代码 | 名称 | 现价 | 一手 100 股 |")
    w("|---|---|---|---|---|")
    for i, s in enumerate(b["skipped"], 1):
        w(f"| {i} | {s['code']} | {s['name'] or '—'} | {s['price']:.2f} | {yuan(s['lot_cost'])} |")
    w("")
    w("## 三、钱怎么分")
    w("")
    w("| 项目 | 金额 |")
    w("|---|---|")
    cs = d["cash_split"]
    w(f"| 本金 base | {yuan(base)} |")
    w(f"| size 腿已花 | {yuan(a['used'])} |")
    w(f"| 红利腿已花 | {yuan(b['used'])} |")
    if cs["w0_unallocated_half"]:
        w(f"| 空仓那半（size 腿 w=0，现金） | {yuan(cs['w0_unallocated_half'])} |")
    if cs["size_leg_idle"]:
        w(f"| size 腿没买掉的 | {yuan(cs['size_leg_idle'])} |")
    w(f"| 红利腿买不起一手的余钱 | {yuan(cs['div_leg_idle'])} |")
    w(f"| 剩现金 | {yuan(d['cash_left'])} |")
    w(f"| 合计（已花 + 现金） | {yuan(a['used'] + b['used'] + d['cash_left'])} |")
    w(f"| 买入成本估算（佣金 2.5bp + 滑点 2bp） | {d['cost_est_buy']:.2f} |")
    w("")
    w(f"现金处理：{yuan(d['cash_left'])} 元里留 1,000 元底仓，"
      f"{yuan(d['gc001_amount'])} 元做 GC001（沪市 1 天期，次日自动回款）。")
    w("")
    w("## 四、下次怎么重置")
    w("")
    w("```bash")
    w("cd ~/quant-live")
    w("QV_ROOT=$PWD QV_DATA=$PWD/data QV_CACHE=$PWD/.cache/qvcache \\")
    w("    .venv/bin/python combo_live.py && .venv/bin/python mk_rebal.py")
    w("```")
    w("")
    w("月末最后一个交易日收盘后跑一遍，把新生成的 `COMBO-REBAL.md` 照着下单。"
      "换月/换名单时卖出侧成本 = 佣金 4.5bp + 印花税 5bp（2023-08-28 之后）。")
    w("")
    w("## 复算索引（每个数字的出处）")
    w("")
    w("| 清单里的数 | combo-plan.json 路径 |")
    w("|---|---|")
    w(f"| 最少本金 {yuan(d['min_capital'])} | `min_capital` = `legs.div_lowvol.one_lot_yuan` ÷ 50% + 1000 |")
    w(f"| 真买齐 {yuan(d['min_capital_full_lot'])} | `min_capital_full_lot` = 1000 + 50 × `legs.div_lowvol.max_lot_yuan` ÷ 50% |")
    w(f"| 红利腿总价 {yuan(b['one_lot_yuan'])} | `legs.div_lowvol.one_lot_yuan` = Σ `legs.div_lowvol.targets[].lot_cost` |")
    w(f"| 红利腿花掉 {yuan(b['used'])} | `legs.div_lowvol.used` = Σ `legs.div_lowvol.orders[].amount` |")
    w(f"| 每只预算 {yuan(b['per_stock_budget'])} | `legs.div_lowvol.per_stock_budget` = `budget` ÷ `n_target` |")
    w(f"| 买不起 {b['n_skipped']} 只 | `legs.div_lowvol.n_skipped` |")
    w(f"| GC001 {yuan(d['gc001_amount'])} | `gc001_amount` = (cash_left − 1000) 向下取整到千 |")
    w(f"| 剩现金 {yuan(d['cash_left'])} | `cash_left` = `base` − Σ 两腿 `used` |")
    w(f"| 空仓那半 {yuan(cs['w0_unallocated_half'])} / 红利腿余 {yuan(cs['div_leg_idle'])} | `cash_split.w0_unallocated_half` / `cash_split.div_leg_idle` |")
    w(f"| 155,756 时能买 {amin['div_lowvol']['n_bought']}/{b['n_target']} | `at_min_capital.div_lowvol.n_bought` |")
    w("")
    w("验收口径（与 BRIEF40 一致）：两腿金额合计 + 现金 = base，误差 < 1 元；"
      "每只金额 = 股数 × 价（整百股向下取整）。")
    w("")
    w("## 备注（口径变化，不是策略变化）")
    w("")
    w("1. **BRIEF40 交接里那个本金数字作废**。它来自 `combo_min.py`，那个脚本算股息率分位时把"
      "「当年不分红」的股票（dps=0）也算进分位池，阈值被压低，选出来的 50 只和策略真实选法不是同一批。"
      "本文件按 `divlowvol.py` 的真实口径（股息率>0 才进分位）算，逐步对账写进 "
      "`HANDOFF-20261209.md` 的「BRIEF40 回填」节。")
    w("2. 两腿信号日统一到同一个月末（原 `combo_live.py` 的红利腿取的是「数据最后一天」，"
      "12-09 这种月中会被当成月信号，和 size 腿对不上）。")
    w("3. 权重、选股参数、股票池一律没动；这个文件只做「执行清单」。")
    w("")
    OUT.write_text("\n".join(rows) + "\n")
    print(f"wrote {OUT} ({len(rows)} lines)")


if __name__ == "__main__":
    main()
