#!/usr/bin/env python3
"""转债打新测算：2024-2026，5万/10万账户。"""
import json
from collections import defaultdict
from pathlib import Path

from qvcore.paths import DATA, REPORTS

IN = DATA / "cbipo/ipo.jsonl"
OUT = REPORTS / "REPORT26.md"


def main():
    rows = [json.loads(l) for l in open(IN)]
    per = defaultdict(lambda: {"n": 0, "n_price": 0, "exp_sig": 0.0, "gain": 0.0,
                               "broken": 0, "names_broken": [], "miss": []})
    detail = []
    for r in rows:
        y = (r.get("PUBLIC_START_DATE") or "")[:4]
        d = per[y]
        d["n"] += 1
        lwr = r.get("ONLINE_GENERAL_LWR")
        if lwr is None:
            d["miss"].append(r["SECURITY_NAME_ABBR"])
            continue
        lo, lc = r.get("FIRST_OPEN"), r.get("FIRST_CLOSE")
        if lo is None or lc is None:
            d["miss"].append(r["SECURITY_NAME_ABBR"])
            continue
        avg = (lo + lc) / 2.0
        sig = 1000 * (lwr / 100.0)          # 顶格1000手 × 中签率%
        gain = sig * 10 * (avg - 100)
        d["n_price"] += 1
        d["exp_sig"] += sig
        d["gain"] += gain
        broken = lc < 100
        if broken:
            d["broken"] += 1
            d["names_broken"].append((r["SECURITY_NAME_ABBR"], lc))
        detail.append((y, r["SECURITY_NAME_ABBR"], lwr, lo, lc, avg, sig, gain, broken))

    lines = ["# REPORT26 · 转债打新测算（2024-2026）", "",
             "数据：东财 datacenter `RPT_BOND_CB_LIST`（全量 1068 只，含申购日 PUBLIC_START_DATE、网上中签率 ONLINE_GENERAL_LWR）",
             "首日行情：东财 push2his 日线（复权=0），取上市首根 K 线 open/close。",
             "公式：期望签数 = 1000手 × 中签率%；收益 = 签数 × 10张 × (首日均价 − 100)；首日均价=(open+close)/2；破发按负值计入不剔除。",
             "申购不占市值，5万/10万账户顶格申购能力相同，因此两者年化收益完全相同。", ""]
    lines.append("| 年 | 申购只数 | 有首日价 | 破发 | 期望中签签数 | 期望收益(元) | 5万年化 | 10万年化 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    tot_gain = 0.0
    tot_sig = 0.0
    for y in sorted(per):
        d = per[y]
        r5 = d["gain"] / 50000.0 * 100
        r10 = d["gain"] / 100000.0 * 100
        tot_gain += d["gain"]
        tot_sig += d["exp_sig"]
        lines.append(f"| {y} | {d['n']} | {d['n_price']} | {d['broken']} | {d['exp_sig']:.3f} | {d['gain']:.0f} | {r5:.2f}% | {r10:.2f}% |")
    lines.append(f"| 合计 | {sum(d['n'] for d in per.values())} | {sum(d['n_price'] for d in per.values())} | "
                 f"{sum(d['broken'] for d in per.values())} | {tot_sig:.3f} | {tot_gain:.0f} | "
                 f"{tot_gain/50000*100:.2f}% | {tot_gain/100000*100:.2f}% |")
    lines.append("")
    # 三年合计收益作为年化基准（三年总收益/3/本金）
    lines.append(f"三年累计收益率：5万 {tot_gain/50000*100:.2f}%，10万 {tot_gain/100000*100:.2f}%；"
                 f"折算年均：5万 {tot_gain/3/50000*100:.2f}%，10万 {tot_gain/3/100000*100:.2f}%。")
    lines.append("")
    lines.append("## 破发明细")
    for y in sorted(per):
        for n, c in per[y]["names_broken"]:
            lines.append(f"- {y} {n} 首日收盘 {c}")
    if not any(per[y]["names_broken"] for y in per):
        lines.append("- 无")
    lines.append("")
    lines.append("## 缺失")
    for y in sorted(per):
        if per[y]["miss"]:
            lines.append(f"- {y}: " + "、".join(per[y]["miss"]))
    if not any(per[y]["miss"] for y in per):
        lines.append("- 无（全部有中签率和首日价）")
    lines.append("")
    lines.append("## 判决")
    avg5 = tot_gain / 3 / 50000 * 100
    ok = avg5 >= 2 and tot_gain / 50000 * 100 >= 6
    lines.append(f"- 5万账户年均 {avg5:.2f}%，{'≥2% 达标' if avg5 >= 2 else '<2% 不达标'}；"
                 f"三年合计 {tot_gain/50000*100:.2f}%，{'≥6% 达标' if tot_gain/50000*100 >= 6 else '<6% 不达标'}。")
    lines.append(f"- 结论：{'值得做' if ok else '不值得为这点钱每天盯盘申购'}。")
    lines.append("")
    lines.append("## 明细（全部）")
    lines.append("| 年 | 名称 | 中签率% | 首日开 | 首日收 | 均价 | 期望签 | 期望收益 | 破发 |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for t in detail:
        lines.append(f"| {t[0]} | {t[1]} | {t[2]:.6f} | {t[3]:.2f} | {t[4]:.2f} | {t[5]:.2f} | {t[6]:.4f} | {t[7]:.0f} | {'是' if t[8] else ''} |")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:40]))
    print("saved", OUT)


if __name__ == "__main__":
    main()
