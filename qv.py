#!/usr/bin/env python3
"""qv · 量化统一入口（唯一口径）。

  python qv.py list
  python qv.py run smallcap --set holdings=20
  python qv.py bt  smallcap --set holdings=40 --set start=2019-01-01
  python qv.py report            # 最新一次 run
  python qv.py report --run runs/20261208-0300_smallcap
  python qv.py daily --dry
  python qv.py ic --start 2021-01-01
"""
import argparse
import importlib
import json
import pkgutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from qvcore.core import RUNS, REPORTS, save_run  # noqa: E402
import qvstrategies  # noqa: E402


def strategies():
    return sorted(m.name for m in pkgutil.iter_modules(qvstrategies.__path__)
                  if not m.name.startswith("_"))


def parse_set(items):
    kw = {}
    for it in items or []:
        k, _, v = it.partition("=")
        if not _:
            sys.exit(f"--set 要 k=v：{it}")
        try:
            v = json.loads(v)
        except json.JSONDecodeError:
            pass
        kw[k] = v
    return kw


def cmd_list(_):
    print("strategies:", " ".join(strategies()))
    print("runs:", len(list(RUNS.glob("*"))) if RUNS.exists() else 0)
    return 0


def cmd_run(a):
    mod = importlib.import_module(f"qvstrategies.{a.strategy}")
    if not hasattr(mod, "run"):
        sys.exit(f"{a.strategy} 没有 run()")
    kw = parse_set(a.set)
    out = mod.run(**kw)
    out = tuple(out) + (None, None, None)
    summary, trades, nav = out[0], out[1], out[2]
    d = save_run(a.strategy, summary, trades, nav)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("→", d)
    if not a.no_report:
        from qvreports.build import build
        print("report:", build(d))
    return 0


def _latest():
    ds = sorted((p for p in RUNS.glob("*") if (p / "summary.json").exists()),
                key=lambda p: p.stat().st_mtime)
    if not ds:
        sys.exit("runs/ 里还没有结果，先跑一个策略")
    return ds[-1]


def cmd_report(a):
    from qvreports.build import build
    p = _latest() if a.run in (None, "latest") else Path(a.run)
    if not p.exists():
        p = RUNS / a.run
    print(build(p))
    return 0


def cmd_daily(a):
    from qvlive import daily
    return daily.run(dry=a.dry, budget=a.budget)


def cmd_ic(a):
    try:
        import qlib  # noqa: F401
    except ImportError:
        import os
        import subprocess
        py = os.path.expanduser("~/.venv-qlib/bin/python")
        if not os.path.exists(py):
            sys.exit("没有 qlib：用 ~/.venv-qlib/bin/python qv.py ic")
        cmd = [py, str(ROOT / "qv.py"), "ic", "--start", a.start, "--end", a.end]
        if a.out:
            cmd += ["--out", a.out]
        if a.uri:
            cmd += ["--uri", a.uri]
        raise SystemExit(subprocess.call(cmd))
    from qvresearch import ic
    return ic.run(start=a.start, end=a.end, out=a.out, uri=a.uri)


def cmd_signal(a):
    from qvlive.paper import signal
    kw = parse_set(a.set)
    print(json.dumps(signal(**kw), ensure_ascii=False, indent=1))
    return 0


def cmd_paper(a):
    from qvlive.paper import status, update
    kw = parse_set(a.set)
    out = status() if a.status else update(**kw)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def cmd_ipo(a):
    from qvlive.ipo import main as ipo_main
    argv = []
    if a.date:
        argv += ["--date", a.date]
    if a.no_refresh:
        argv.append("--no-refresh")
    if a.json:
        argv.append("--json")
    return ipo_main(argv)


def main():
    ap = argparse.ArgumentParser(prog="qv")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list")
    p.set_defaults(fn=cmd_list)

    for nm in ("run", "bt"):
        p = sub.add_parser(nm)
        p.add_argument("strategy")
        p.add_argument("--set", action="append", default=[], help="k=v，可多次")
        p.add_argument("--no-report", action="store_true")
        p.set_defaults(fn=cmd_run)

    p = sub.add_parser("report")
    p.add_argument("--run", default="latest")
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("daily")
    p.add_argument("--dry", action="store_true")
    p.add_argument("--budget", type=int, default=0, help="本次最多抓多少只分钟的增量，0=不限")
    p.set_defaults(fn=cmd_daily)

    p = sub.add_parser("paper")
    p.add_argument("--set", action="append", default=[], help="k=v，可多次")
    p.add_argument("--status", action="store_true")
    p.set_defaults(fn=cmd_paper)

    p = sub.add_parser("signal")
    p.add_argument("--set", action="append", default=[], help="k=v，可多次")
    p.set_defaults(fn=cmd_signal)

    p = sub.add_parser("ipo")
    p.add_argument("--date", default=None, help="申购日 YYYY-MM-DD，默认今天")
    p.add_argument("--no-refresh", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_ipo)

    p = sub.add_parser("ic")
    p.add_argument("--start", default="2021-01-01")
    p.add_argument("--end", default="2026-12-04")
    p.add_argument("--out", default=None)
    p.add_argument("--uri", default=None)
    p.set_defaults(fn=cmd_ic)

    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
