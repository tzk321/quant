#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PROGRESS.md 每日追加：把当天干了什么写成一行，治「图表只剩最近两天」。

两种用法：
  python3 log_day.py "一句话：干了什么 · 数字 · 下一手"
  python3 log_day.py --auto        # 从当天 timer 结果/账本变动自动生成骨架

规则（跟 PROGRESS.md 的两段结构对齐）：
  - 只往 ## 日志 段落里追加，且固定前缀 `- MM-DD HH:MM`，否则 gen_desk 解析器认不出日期会丢条
  - 同一天重复调用不重复写：正文前 24 字相同就跳过
  - ## NOW 块不动（那是覆盖式的）
"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta
from qvcore.paths import ROOT, SIM as SIM_DIR

CN = timezone(timedelta(hours=8))
QV = str(ROOT)
PROG = os.path.join(QV, "PROGRESS.md")
SIM = str(SIM_DIR)


def now_cn():
    return datetime.now(CN)


def append_line(body):
    now = now_cn()
    stamp = "- %s %s " % (now.strftime("%m-%d"), now.strftime("%H:%M"))
    s = open(PROG, encoding="utf-8").read()

    # 当天同样内容已写过就跳过
    today = now.strftime("%m-%d")
    key = body[:24]
    for line in s.splitlines():
        if line.startswith("- %s " % today) and key and key in line:
            print("skip: 今天已经写过同样开头的一条")
            return False

    line = stamp + body.strip()
    if not s.endswith("\n"):
        s += "\n"
    # 找 ## 日志 段落结尾：下一个 ## 或文件末
    idx = s.find("## 日志")
    if idx < 0:
        s += "\n## 日志（只追加，最新在最下）\n" + line + "\n"
    else:
        tail = s[idx:]
        m = re.search(r"\n## (?!日志)", tail)
        if m:
            cut = idx + m.start()
            head, rest = s[:cut], s[cut:]
            if not head.endswith("\n"):
                head += "\n"
            s = head + line + "\n" + rest
        else:
            s = s.rstrip("\n") + "\n" + line + "\n"
    open(PROG, "w", encoding="utf-8").write(s)
    print("appended:", line[:110])
    return True


def auto_body():
    """从账本 + timer 抓个客观骨架，省得每次现写。"""
    parts = []
    # 账本合计
    tot_i = tot_v = 0.0
    n = 0
    try:
        for fn in sorted(os.listdir(SIM)):
            if not fn.endswith("-state.json"):
                continue
            try:
                d = json.load(open(os.path.join(SIM, fn), encoding="utf-8"))
            except Exception:
                continue
            eq = d.get("equity") or []
            if not eq:
                continue
            tot_i += float(d.get("init") or 0)
            tot_v += float(eq[-1]["v"])
            n += 1
    except Exception:
        pass
    if n:
        parts.append("矩阵 %d 账本 %.0f→%.0f（%+.2f%%）" % (
            n, tot_i, tot_v, (tot_v / tot_i - 1) * 100 if tot_i else 0))
    # 当日成交笔数
    today = now_cn().strftime("%Y-%m-%d")
    tr = 0
    try:
        for fn in sorted(os.listdir(SIM)):
            if not fn.endswith("-state.json"):
                continue
            d = json.load(open(os.path.join(SIM, fn), encoding="utf-8"))
            tr += sum(1 for t in (d.get("trades") or []) if str(t.get("t", ""))[:10] == today)
    except Exception:
        pass
    parts.append("今日成交 %d 笔" % tr)
    return " · ".join(parts)


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    if a[0] == "--auto":
        body = auto_body()
        print("骨架:", body)
        append_line(body)
        return
    append_line(" ".join(a))


if __name__ == "__main__":
    main()
