#!/usr/bin/env python3
"""数据清单生成与校验。

生成（改完数据后）：
  python tools/verify_manifest.py --write                   # 扫 $QV_DATA，写 data/manifest.json

校验（拿到别人的数据包 / 自己更新后）：
  python tools/verify_manifest.py                           # 缺文件=提示，截断/不连续=错误
  python tools/verify_manifest.py --strict                   # 缺文件也算错误（全量数据必须齐）
  python tools/verify_manifest.py --list-missing 30          # 列出前 30 个缺失文件
  python tools/verify_manifest.py --data /mnt/quant-data

清单为每个数据文件记录：sha256、字节数、行数、首个/末个日期。校验会报出
缺失 / 截断（行数或末日回退）/ 日期不连续（重复、倒序、>30 天空洞）/ 内容变化。
退出码：0 无错误；1 有错误；2 清单缺失。
"""
import argparse
import gzip
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qvcore.paths import DATA, ROOT  # noqa: E402

MANIFEST = ROOT / "data" / "manifest.json"
SKIP_SUFFIX = (".log", ".tmp", ".bak", ".done", ".pyc")
SKIP_NAMES = {"manifest.json", ".DS_Store"}
EXPECT_HEADER = {
    "all_daily_bs": "date,code,open,high,low,close,preclose,volume,amount,turn,tradestatus,pctChg,isST",
    "fin": ("SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,NOTICE_DATE,QDATE,BASIC_EPS,BPS,"
            "WEIGHTAVG_ROE,PARENT_NETPROFIT,TOTAL_OPERATE_INCOME,XSMLL,YSTZ,SJLTZ,ISNEW"),
}
# 时间序列（只增不减，行数/末日可以判截断）；fin 是横截面快照，行数会随退市/更正变化，只比 sha
SERIES_PREFIX = ("all_daily_bs/", "cb/day/", "etf/", "lhb/", "minute/", "div/", "ipo/", "cbdn/")
GAP_DAYS = 30


def iter_data_files(data: Path, excludes=()):
    import fnmatch
    for p in sorted(data.rglob("*")):
        if not p.is_file():
            continue
        if p.name in SKIP_NAMES or p.suffix in SKIP_SUFFIX or "__pycache__" in p.parts:
            continue
        rel = str(p.relative_to(data))
        if any(fnmatch.fnmatch(rel, pat) for pat in excludes):
            continue
        yield p


def _open_text(p: Path):
    try:
        if p.suffix == ".gz":
            return gzip.open(p, "rt", encoding="utf-8", errors="replace", newline="")
        return open(p, "r", encoding="utf-8", errors="replace")
    except OSError as e:
        raise RuntimeError(f"打不开 {p}：{e}") from e


def scan(p: Path, data: Path):
    """流式扫一遍：sha256 + 行数 + 首末日期（CSV 取第 1 列；JSONL 用正则找日期）。"""
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError as e:
        raise RuntimeError(f"读不了 {p}：{e}") from e
    rel = str(p.relative_to(data))
    entry = {"sha256": h.hexdigest(), "z": p.stat().st_size, "n": 0, "a": "", "b": ""}
    if p.suffix in (".gz", ".csv", ".jsonl", ".json", ".txt"):
        first = last = None
        dates = []
        with _open_text(p) as f:
            head = f.readline()
            lines = 0
            for line in f:
                if not line.strip():
                    continue
                lines += 1
                if rel.startswith("all_daily_bs/") and rel.endswith(".csv.gz"):
                    dates.append(line[:10])
                elif p.suffix == ".jsonl":
                    i = line.find('"')
                    if line.lstrip().startswith('{"date"'):
                        dates.append(line[line.find(":") + 2:][:10])
                last = line
            entry["head"] = head.strip()
            entry["n"] = lines
        if dates:
            entry["a"], entry["b"] = dates[0], dates[-1]
            entry["_dates"] = dates if (rel.startswith("all_daily_bs/")
                                        and rel.endswith(".csv.gz")) else None
    return entry


def build(data: Path, out: Path, excludes=()):
    t0 = time.time()
    files = {}
    for i, p in enumerate(iter_data_files(data, excludes), 1):
        e = scan(p, data)
        e.pop("_dates", None)
        e.pop("head", None)      # 表头是常量，校验时现读，不占清单体积
        files[str(p.relative_to(data))] = e
        if i % 1000 == 0:
            print(f"  {i} 个文件… {time.time() - t0:.0f}s", flush=True)
    man = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
           "count": len(files), "exclude": list(excludes), "files": files}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(man, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"写入 {out}：{len(files)} 个文件，{time.time() - t0:.1f}s")
    return 0


