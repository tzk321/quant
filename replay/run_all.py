#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐只跑重放，跑完落盘（断了不重来）。

只在直接执行时跑；被 import 时不做任何事（避免误触发整轮重放）。
"""
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
PROFS = ["ai", "brk", "cppi", "mom", "pb", "rev"]


def main():
    for p in PROFS:
        out = os.path.join(BASE, "out", p + ".json")
        if os.path.exists(out) and os.path.getsize(out) > 200:
            print("skip", p, flush=True)
            continue
        print(">>>", p, flush=True)
        r = subprocess.run([sys.executable, os.path.join(BASE, "replay.py"),
                            "--profiles", p], cwd=BASE, capture_output=True, text=True)
        print((r.stdout or "")[-400:], flush=True)
        if r.returncode != 0:
            print("ERR", (r.stderr or "")[-600:], flush=True)

    summary = {}
    for p in PROFS:
        f = os.path.join(BASE, "out", p + ".json")
        if not os.path.exists(f):
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, json.JSONDecodeError) as e:
            print("读不了", f, e, flush=True)
            continue
        summary[p] = d.get("stats") or {}
    out = os.path.join(BASE, "out", "summary.json")
    try:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=1)
    except OSError as e:
        print("写不了", out, e, flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)


if __name__ == "__main__":
    main()
