#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐只跑重放，跑完落盘（断了不重来）。"""
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
PROFS = ["ai", "brk", "cppi", "mom", "pb", "rev"]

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
    if os.path.exists(f):
        d = json.load(open(f, encoding="utf-8"))
        summary[p] = d.get("stats") or {}
json.dump(summary, open(os.path.join(BASE, "out", "summary.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
