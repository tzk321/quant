#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12-31 硬节点预案检查（只读，不改任何 state）

回答一个问题：**下一期如果 size 腿的 w 从 0 翻成 1，钱够不够？**

按 combo_live 同一套口径（等权 + 整百股 + 1000 元现金底）模拟两种情形：
  A) w 保持 0：只需红利腿 50%
  B) w 翻 1：size 腿 50% + 红利腿 50%
再跟「当前现金 + 持仓市值」对账，看缺多少、少买几手。
"""
import json
from pathlib import Path
from qvcore.paths import PAPER, SIM

PLAN = PAPER / "combo-plan.json"
STATE = SIM / "x-combo-state.json"
CASH_FLOOR = 1000.0


def lots(per_budget, price):
    if price <= 0:
        return 0
    return int(per_budget / price / 100) * 100


def plan_leg(targets, budget):
    rows, skipped, used = [], [], 0.0
    if not targets or budget <= 0:
        return rows, skipped, used
    per = budget / len(targets)
    for t in targets:
        sh = lots(per, t["price"])
        if sh <= 0:
            skipped.append(t)
            continue
        amt = sh * t["price"]
        used += amt
        rows.append({**t, "shares": sh, "amount": round(amt, 2)})
    return rows, skipped, used


def main():
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    st = json.loads(STATE.read_text(encoding="utf-8"))

    base = float(plan.get("base") or 600000)
    a_t = plan["legs"]["size_trend"]["targets"]
    b_t = plan["legs"]["div_lowvol"]["targets"]
    a_w = float(plan["legs"]["size_trend"].get("w_trend") or 0)

    pos = st.get("pos") or {}
    cash = float(st.get("cash") or 0)
    mkt = sum(float(h.get("sh") or 0) * float(h.get("cost") or 0) for h in pos.values())
    total = cash + mkt

    print("== 12-31 预案检查（只读）")
    print("   plan 生成 %s ｜ 价格日 %s ｜ 当前 size 腿 w=%.0f" % (
        plan.get("ts"), plan.get("price_date"), a_w))
    print("   账面：现金 %.2f + 持仓成本 %.2f = %.2f（base %.0f）" % (cash, mkt, total, base))
    print("   持仓 %d 只 / 红利腿目标 %d 只" % (len(pos), len(b_t)))
    print()

    for tag, w in (("A 保持 w=0", 0.0), ("B 翻成 w=1", 1.0)):
        a_budget = (base - CASH_FLOOR) * 0.5 * w
        b_budget = (base - CASH_FLOOR) * 0.5
        ar, askip, aused = plan_leg(a_t, a_budget)
        br, bskip, bused = plan_leg(b_t, b_budget)
        need = aused + bused
        avail = total - CASH_FLOOR
        gap = need - avail
        print("   [%s] size 腿 %.0f 元买 %d/%d 只 ｜ 红利腿 %.0f 元买 %d/%d 只" % (
            tag, aused, len(ar), len(a_t), bused, len(br), len(b_t)))
        print("       两腿合计 %.0f，可用 %.0f → %s" % (
            need, avail, ("差 %.0f 元" % gap) if gap > 1 else ("余 %.0f 元" % -gap)))
        if askip or bskip:
            print("       买不起一手（每只<100股）：%s" % (
                "、".join("%s %s" % (x.get("code"), x.get("name") or "") for x in (askip + bskip)[:6])
                or "无"))
        print()

    b_now = mkt
    b_tgt = (base - CASH_FLOOR) * 0.5
    print("   红利腿：现持 %.0f，目标 %.0f → %s" % (
        b_now, b_tgt,
        "要补 %.0f" % (b_tgt - b_now) if b_now < b_tgt
        else "要减 %.0f" % (b_now - b_tgt)))
    # 用实际下单金额判断（整百股取整后通常花不满预算）
    a_b = (base - CASH_FLOOR) * 0.5
    b_b = (base - CASH_FLOOR) * 0.5
    _, _, au = plan_leg(a_t, a_b)
    _, _, bu = plan_leg(b_t, b_b)
    need_actual = au + bu
    avail = total - CASH_FLOOR
    print()
    print("   结论：w 翻 1 实际下单 %.0f，可用 %.0f → %s" % (
        need_actual, avail,
        "差 %.0f，需要先卖红利腿腾钱" % (need_actual - avail) if need_actual > avail + 1
        else "够，余 %.0f" % (avail - need_actual)))
    print("         （注意：整百股取整后实际只花到预算的 8 成左右，所以理论上的 59.9 万很少真的花满）")


if __name__ == "__main__":
    main()