def check(data: Path, man_path: Path, strict=False, list_missing=0):
    if not man_path.exists():
        print(f"没有清单：{man_path}（先跑 --write）")
        return 2
    try:
        man = json.loads(man_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"清单读不了：{man_path}（{e}）")
        return 2
    expect = man["files"]
    present = {str(p.relative_to(data)): p for p in iter_data_files(data, man.get("exclude", ()))}
    missing = [k for k in expect if k not in present]
    extra = [k for k in present if k not in expect]

    print(f"数据目录 : {data}")
    print(f"清单     : {man_path}（快照 {man.get('generated')}，{man['count']} 个文件）")
    print(f"本地文件 : {len(present)}")
    if missing:
        tag = "缺失(严格)" if strict else "缺失"
        print(f"\n[{tag}] {len(missing)} 个")
        for k in missing[:list_missing or 10]:
            print(f"  - {k}")
        if not list_missing and len(missing) > 10:
            print(f"  … 其余 {len(missing) - 10} 个（--list-missing N 全部列出）")

    errors, warns, changes, gaps = [], [], [], []
    for k, p in present.items():
        e = expect.get(k)
        try:
            now = scan(p, data)
        except Exception as ex:                     # 坏文件
            errors.append(f"{k}: 读不了（{type(ex).__name__}: {ex}）")
            continue
        series = k.startswith(SERIES_PREFIX)
        trunc = False
        if e:
            if series and now["n"] < e["n"]:
                errors.append(f"{k}: 截断，行数 {now['n']} < 清单 {e['n']}")
                trunc = True
            if series and e.get("b") and now.get("b") and now["b"] < e["b"]:
                errors.append(f"{k}: 末日回退，{now['b']} < 清单 {e['b']}")
                trunc = True
            if now["sha256"] != e["sha256"] and not trunc:
                changes.append(k)
        top = k.split("/")[0]
        if top in EXPECT_HEADER and k.endswith((".csv", ".csv.gz")):
            hdr = now.get("head", "")
            exp = EXPECT_HEADER[top]
            if hdr != exp:
                errors.append(f"{k}: 表头不符（{hdr[:40]}… ≠ {exp[:40]}…）")
        if k.startswith("all_daily_bs/") and k.endswith(".csv.gz"):
            ds = now.get("_dates")
            if ds is not None:
                if len(ds) != len(set(ds)):
                    errors.append(f"{k}: 日期重复")
                if any(ds[i] >= ds[i + 1] for i in range(len(ds) - 1)):
                    errors.append(f"{k}: 日期非递增")
                for i in range(1, len(ds)):
                    try:
                        d0 = time.mktime(time.strptime(ds[i - 1], "%Y-%m-%d"))
                        d1 = time.mktime(time.strptime(ds[i], "%Y-%m-%d"))
                    except ValueError:
                        errors.append(f"{k}: 日期格式坏 {ds[i]!r}")
                        break
                    if (d1 - d0) / 86400 > GAP_DAYS:
                        gaps.append(f"{k}: {ds[i - 1]} → {ds[i]}（{(d1 - d0) / 86400:.0f} 天）")
                        break

    if extra:
        print(f"\n[清单外] {len(extra)} 个（新增/重下，跑 --write 更新清单）")
        for k in extra[:5]:
            print(f"  + {k}")
    if changes:
        print(f"\n[内容变化] {len(changes)} 个（行数与末日不短于清单，但 sha256 不同）")
        for k in changes[:10]:
            print(f"  ~ {k}")
    if gaps:
        print(f"\n[日期不连续] {len(gaps)} 个（> {GAP_DAYS} 天空洞，停牌或漏数）")
        for g in gaps[:20]:
            print(f"  ! {g}")

    print("\n汇总：")
    print(f"  文件 {len(present)} 个，其中清单内 {len(present) - len(extra)}")
    print(f"  错误 {len(errors)}，警告 {len(changes) + len(gaps)}，缺失 {len(missing)}")
    for e in errors[:20]:
        print(f"  ✗ {e}")
    if len(errors) > 20:
        print(f"  … 其余 {len(errors) - 20} 条")
    if strict and missing:
        return 1
    return 1 if errors else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="数据清单生成 / 校验")
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--write", action="store_true", help="扫描 --data 并写清单")
    ap.add_argument("--strict", action="store_true", help="缺文件也算错误")
    ap.add_argument("--list-missing", type=int, default=0, help="列出全部缺失文件名（N=上限）")
    ap.add_argument("--exclude", action="append", default=[], help="glob，可多次；写进清单，校验时同样跳过")
    a = ap.parse_args(argv)
    data = Path(a.data)
    if not data.is_dir():
        sys.exit(f"数据目录不存在：{data}（先 make data）")
    if a.write:
        return build(data, Path(a.manifest), a.exclude)
    return check(data, Path(a.manifest), a.strict, a.list_missing)


if __name__ == "__main__":
    sys.exit(main())
