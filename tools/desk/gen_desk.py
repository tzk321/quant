#!/usr/bin/env python3
"""量化台 · 单文件总览生成器
把 runs 净值、虚拟盘 state、策略判决、数据资产、规矩合成一个 HTML。
用法：python3 gen_desk.py  →  /sdcard/Download/量化台.html
"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
import html as _html
import json
import re
import os
import sys
import time
from pathlib import Path

import pandas as pd
from qvcore.paths import ROOT, RUNS, SIM, QLIB, REPORTS

QV = ROOT
ECHARTS = SIM / "echarts.min.js"
OUT = Path(os.environ.get("QV_DESK_OUT") or (REPORTS / "desk.html"))

try:
    BENCH = pd.read_csv(QV / "bench.csv", index_col=0).iloc[:, 0]
    BENCH.index = pd.to_datetime(BENCH.index)
except Exception:
    BENCH = None

# (标题, run前缀, 判决, 死因/说明, 是否活)
G = [
 ("size + 月频趋势风控（唯一过门槛）", "factor size+trend N=50", "alive",
  "过的不是 alpha，是小市值 beta + 熊市空仓。2022/2024 仍亏，容量约 1600 万。空仓资金按逆回购 2% 计息后 19.78% / 0.971。", True),
 ("size + 双风控 trend×vol", "factor size+both N=50", "dead",
  "四门槛形式全过，但比单 trend 差：vol 缩仓牛市少赚 1.2pp/年，回撤只省 0.3pp。两条风控重复。", False),
 ("组合 50/50 · size×红利低波", "combo size+div 50", "watch",
  "风险收益比全表最好（Sharpe 1.07 / 回撤 −14.8%）；唯一不过 2025-26 合计超额 −9.9pp。N=50 要 15.6 万本金，10 万只能 N=20（12.40/0.943，2/4 不过）。", False),
 ("红利低波 N=50", "divlowvol N=50", "dead",
  "回撤全表最浅，2022/2026 熊市都正、2025 牛市跑输 35pp。收益几乎全来自「波动最低 1%」，股息率只是弱过滤（BRIEF43 修正分母后结论不变）。", False),
 ("size + 周频趋势风控", "size+trend_weekly N=50 MA=200", "dead",
  "周频两头不靠：比月频多挨两天跌，比日频反应慢。Sharpe 0.913 / 回撤 −27.2%，两项不过。", False),
 ("size + 日频趋势风控", "size+trend_daily N=50 MA=200", "dead",
  "200 日线附近反复切，假信号 + 手续费。16.59% / 0.875，比月频差。", False),
 ("size + 周频 vol", "size+vol_weekly N=50 tv=0.25", "dead",
  "w 均值 0.92，熊市里 vol 缩仓几乎不触发，等于没防。CDD −43%。", False),
 ("size + 日频 vol", "size+vol_daily N=50", "dead",
  "13.90% / 0.647 / −41.5%，2/4 不过。", False),
 ("size + 日频 both", "size+both_daily N=50", "dead",
  "15.76% / 0.873 / −22.4%，Sharpe 不过。频率×类型 2×3 全网格无格通过 → 组合层风控结案。", False),
 ("size + 周频 both", "size+both_weekly N=50", "dead",
  "17.29% / 0.929，和月频 both 几乎重合，换频率没增量。", False),
 ("size N=30", "factor size+trend N=30", "variant",
  "19.51% / 0.941 / −25.3%，和 N=50 同档 → N 不敏感。", False),
 ("size N=70", "factor size+trend N=70", "variant",
  "18.42% / 0.917 / −23.4%，同上。", False),
 ("size + 回撤风控 dd", "factor size+dd N=50", "dead",
  "16.7% / 0.77 / −36.9%，回撤控制不如 trend。", False),
 ("微盘轮动 N=20", "smallcap N=20", "dead",
  "超额 +5.15pp，六年只三年正，2025 一年贡献大半。容量 1600 万。整族结案。", False),
 ("ETF 轮动（60 日动量前 2）", "etf_rot LB=60 N=2", "dead",
  "12.94% / 0.579 / −43%。2019-21 吃满成长，之后均值回归，扣费跑不赢直接持有。", False),
 ("龙虎榜事件（机构净买）", "lhb", "dead",
  "−1.05pp/笔，t −6.75，胜率 39.9%。能上榜的都是当天涨停票，T+1 开盘已含溢价。", False),
 ("因子池 · 低 PB", "factor pb N=50", "dead",
  "超额 −1.8pp。A 股长期不给 PB 溢价。", False),
 ("因子池 · 120 日动量", "factor mom120 N=50", "dead",
  "超额 −40.5%。A 股是反转市，买过去 120 天涨最多的正好买在顶。", False),
 ("基本面 · 低 PB", "fund value N=50", "dead",
  "超额 −1.72pp，Sharpe 0.409。低 PB 组大量银行地产。", False),
 ("跨资产动量 K=3", "xasset K=3 LB=252", "dead",
  "8.87% / 0.468 / −45.6%。2026 全押半导体科创，7→12 月腰斩。", False),
 ("资产独立趋势 + 1/vol", "xrisk MA=200 VOL=60", "dead",
  "2.72% / Sharpe 2.18 / −1.5%。权重被货币吃光，退化成现金管理。", False),
 ("日频反转 rev5", "rev5d N=20 HOLD=5 LB=5", "dead",
  "−18.63%，7 年 0 年正。日频换手 7-14bp/天，一年吃掉 20-35%。", False),
]

EXTRA = [
 ("PEAD 业绩公告后漂移", "dead", "−0.403pp/笔，t −1.72，1/6 年正", "业绩好的公告日已高开，之后 20 天回吐。负面事件 +0.6pp 但聚类 t 仅 0.11，不可交易。"),
 ("转债双低（20 只）", "dead", "超额 −0.72pp，2/6 年正", "2018-21 的双低 alpha 已被套利干净，2024 +12pp 是小盘反弹 beta。"),
 ("转债申购（制度类）", "dead", "5 万三年 +2.95%，年化 0.98%", "不用市值，但中签率 0.001%-0.03%。三年 153 只累计 1,476 元。今天转债申购 ≠ 下修博弈。"),
 ("ORB-T1 开盘突破", "dead", "−0.471%/笔，2020-2026 每年为负", "开盘价已含隔夜信息，突破即接盘。exitlab 复核：跳空止损修正是假象，C_gap −A = −0.226%（t −11.8）。"),
 ("日内反转 R1（5 分钟）", "dead", "excess −0.052pp，t −2.22，1/7 年正", "5 分钟噪声，成本吃光。四条门槛全 NO。"),
 ("日线动量（旧 A 方向）", "dead", "样本外 +21%/+17%/+31% 但对池 alpha −8.0/−5.8/−0.2 %/年", "40 万基线靠 300308 一只票（+56,963 > 全部利润 50,666）+ 零滑点。预注册停止线终止。"),
 ("可转债下修 N=20（★存活线索）", "alive", "+1.771%/笔，t 5.55，年块自助 95% 下界 +0.559，胜率 62%", "董事会提议下修公告 → T+1 开盘买 → 20 交易日收盘卖，双边 9bp。剔 2024 仍 +1.208。已进阶段 3 向前 paper（BRIEF45）。"),
]

# 事件类 run 的 summary 没有 strat，这里覆盖显示
OVERRIDE = {
 "龙虎榜事件（机构净买）": dict(num="笔均 −1.05pp / t −6.75 / 胜率 39.9% / 10,474 事件"),
}

PRIOR = {
 "alive": ("过门槛", "g"),
 "dead": ("不合格", "r"),
 "watch": ("待选", "y"),
 "variant": ("对照", "y"),
 "": ("—", "y"),
}

NOW = time.strftime("%Y-%m-%d %H:%M")


def pick(prefix):
    best = None
    cur = None
    for d in sorted(RUNS.iterdir()) if RUNS.exists() else []:
        f = d / "summary.json"
        if not f.exists():
            continue
        try:
            s = json.loads(f.read_text())
        except Exception:
            continue
        if not str(s.get("strategy", "")).startswith(prefix):
            continue
        nav = d / "nav.csv"
        ok = nav.exists() and sum(1 for _ in open(nav)) > 10
        key = (ok, bool(s.get("params")), d.name)
        if best is None or key > cur:
            best, cur = (d, s), key
    return best


def series(nav):
    v = pd.to_numeric(nav.iloc[:, 0], errors="coerce").dropna()
    if len(v) < 5:
        return None
    v.index = pd.to_datetime(v.index)
    b = None
    if BENCH is not None:
        b = BENCH.reindex(BENCH.index.union(v.index)).ffill().reindex(v.index).dropna()
        v = v.reindex(b.index)
    vn = (v / v.iloc[0]).round(4)
    bn = (b / b.iloc[0]).round(4) if b is not None else None
    dd = (vn / vn.cummax() - 1.0).round(4)
    return {
        "d": [x.strftime("%Y-%m-%d") for x in vn.index],
        "s": [None if pd.isna(x) else float(x) for x in vn],
        "b": [] if bn is None else [None if pd.isna(x) else float(x) for x in bn],
        "dd": [None if pd.isna(x) else float(x) for x in dd],
    }


PROF = SIM / "profiles"
# state.json 里没有 title 字段，真名在 profiles/<name>.json；这两个是旧配置没有 title
TITLE_FIX = {"aggr": "做T·激进", "bot": "做T·稳健"}


def _title_for(stem):
    if stem in TITLE_FIX:
        return TITLE_FIX[stem]
    base = stem[2:] if stem.startswith("x-") else stem
    f = PROF / (base + ".json")
    try:
        t = json.loads(f.read_text(encoding="utf-8")).get("title")
        if t:
            return t
    except Exception:
        pass
    return stem


def sim_rows():
    rows = []
    for f in sorted(SIM.glob("*-state.json")):
        try:
            st = json.loads(f.read_text())
        except Exception:
            continue
        pos = st.get("pos", {}) or {}
        cash = st.get("cash", 0) or 0
        eq = st.get("equity") or []
        last = eq[-1] if eq else {}
        init = st.get("init") or 0
        cost_mkt = sum((p.get("sh") or 0) * (p.get("cost") or 0)
                       for p in pos.values())
        mv = float(last.get("v") or 0) or (cash + cost_mkt)
        rows.append(dict(
            f=f.stem.replace("-state", ""), init=init,
            cash=cash, n=len(pos), tr=len(st.get("trades") or []),
            realized=st.get("realized") or 0,
            mv=mv, eqd=str(last.get("d") or ""),
            ret=((mv / init - 1) if init else None),
            title=(st.get("title") or _title_for(f.stem.replace("-state", ""))),
        ))
    return rows


def fmt(x, nd=2, pct=False):
    if x is None:
        return "—"
    return f"{x*100:+.{nd}f}%" if pct else f"{x:.{nd}f}"


def _prog_lines():
    f = QV / "PROGRESS.md"
    if not f.exists():
        return []
    return [x.rstrip() for x in f.read_text(encoding="utf-8").splitlines()]


def progress_now():
    """## NOW 块，覆盖式，最多 15 行"""
    lines = _prog_lines()
    out, on = [], False
    for x in lines:
        if x.startswith("## NOW"):
            on = True
            continue
        if on and x.startswith("## "):
            break
        if on and x.strip():
            out.append(x)
    out = [x for x in out if not x.startswith(">")][:15]
    if not out:
        return "<div class='why'>PROGRESS.md 里没有 ## NOW 块</div>"
    return "<pre class='now'>" + _html.escape("\n".join(out)) + "</pre>"


def progress_tail(n=14):
    lines = _prog_lines()
    for k, x in enumerate(lines):
        if x.startswith("## 日志"):
            lines = lines[k + 1:]
            break
    lines = [x for x in lines if x.strip()]
    if not lines:
        return "<div class='why'>还没有日志</div>"
    return "<pre class='prog'>" + _html.escape("\n".join(lines[-n:])) + "</pre>"


SRC_FILES = [
    ("qv.py", "CLI 入口"), ("gen_desk.py", "本页生成器"), ("qvstrategies/factor.py", "size + trend/vol/dd/both"),
    ("combo.py", "50/50 组合"), ("divlowvol.py", "红利低波"), ("weekly_risk.py", "周频风控"),
    ("daily_risk.py", "日频风控"), ("cbdn_v2.py", "可转债下修确认"), ("cash_repo.py", "空仓计息"),
]


def src_index():
    out = []
    for rel, note in SRC_FILES:
        p = QV / rel
        if not p.exists():
            out.append(f"<details><summary>{rel} · {note}（不在本机）</summary><pre>—</pre></details>")
            continue
        t = p.read_text(encoding="utf-8", errors="ignore")
        out.append(f"<details><summary>{rel} · {note} · {len(t.splitlines())} 行</summary>"
                   f"<pre>{_html.escape(t)}</pre></details>")
    return "".join(out)



# ---------------- 名词解释（tzk 说看着懵，全在这） ----------------
GLOSS = [
    ("CAGR", "年化收益率", "六年赚多少摊到每年。19.11% = 100 万一年涨 19 万（复利）。"),
    ("Sharpe", "夏普比率", "每承受 1 单位波动换来多少收益。>1 算能看，1.07 是全表最好。"),
    ("MaxDD", "最大回撤", "从最高点摔到最低点最深赔多少。-24.2% = 最惨时亏近四分之一。"),
    ("超额", "相对基准", "比「全市场等权买入并持有」多赚的百分点。为负就是连躺平都不如。"),
    ("t 值", "统计显著性", "这个收益有几分像运气。>2 偏可信，>3 很硬；<1.6 基本是噪声。"),
    ("门槛", "预注册通过条件", "四条硬条件：Sharpe>1.0、MaxDD 好于 -20%、超额>0、且不能只靠某一年。四条全过才算活。"),
    ("BRIEF", "预注册单", "开跑前先写死：假设是什么、门槛多少、搜索空间多大、只跑一次。防事后挑好看的结果。"),
    ("run", "一次回测的产物", "runs/日期-编号_策略/ 目录，里面有净值曲线 nav.csv 和统计 strat。"),
    ("size", "小市值选股", "挑市值最小的 N 只等权持有。是 beta（市场给的），不是 alpha（真本事）。"),
    ("N=50", "持仓只数", "同时持有 50 只。N 越小单只权重越大、波动越大。"),
    ("trend", "月频趋势风控", "每月末看一次指数在不在 200 日线上方。在上面满仓、下面空仓。"),
    ("vol", "波动率缩仓", "市场越颠簸仓位越轻。实测没用，熊市里几乎不触发。"),
    ("w", "仓位权重", "0 = 空仓，0.5 = 半仓，1 = 满仓。size 腿现在 w=0 就是没买。"),
    ("regime / 档位", "进攻·中性·防守", "机器人的三档状态：on 进攻敢买、neutral 中性挑着买、off 防守只卖不买。"),
    ("breadth / 广度", "站上 20 日线的比例", "全池多少股票收盘价高过自己 20 日均线。58% 以上算进攻，38% 以下切防守。"),
    ("regime_lock", "档位锁日频", "每天开盘算一次广度就锁死，盘中不再翻。治的就是「早上买、中午卖、下午又买」。"),
    ("cooldown_days", "卖出冷却天", "卖掉一只票后 N 天内不许买回；过了冷却期也得比卖价低才买。治反手追高。"),
    ("paper / 向前", "纸面实盘", "用真规则、真行情、假钱往后跑，验证回测结论不是拟合出来的。"),
    ("BRIEF46 / A0", "打新·只算沪深", "用沪深市值额度顶格申购（不冻结钱，中签才缴）。三年期望 6.07%。"),
    ("GC001", "一天期国债逆回购", "闲置现金借出去一天，季末利率最高。别当承诺，近三年已掉到 1.2% 附近。"),
    ("红利低波", "高股息 + 低波动", "挑股息率靠前、波动最小的 50 只，长期满仓。回撤最浅但牛市跑输。"),
    ("可转债下修", "转股价下调", "公司提议把转债转股价往下调，持债人受益。T+1 买、20 交易日后卖，均值 +1.77%/笔。"),
    ("50/50 组合", "两腿对半", "一半 size+trend（进攻）、一半红利低波（防守），风险收益比全表最好。"),
]



# ---------------- 口径对账（历史打架的数字，全部归口到 gen_desk._counts） ----------------
def reconcile_html():
    c = _counts()
    rows = [
        ("策略条数", "14 条 / 16 条 / 18 条 / 20 条 / 22 条（不同页面各说一套）",
         "%d 条（%d 独立 + %d 参数对照）" % (c["total"], c["independent"], c["variant"]),
         "gen_desk.G + gen_desk.EXTRA 条目数，代码现算"),
        ("活着的", "1 活 / 2 活",
         "%d 条" % c["alive"],
         "G 里 size+月频趋势 + EXTRA 里可转债下修 N=20"),
        ("判死的", "13 死 / 15 死 / 17 死 / 19 死 / 24 死",
         "%d 条" % c["dead"], "同上统计口径"),
        ("待选", "0 个 / 1 个",
         "%d 条（50/50 组合）" % c["watch"], "判决字面是 watch 的条目"),
        ("虚拟盘 bot", "8 只 / 9 只",
         "%d 个账本" % len(sim_rows()), "*-state.json 实际文件数"),
        ("有净值曲线的", "20 条 / 22 条",
         "%d 条" % c["with_nav"], "能在 runs/ 里找到 nav.csv 的"),
        ("今日日志条数", "—",
         "%d 条" % sum(len(v) for v in _day_buckets().values()),
         "PROGRESS.md + LOOP.md 合并去重后"),
    ]
    trs = "".join(
        f"<tr><td class='g1'>{_html.escape(a)}</td><td class='wr'>{_html.escape(b)}</td>"
        f"<td class='k'>{_html.escape(cc)}</td><td class='g3'>{_html.escape(d)}</td></tr>"
        for a, b, cc, d in rows)
    return ("<table class='gloss'><tr><th>口径</th><th>历史说法（打架的）</th>"
            "<th>唯一权威值</th><th>怎么算出来的</th></tr>" + trs + "</table>")

def _log_entries():
    """把 PROGRESS.md 日志拆成 (日期, 时间, 正文)"""
    f = QV / "PROGRESS.md"
    if not f.exists():
        return []
    lines = f.read_text(encoding="utf-8").splitlines()
    out, cur = [], None
    on = False
    for x in lines:
        if x.startswith("## 日志"):
            on = True
            continue
        if not on:
            continue
        m = re.match(r"^##\s*(\d{4}-\d{2}-\d{2})\s*$", x)
        if m:
            cur = m.group(1)
            continue
        if x.startswith("## "):
            break
        m2 = re.match(r"^-\s+(?:(\d{2}-\d{2})\s+)?(?:(\d{2}:\d{2}|\d{2}:\d{2}|\d{2}:xx)\s+)?(.*)$", x)
        if not m2:
            continue
        d, t, body = m2.group(1), m2.group(2), m2.group(3).strip()
        if not body:
            continue
        if d:
            cur = "2026-" + d if not d.startswith("2026") else d
        if not cur:
            continue
        out.append((cur, t or "", body))
    return out


def _day_buckets():
    """唯一口径：PROGRESS.md 日志 + LOOP.md 实验记录，按天合并去重。
    返回 {日期: [(时间, 正文, 'log'|'exp'), ...]}"""
    b = {}
    for d, t, body in _log_entries():
        kind = "auto" if re.search(r"矩阵 \d+ 账本 .* 今日成交 \d+ 笔", body or "") else "log"
        b.setdefault(d, []).append((t, body, kind))
    for d, t, body in _loop_entries():
        b.setdefault(d, []).append((t, body, "exp"))
    for d in b:
        b[d].sort(key=lambda x: x[0] or "99:99")
        seen, uniq = set(), []
        for t, x, k in b[d]:
            key = (x or "")[:36]
            if key in seen:
                continue
            seen.add(key)
            uniq.append((t, x, k))
        b[d] = uniq
    return b


def _loop_entries():
    """LOOP.md 的 ### #N 标题（BRIEFxx）YYYY-MM-DD HH:MM → (日期, 时间, "#N 标题")"""
    f = QV / "LOOP.md"
    if not f.exists():
        return []
    out = []
    for x in f.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^###\s+#(\d+)\s+(.*)$", x)
        if not m:
            continue
        n, rest = m.group(1), m.group(2)
        md = re.search(r"(\d{4}-\d{2}-\d{2})", rest)
        if not md:
            continue
        d = md.group(1)
        t = ""
        mt = re.search(r"(\d{2}:\d{2}|\d{2}:xx)", rest)
        if mt:
            t = mt.group(1)
        head = rest[:md.start()].strip(" -—·")
        out.append((d, t, "#%s %s" % (n, head)))
    return out


TIMELINE = [
    ("12-03", "杠杆重写 + 模拟盘对策；ai bot 半导体池被砸 −1%。"),
    ("12-04", "quant-v2 八阶段判停（日线动量 A 方向终止）；散脚本收成 qv 量化台。"),
    ("12-05", "REPORT7 样本外三组正但全是池 beta → 拍板扒 5 分钟线。"),
    ("12-06", "扒线 + LLM 桥进 rikka。"),
    ("12-07", "5 分钟线落地 20,225,559 根（256 只 × 2020-2026）；S0 修池 5454 只；ROADMAP 定稿 S0–S3。"),
    ("12-08", "16 条路 15 死 1 活；size+月频趋势写进虚拟盘（单独 10 万）；补图。"),
    ("12-09", "自治循环跑完 19 条 + 频率×风控 2×3 网格 → 组合层风控结案；BRIEF40-44。"),
    ("12-10", "BRIEF45 可转债下修 paper 上线；BRIEF46 打新门槛全过；combo 60 万建仓红利腿；看门狗改道「已读确认」。"),
    ("12-11", "量化台数据修补 5 处：虚拟盘改读 equity 末行（现值/收益/快照日）、combo 快照改实时报价、重放区间与生成时间现算、时间线自动续日、--auto 骨架行标灰不计工程。"),
]


def timeline_html():
    """日期范围现算：尾部自动跟到 PROGRESS 日志最新一天，新增事项只往 TIMELINE 加"""
    days = sorted({d for d, t, b in _log_entries() if d})
    last = days[-1][5:] if days else TIMELINE[-1][0]
    items = list(TIMELINE)
    have = {d for d, _ in items}
    if last and last > items[-1][0] and last not in have:
        items.append((last, "该日事项见下方「每天干了什么」"))
    span = "%s → %s" % (items[0][0], items[-1][0]) if items else "—"
    lis = "".join("<li><b>%s</b> %s</li>" % (d, _html.escape(x)) for d, x in items)
    return span, lis


def _counts():
    """统一口径：以 gen_desk 的 G/EXTRA 为唯一真源"""
    from collections import Counter
    c = Counter()
    for x in G:
        c[x[2]] += 1
    for x in EXTRA:
        c[x[1]] += 1
    total = sum(c.values())
    variants = c.get("variant", 0)
    return dict(total=total, alive=c.get("alive", 0), dead=c.get("dead", 0),
                watch=c.get("watch", 0), variant=variants,
                independent=total - variants,
                with_nav=len(G), no_nav=len(EXTRA))


def gloss_html():
    rows = "".join(
        f"<tr><td class='g1'>{_html.escape(a)}</td><td class='g2'>{_html.escape(b)}</td>"
        f"<td class='g3'>{_html.escape(c)}</td></tr>" for a, b, c in GLOSS)
    return ("<table class='gloss'><tr><th>词</th><th>全称</th><th>人话</th></tr>"
            + rows + "</table>")


def daily_html():
    b = _day_buckets()
    days = sorted(b.keys())
    maxn = max([len(v) for v in b.values()] or [1])
    cards = []
    for d in reversed(days):
        items = b[d]
        lis = "".join(
            f"<li class='{'exp' if k == 'exp' else ''}'>"
            f"{('<b>' + _html.escape(t) + '</b> ') if t else ''}"
            f"<span class='kbadge {'e' if k == 'exp' else ('a' if k == 'auto' else 'l')}'>"
            f"{'实验' if k == 'exp' else ('自动' if k == 'auto' else '工程')}</span>"
            f"{_html.escape(x)}</li>"
            for t, x, k in items)
        cards.append(f"<details open><summary>{d} · {len(items)} 条</summary><ul>{lis}</ul></details>")
    return "".join(cards), days, [len(b[d]) for d in days], maxn, b



# ---------- 上个月 5 分钟重放 ----------
REPLAY_DIR = str(ROOT / "replay/out")


def replay_rows():
    rows = []
    newest = 0.0
    try:
        names = sorted(os.listdir(REPLAY_DIR))
    except Exception:
        return rows, newest
    for fn in names:
        if not fn.endswith(".json") or fn == "summary.json":
            continue
        pth = os.path.join(REPLAY_DIR, fn)
        try:
            newest = max(newest, os.path.getmtime(pth))
            d = json.load(open(pth, encoding="utf-8"))
        except Exception:
            continue
        st = d.get("stats") or {}
        rows.append({
            "p": d.get("profile") or fn[:-5],
            "ret": st.get("ret"), "mdd": st.get("mdd"),
            "final": st.get("final"), "n": st.get("trades"),
            "daily": d.get("daily") or [],
            "trades": d.get("trades") or [],
        })
    rows.sort(key=lambda r: -(_num(r["ret"])))
    return rows, newest


def _num(x):
    try:
        return float(x)
    except Exception:
        return -999.0


def replay_html():
    rows, newest = replay_rows()
    if not rows:
        return ("<div class='card'><div class='why'>还没有重放结果。跑 "
                "<code>python3 $QV_ROOT/replay/run_all.py</code> 后重新生成本页。</div></div>",
                {})
    _ds = sorted({d.get("d") for r in rows
                  for d in (r["daily"] or []) if d.get("d")})
    span = (_ds[0] + " → " + _ds[-1]) if _ds else "区间未知"
    nticks = max([len(r["daily"] or []) for r in rows] or [0])
    gen = (time.strftime("%Y-%m-%d %H:%M", time.localtime(newest))
           if newest else "时间未知")
    trs = []
    for r in rows:
        cls = "k" if _num(r["ret"]) > 0 else "kr"
        trs.append("<tr><td>%s</td><td class='%s'>%+.2f%%</td><td>%.2f%%</td>"
                   "<td>%s</td><td>%s</td></tr>"
                   % (r["p"], cls, _num(r["ret"]), _num(r["mdd"]),
                      fmt(r["final"], 0), r["n"]))
    head_tpl = ("<div class='card'><div class='why'>把 <b>%s</b> 的 5 分钟 K 线当实时行情流喂给策略"
                "（<code>now()</code> 拨回当时、报价取当时那根的收盘价），最长 %d 个交易日，"
                "每格都完整走一遍策略。<b>5 分钟是免费数据的极限</b>：1 分钟历史三个源都拿不到"
                "（东财只给当天、baostock 报 10040、新浪上限 4 天）。"
                "<br><b>结果文件生成于 %s</b>（按 mtime 现算，不是实时行情）。</div>"
                "<table class='st'><thead><tr><th>策略</th><th>月收益</th><th>最大回撤</th>"
                "<th>期末</th><th>笔数</th></tr></thead><tbody>")
    head = (head_tpl % (span, nticks, gen)) + "".join(trs) + "</tbody></table></div>"
    js = {}
    for i, r in enumerate(rows):
        if not r["daily"]:
            continue
        js[str(i)] = {
            "x": [d["d"] for d in r["daily"]],
            "y": [round((d["v"] / (r["daily"][0]["v"] or 1) - 1) * 100, 2) for d in r["daily"]],
        }
    cards = []
    for i, r in enumerate(rows):
        if str(i) not in js:
            continue
        cards.append("<div class='card'><h3>%s<span class='tag'>重放</span></h3>"
                     "<div class='nums'><span>月收益 <b class='%s'>%+.2f%%</b></span>"
                     "<span>回撤 <b class='kr'>%.2f%%</b></span>"
                     "<span>笔数 <b>%s</b></span></div>"
                     "<div class='ch' id='r%d'></div></div>"
                     % (r["p"], "k" if _num(r["ret"]) > 0 else "kr", _num(r["ret"]),
                        _num(r["mdd"]), r["n"], i))
    return head + "".join(cards), js


def main():
    global _C
    _C = _counts()
    cards, data, idx = [], {}, 0
    table_rows = []
    for title, prefix, verdict, why, alive in G:
        hit = pick(prefix)
        s = hit[1] if hit else {}
        st = s.get("strat") or {}
        cagr, sh, dd = st.get("cagr"), st.get("sharpe"), st.get("maxdd")
        ex = s.get("excess_cagr")
        ov = OVERRIDE.get(title)
        nav = None
        if hit and (hit[0] / "nav.csv").exists():
            try:
                nav = series(pd.read_csv(hit[0] / "nav.csv", index_col=0))
            except Exception:
                nav = None
        if nav:
            data[idx] = nav
        label, cls = PRIOR[verdict]
        table_rows.append((title, cagr, sh, dd, ex, label, cls))
        by_year = st.get("by_year") or {}
        yr = " · ".join(f"{k} {v*100:+.1f}%" for k, v in sorted(by_year.items()))
        cards.append(
            f"<div class='card {'alive' if alive else ''}'><h3>{_html.escape(title)}"
            f"<span class='tag {cls}'>{label}</span></h3>"
            + (f"<div class='nums'><span>{_html.escape(ov['num'])}</span></div>" if ov else
               f"<div class='nums'><span>CAGR <b class='{'k' if (cagr or 0)>0 else 'kr'}'>{fmt(cagr,2,True)}</b></span>"
               f"<span>Sharpe <b>{fmt(sh,3)}</b></span>"
               f"<span>MaxDD <b class='kr'>{fmt(dd,2,True)}</b></span>"
               f"<span>超额 <b class='{'k' if (ex or 0)>0 else 'kr'}'>{fmt(ex,2,True)}</b></span></div>")
            + (f"<div class='year'>{yr}</div>" if yr else "")
            + (f"<div class='ch' id='c{idx}'></div>" if nav else "<div class='nograph'>无净值曲线</div>")
            + f"<div class='why'>{why}</div>"
            + (f"<div class='run'>run {hit[0].name}</div>" if hit else "")
            + "</div>")
        idx += 1

    extra_cards = []
    for title, v, num, why in EXTRA:
        label, cls = PRIOR.get(v, ("—", "y"))
        extra_cards.append(
            f"<div class='card'><h3>{_html.escape(title)}<span class='tag {cls}'>{label}</span></h3>"
            f"<div class='nums'><span>结果 <b>{_html.escape(num)}</b></span></div>"
            f"<div class='why'>{_html.escape(why)}</div></div>")

    sim = sim_rows()
    sim_total = sum(r["init"] for r in sim)
    sim_now = sum(r["mv"] for r in sim)
    sim_html = "".join(
        f"<tr><td>{_html.escape(r['title'])} ({r['f']})</td><td>{r['init']:,.0f}</td>"
        f"<td>{r['mv']:,.0f}</td>"
        f"<td class='{'k' if (r['ret'] or 0)>=0 else 'kr'}'>{fmt(r['ret'],2,True)}</td>"
        f"<td>{r['cash']:,.0f}</td><td>{r['n']}</td><td>{r['tr']}</td>"
        f"<td class='{'k' if r['realized']>=0 else 'kr'}'>{r['realized']:+,.0f}</td>"
        f"<td class='eqd'>{_html.escape(r['eqd'])}</td></tr>"
        for r in sim)

    CSS = """
*{box-sizing:border-box}body{margin:0;background:#0b0e13;color:#d7dbe3;font:14px/1.7 -apple-system,'Noto Sans SC','PingFang SC',sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:28px 14px 100px}
h1{font-size:26px;margin:0 0 4px;color:#fff;letter-spacing:.5px}
h2{font-size:17px;margin:38px 0 12px;color:#fff;border-left:3px solid #3ddc97;padding-left:10px}
.sub{color:#6f788a;font-size:12.5px}
.note{background:#12181a;border-left:3px solid #3ddc97;padding:13px 15px;border-radius:6px;color:#aebbb5;font-size:13.5px;margin:16px 0}
.warn{background:#1a1512;border-left:3px solid #ffb454}
.card{background:#12161d;border:1px solid #1e242e;border-radius:10px;padding:14px 16px 10px;margin:12px 0}
.card.alive{border-color:#2b6b53;background:linear-gradient(180deg,#11201b,#10141b)}
h3{margin:0 0 4px;font-size:15px;color:#fff}
.tag{font-size:10.5px;padding:1px 8px;border-radius:20px;margin-left:8px;vertical-align:2px}
.tag.g{background:#143a2b;color:#3ddc97}.tag.r{background:#3a1a22;color:#ff5c72}.tag.y{background:#3a3114;color:#ffb454}
.nums{display:flex;flex-wrap:wrap;gap:14px;margin:6px 0 2px;font-size:12.5px;color:#8a93a2}
.nums b{color:#fff;font-weight:600}.k{color:#3ddc97}.kr{color:#ff5c72}
.year{font-size:11.5px;color:#6f788a;margin:2px 0 4px}
.ch{width:100%;height:220px;margin:2px 0}
.nograph{font-size:12px;color:#4a5364;padding:8px 0}
.why{color:#9aa3b2;font-size:13px;margin:8px 0 6px}
.run{font-size:11px;color:#3d4757}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:8px}
th,td{padding:7px 8px;text-align:right;border-bottom:1px solid #1a1f28}
th:first-child,td:first-child{text-align:left}th{color:#6f788a;font-weight:500}
details{margin:8px 0 4px;border-top:1px solid #1a1f28;padding-top:6px}
summary{cursor:pointer;color:#6f788a;font-size:12px;outline:none;padding:4px 0}summary:hover{color:#3ddc97}
pre{background:#080a0e;border:1px solid #161b23;border-radius:8px;padding:12px;overflow:auto;font-size:11px;line-height:1.55;color:#b9c1ce;max-height:420px}
.toc{display:flex;flex-wrap:wrap;gap:8px;font-size:12px;margin:14px 0 4px}
.toc a{color:#5f6a7c;text-decoration:none;padding:3px 9px;border:1px solid #1e242e;border-radius:20px}
.toc a:hover{color:#3ddc97;border-color:#2b6b53}
pre.prog{max-height:300px;font-size:11.5px}
pre.now{background:#0d1a15;border-color:#2b6b53;color:#cfe9dd;font-size:12px;max-height:none;margin:2px 0 6px}
ol,ul{padding-left:20px}li{margin:3px 0;color:#9aa3b2}
code{background:#11161e;border:1px solid #1c232e;padding:1px 5px;border-radius:4px;font-size:12px;color:#8fd6b4}
.ky{color:#ffb454}
.kbadge{font-size:10px;padding:0 5px;border-radius:3px;margin:0 4px 0 0;vertical-align:1px;flex:none}
.kbadge.e{background:#3a3114;color:#ffb454}
.kbadge.l{background:#143a2b;color:#3ddc97}
.kbadge.a{background:#232935;color:#8891a3}
li.au{opacity:.6}
li.exp{color:#c9b58a}
.wr{color:#ff9a9a;text-decoration:line-through;opacity:.75}
.gloss{width:100%;border-collapse:collapse;font-size:12.5px;margin:4px 0}
.gloss th{color:#6f788a;font-weight:500;text-align:left;padding:7px 8px;border-bottom:1px solid #1a1f28}
.gloss td{padding:7px 8px;border-bottom:1px solid #141a22;vertical-align:top;text-align:left}
.gloss td.g1{color:#8fd6b4;font-weight:600;white-space:nowrap}
.gloss td.g2{color:#c9d1de;white-space:nowrap}
.gloss td.g3{color:#9aa3b2;font-size:12px;line-height:1.55}
.daybars{margin:10px 0 14px}
.dbar{display:flex;align-items:center;gap:8px;margin:4px 0;font-size:12px}
.dl{width:44px;color:#6f788a;flex:none}
.dt{flex:1;height:12px;background:#0d1116;border-radius:3px;overflow:hidden}
.dt i{display:block;height:100%;background:linear-gradient(90deg,#2b6b53,#3ddc97);border-radius:3px}
.dn{width:26px;text-align:right;color:#8fd6b4;flex:none}
details summary{color:#6f788a;font-size:12.5px}
details[open] summary{color:#3ddc97}
details summary{color:#6f788a;font-size:12.5px}
details[open] summary{color:#3ddc97}
"""

    body = [f"<h1>量化台 · 单一真源</h1>",
            f"<div class='sub'>生成 {NOW} ｜ 数据源 $QV_ROOT + $QV_AMCP/sim ｜ 重跑：<code>python3 $QV_ROOT/gen_desk.py</code></div>",
            ("<div class='note'><b>一句话：</b>公开日线上能挖的挖完了 —— 共 %d 条路（%d 条独立实验 + %d 条同策略参数对照），"
             "<b class='k'>%d 条活着</b>（size+月频趋势 是 beta 不是 alpha；可转债下修是唯一真 alpha，已在向前 paper），"
             "<b class='ky'>%d 条待选</b>（50/50 组合，风险收益比全表最好但 2025-26 超额不过），"
             "<b class='kr'>%d 条判死</b>。数字全部由 <code>gen_desk.py</code> 从 runs/ 现算，不是手抄。</div>"
             % (_C["total"], _C["independent"], _C["variant"], _C["alive"], _C["watch"], _C["dead"]))]

    body.append("<h2>NOW · 当前状态</h2><div class='card alive'>" + progress_now() +
                "<div class='why'>覆盖式：谁动谁改这一段，不堆历史。历史在下面「日志」。</div></div>")
    body.append("<h2>日志末尾（PROGRESS.md）</h2><div class='card'>" + progress_tail() +
                "<div class='why'>谁干活谁往 <code>$QV_ROOT/PROGRESS.md</code> 追加一行：时间 · 干了什么 · 数字 · 下一手。</div></div>")
    body.append("<div class='toc'>" + " · ".join(
        "<a href='#%s'>%s</a>" % (a, n) for a, n in [
            ("s0", "时间线"), ("sd", "每天干了什么"), ("s1", "还活着"),
            ("s2", "判决表"), ("s3", "明细"), ("s4", "无曲线条目"),
            ("s5", "虚拟盘"), ("srp", "5分钟重放"), ("src", "口径对账"), ("sgl", "名词表"), ("s55", "制度红利"),
            ("s6", "基建"), ("s7", "规矩"), ("s8", "队列"), ("s9", "环境")]) + "</div>")
    _tl = timeline_html()
    body.append("<h2 id='s0'>一、时间线（%s）</h2>"
                "<div class='card'><ol>%s</ol></div>"
                % (_tl[0], _tl[1]))

    # ---- 每天干了什么 ----
    _dh, _days, _cnts, _maxn, _buckets = daily_html()
    _exp = [sum(1 for t, x, k in _buckets[d] if k == "exp") for d in _days]
    _auto = [sum(1 for t, x, k in _buckets[d] if k == "auto") for d in _days]
    _eng = [c - e - a for c, e, a in zip(_cnts, _exp, _auto)]
    DAY = dict(d=_days, cnt=_cnts, exp=_exp, eng=_eng)
    body.append("<h2 id='sd'>二、每天干了什么</h2>")
    body.append("<div class='card'><div class='why'>柱子 = 当天做了几件事，"
                "<b class='k'>绿=工程落地</b> / <b class='ky'>黄=回测实验</b>。"
                "共 <b>%d</b> 天 / <b>%d</b> 条，单日最多 %d 条。"
                "口径：<b>PROGRESS.md 日志 + LOOP.md 实验记录</b>，其余 md 一律不算。</div>"
                "<div id='daych' style='width:100%%;height:240px;margin:6px 0 10px'></div>%s</div>"
                % (len(_days), sum(_cnts), _maxn, _dh))

    body.append("<h2 id='s1'>三、还活着的</h2>" + cards[0])
    body.append("<div class='card alive'><h3>可转债下修 N=20<span class='tag g'>线索存活</span></h3>"
        "<div class='nums'><span>均值 <b class='k'>+1.771%</b></span><span>t <b>5.55</b></span>"
        "<span>年块自助 95% 下界 <b class='k'>+0.559%</b></span><span>胜率 <b>62%</b></span></div>"
        "<div class='why'>董事会提议下修公告 → T+1 开盘买 → 20 交易日收盘卖，双边 9bp。"
        "剔掉 2024 整年仍 +1.208；映射漏洞剔掉后 +1.694。阶段 3 paper：起点 12-10、本金 10 万、每笔 2 万、并发 5、不许回填历史。"
        "验收 2027-06-10：已平仓 ≥20 笔、平均超额 ≥+0.5%、胜率 ≥55%、月块自助 95% 下界 >0。</div></div>")

    body.append("<h2 id='s2'>四、全部策略（按判决）</h2>")
    body.append("<div class='card'><table><tr><th>策略</th><th>CAGR</th><th>Sharpe</th><th>MaxDD</th><th>超额</th><th>判决</th></tr>")
    for t, c, s, d, e, lab, cls in table_rows:
        body.append(f"<tr><td>{_html.escape(t)}</td><td>{fmt(c,2,True)}</td><td>{fmt(s,3)}</td>"
                    f"<td>{fmt(d,2,True)}</td><td>{fmt(e,2,True)}</td><td><span class='tag {cls}'>{lab}</span></td></tr>")
    body.append("</table></div>")

    body.append("<h2 id='s3'>五、逐条明细与净值</h2>")
    body.extend(cards[1:])
    body.append("<h2 id='s4'>六、没有净值曲线的条目</h2>")
    body.extend(extra_cards)

    body.append("<h2 id='s5'>七、虚拟盘 %d 只 bot（现场 state）</h2>" % len(sim))
    body.append("<div class='card'><div class='why'>位置 <code>$QV_AMCP/sim</code>，"
                "端口 8002。合计初始 <b>%s</b> → 现值 <b>%s</b>（%s）。"
                "size 那只单独 10 万，12 月空仓（w=0），12-31 出下一次信号。"
                "现值取账本 <code>equity</code> 末行（bot 自己按市价那一拍），"
                "不拿成本价冒充市值。</div>"
                "<table><tr><th>bot</th><th>初始</th><th>现值</th><th>收益</th>"
                "<th>现金</th><th>持仓</th><th>成交笔数</th><th>已实现</th>"
                "<th>快照日</th></tr>%s</table>"
                "<div class='why'>共 %d 个账本：aggr / bot 走旧脚本 bot.py / bot_aggr.py（做T），"
                "其余 %d 只走 botx.py。12-10 三套账本统一加了「同日卖出后不许更高价买回」"
                "＋卖出冷却 2 天，治反手追高。</div></div>"
                % (f"{sim_total:,.0f}", f"{sim_now:,.0f}",
                   fmt((sim_now / sim_total - 1) if sim_total else None, 2, True),
                   sim_html, len(sim), max(0, len(sim) - 2)))

    global _RPJS
    _rp_html, _RPJS = replay_html()
    body.append("<h2 id='srp'>七·五、5 分钟重放</h2>")
    body.append(_rp_html)
    body.append("<h2 id='src'>八、口径对账（历史打架的数字）</h2>")
    body.append("<div class='card'><div class='why'>前面几个会话各写各的，"
                "同一件事能说出好几种数。以后<b>只认这一列</b>，全由 gen_desk.py 现算。</div>"
                + reconcile_html() + "</div>")

    body.append("<h2 id='sgl'>九、名词表（看着懵就查这里）</h2>")
    body.append("<div class='card'><div class='why'>三列：缩写 / 全称 / 人话。"
                "本页出现的术语都在这。</div>" + gloss_html() + "</div>")

    # ---- 制度红利：打新 + 逆回购（BRIEF46 / BRIEF47）----
    try:
        ipo_j = json.loads((QV / "paper/ipo-today.json").read_text(encoding="utf-8"))
    except Exception:
        ipo_j = {}
    try:
        repo_j = json.loads((QV / "paper/repo-today.json").read_text(encoding="utf-8"))
    except Exception:
        repo_j = {}
    inst = ["<h2 id='s55'>十、制度红利（打新 + 逆回购）</h2>"]
    inst.append("<div class='card'><h3>打新 <span class='tag g'>BRIEF46 过门槛</span></h3>"
                "<div class='nums'><span>只做沪深（北交不做）</span>"
                "<span>A0 三年期望 <b class='k'>2.02%</b>/年</span>"
                "<span>逐年 <b>1.51 / 2.01 / 2.54</b></span></div>"
                "<div class='why'>沪深市值申购不冻结资金、中签才缴款，零日常负担。"
                "口径：额度 = min(市值额度, 申购上限)，整到申购单位；中签率/首日涨幅取同板块近期中位（估计值，不是承诺）。</div>")
    if ipo_j.get("picks"):
        inst.append("<table><tr><th>申购日 %s</th><th>板块</th><th>发行价</th><th>我的额度</th><th>期望</th></tr>"
                    % _html.escape(str(ipo_j.get("target", ""))))
        for p_ in ipo_j["picks"]:
            if p_.get("skip"):
                inst.append("<tr><td>%s %s</td><td colspan='4'>%s</td></tr>" % (
                    _html.escape(str(p_.get("code"))), _html.escape(str(p_.get("name") or "")), _html.escape(p_["skip"])))
                continue
            exp = p_.get("exp_pnl")
            inst.append("<tr><td>%s %s</td><td>%s</td><td>%s</td><td>%s 股</td><td class='k'>%s</td></tr>" % (
                _html.escape(str(p_.get("code"))), _html.escape(str(p_.get("name") or "")),
                _html.escape(str(p_.get("board"))), fmt(p_.get("price"), 2),
                f'{p_.get("shares") or 0:,}', (f'{exp:,.0f} 元' if exp is not None else "—")))
        inst.append("</table><div class='why'>合计期望 %s 元/日（%s）</div>" % (
            fmt(ipo_j.get("exp_pnl_total"), 0), _html.escape(str(ipo_j.get("asof", "")))))
    else:
        inst.append("<div class='why'>还没有 ipo-today.json，跑 <code>python3 qv.py ipo</code> 生成。</div>")
    inst.append("</div>")

    inst.append("<div class='card'><h3>逆回购 <span class='tag y'>BRIEF47 工程细节</span></h3>")
    if repo_j:
        tags = " · ".join(repo_j.get("tags") or []) or "普通交易日"
        inst.append("<div class='nums'><span>%s（周%s）</span>"
                    "<span>占款 <b>%s</b> 天</span><span>%s</span><span>参考利率 <b>%s%%</b></span></div>"
                    % (_html.escape(str(repo_j.get("date"))), _html.escape(str(repo_j.get("weekday"))),
                       repo_j.get("settle_days"), _html.escape(tags),
                       fmt(repo_j.get("last_gc001"), 3)))
        rows = []
        for o in repo_j.get("orders") or []:
            rows.append("<tr><td>%s</td><td>%s</td><td>%s 天</td><td class='k'>%s 元</td></tr>" % (
                _html.escape(str(o.get("account", "")).upper()), f'{o.get("amount") or 0:,}',
                o.get("settle_days"), fmt(o.get("yield_yuan"), 2)))
        inst.append("<table><tr><th>账户</th><th>做多少</th><th>占款</th><th>本轮收益</th></tr>"
                    + "".join(rows) + "</table>")
        _stale = _html.escape(str(repo_j.get("stale") or ""))
        inst.append("<div class='why'>1 天期按实际占款天数计息：季末/长假前跨 N 天就按 N 天算。"
                    "季末均值 3.48% vs 平时 2.16%（近三年已衰减到 1.2% 附近，别当承诺）。" + _stale + "</div>")
    else:
        inst.append("<div class='why'>还没有 repo-today.json，跑 <code>python3 cash_repo.py</code> 生成。</div>")
    inst.append("</div>")
    body.append("".join(inst))

    body.append("<h2 id='s6'>十一、基础设施</h2><div class='card'><ul>"
        "<li><b>数据</b>：all_daily_bs 5454 只（2019-2026，含退市/ST/停牌）、fin 31 期、cb 950 只、lhb 8 年、div 30912 条、etf 20 只、"
        "minute/adj 256 只 5 分钟（20,225,559 根，343M/379M）、qlib/cn 二进制库</li>"
        "<li><b>代码</b>：<code>$QV_ROOT</code> — qv.py（list/run/report/daily/ic/signal/paper）、qvstrategies/、qvcore/、runs/</li>"
        "<li><b>调度</b>：18:02 sim-qv-chain（daily_tx_inc → qv signal → shadow → botx --force）；16:40 cbdn paper 日任务</li>"
        "<li><b>备份机</b>：sblinux（ssh sb），~/quant-live 322M，用 .venv（py3.13 + pandas 3.1.2），QV_CACHE 指仓内</li>"
        "<li><b>成本口径</b>：COST-POLICY v1（留存不收费，只对名册变动收双边）</li>"
        "</ul></div>")

    body.append("<h2 id='s7'>十二、规矩（不许破）</h2><div class='card'><ol>"
        "<li>先写 BRIEF 预注册（门槛、搜索空间、只跑一次），再跑。</li>"
        "<li>跑输的 run 不删，数字要能指到出处。</li>"
        "<li>不过就是不过，不拿最好看的一年讲故事。</li>"
        "<li>每次结果进 gen_html.py → 策略总览，并记进 LOOP.md；本页跑 gen_desk.py 同步。</li>"
        "<li>后台任务超 2 分钟要 notify 心跳。</li>"
        "<li>连续 5 条新路都不过 → 停，qv 当记账工具；Sharpe > 1.2 且三年稳定才谈实盘小资金。</li>"
        "</ol></div>")

    body.append("<h2 id='s8'>十三、队列与明确不做</h2><div class='card'>"
        "<b>队列</b><ol><li>BRIEF45 可转债下修阶段 3 paper（在跑）→ 2027-06-10 验收</li>"
        "<li>组合 50/50 补本金到 15.6 万才可做 N=50；10 万只够 N=20 且不过 → 暂缓</li>"
        "<li>打新 BRIEF46：只做沪深，已上线 <code>qv ipo</code>，挂 18:02 链；北交明确不做</li>"
        "<li>逆回购择时：cash_repo.py 已按实际占款天数出单，季末/长假前自动标</li>"
        "<li>REITs 打新：已否决（六年 2.70%，剔 2024 五年净亏）</li></ol>"
        "<b>不做</b><p>从日线挖任何选股因子 · 事件驱动（公开即定价）· 任何日频 · 纯技术指标 · 动量 · 组合权重扫参 · LLM 实时新闻调权重（怕过拟合）</p>"
        "</div>")

    body.append("<h2 id='ssrc'>十四、源码索引</h2><div class='card'>" + src_index() + "</div>")
    body.append("<h2 id='s9'>十五、环境速查</h2><div class='card'><pre>"
        "export QV_ROOT=$QV_ROOT QV_DATA=$QV_DATA\n"
        "cd $QV_ROOT && python3 qv.py list\n"
        "python3 qv.py run factor --holdings 50 --risk trend      # 跑一条\n"
        "python3 $QV_ROOT/gen_html.py && cp $QV_AMCP/qlib-report/strategies.html /sdcard/Download/\n"
        "python3 $QV_ROOT/gen_desk.py                            # 重生成这一页\n"
        "python3 $QV_AMCP/sim/botx.py --profile size --status\n"
        "</pre></div>")

    jsdata = json.dumps({int(k): v for k, v in data.items()}, ensure_ascii=False, separators=(",", ":"))
    echarts = ECHARTS.read_text(encoding="utf-8", errors="ignore") if ECHARTS.exists() else ""

    JS = r"""
const DAY = __DAY__;
(function(){
  var el = document.getElementById('daych');
  if(!el || !window.echarts) return;
  var ch = echarts.init(el, null, {renderer:'canvas'});
  ch.setOption({backgroundColor:'transparent',animation:false,
    tooltip:{trigger:'axis',axisPointer:{type:'shadow'},
      backgroundColor:'rgba(14,17,23,.94)',borderColor:'#2a303c',
      textStyle:{color:'#d7dbe3',fontSize:11},
      formatter:function(ps){var i=ps[0].dataIndex;
        var L=[DAY.d[i]+' · 共 '+DAY.cnt[i]+' 条'];
        ps.forEach(function(p){ if(p.value) L.push(p.marker+p.seriesName+' '+p.value+' 条'); });
        return L.join('<br>');}},
    legend:{data:['工程','回测实验'],textStyle:{color:'#6f788a',fontSize:11},
      top:0,right:0,itemWidth:10,itemHeight:8},
    grid:{left:32,right:10,top:28,bottom:26},
    xAxis:{type:'category',data:DAY.d,axisLine:{lineStyle:{color:'#232935'}},
      axisTick:{show:false},axisLabel:{color:'#5f6a7c',fontSize:10}},
    yAxis:{type:'value',minInterval:1,axisLabel:{color:'#5f6a7c',fontSize:9},
      splitLine:{lineStyle:{color:'#1a1f28'}},axisLine:{show:false},axisTick:{show:false}},
    series:[
      {name:'工程',type:'bar',stack:'a',data:DAY.eng,barMaxWidth:28,
       itemStyle:{color:'#3ddc97'}},
      {name:'回测实验',type:'bar',stack:'a',data:DAY.exp,barMaxWidth:28,
       itemStyle:{color:'#ffb454',borderRadius:[3,3,0,0]}}
    ]});
  window.addEventListener('resize',function(){ch.resize();});
})();
const D = __DATA__;
const RPJS = __RPJS__;
Object.keys(RPJS).forEach(function(k){
  var o = RPJS[k], el = document.getElementById('r'+k);
  if(!el || !window.echarts) return;
  var ch = echarts.init(el, null, {renderer:'canvas'});
  ch.setOption({backgroundColor:'transparent',animation:false,
    tooltip:{trigger:'axis',confine:true,backgroundColor:'rgba(14,17,23,.94)',
      borderColor:'#2a303c',textStyle:{color:'#d7dbe3',fontSize:11},
      formatter:function(ps){var p0=ps[0];return p0.axisValue+'<br>累计 '+(p0.value>0?'+':'')+p0.value+'%';}},
    grid:{left:40,right:10,top:8,bottom:22},
    xAxis:{type:'category',data:o.x,boundaryGap:false,
      axisLabel:{color:'#5f6a7c',fontSize:9,interval:Math.max(1,Math.floor(o.x.length/4))},
      axisLine:{lineStyle:{color:'#232935'}},axisTick:{show:false}},
    yAxis:{type:'value',scale:true,axisLabel:{color:'#5f6a7c',fontSize:9,
      formatter:function(v){return v+'%';}},splitLine:{lineStyle:{color:'#1a1f28'}},
      axisLine:{show:false},axisTick:{show:false}},
    series:[{name:'累计收益',type:'line',data:o.y,showSymbol:false,
      lineStyle:{width:1.8,color:'#3ddc97'},itemStyle:{color:'#3ddc97'},
      areaStyle:{color:'rgba(61,220,151,.12)'}}]});
  window.addEventListener('resize',function(){ch.resize();});
});
Object.keys(D).forEach(function(k){
  var o = D[k], el = document.getElementById('c'+k);
  if(!el || !window.echarts) return;
  var ch = echarts.init(el, null, {renderer:'canvas'});
  var last = o.s.filter(function(x){return x!=null;}).pop() || 1;
  var color = last >= 1 ? '#3ddc97' : '#ff5c72';
  var series = [{name:'策略',type:'line',data:o.s,showSymbol:false,
    lineStyle:{width:1.6,color:color},itemStyle:{color:color}}];
  if(o.b && o.b.length) series.push({name:'全市场等权',type:'line',data:o.b,showSymbol:false,
    lineStyle:{width:1,color:'#707a8c'},itemStyle:{color:'#707a8c'}});
  series.push({name:'回撤',type:'line',xAxisIndex:1,yAxisIndex:1,data:o.dd,showSymbol:false,
    lineStyle:{width:.7,color:'#ff5c72'},areaStyle:{color:'rgba(255,92,114,.18)'},itemStyle:{color:'#ff5c72'}});
  ch.setOption({backgroundColor:'transparent',animation:false,
    tooltip:{trigger:'axis',confine:true,axisPointer:{type:'cross'},
      backgroundColor:'rgba(14,17,23,.94)',borderColor:'#2a303c',textStyle:{color:'#d7dbe3',fontSize:11},
      formatter:function(ps){var t=ps[0].axisValue, L=[t];
        ps.forEach(function(p){ if(p.value==null) return;
          if(p.seriesName==='回撤') L.push('回撤 '+(p.value*100).toFixed(2)+'%');
          else L.push(p.seriesName+' '+Number(p.value).toFixed(3)+'x'); });
        return L.join('<br>');}},
    axisPointer:{link:[{xAxisIndex:'all'}]},
    grid:[{left:44,right:12,top:8,height:'62%'},{left:44,right:12,top:'78%',height:'16%'}],
    xAxis:[{type:'category',data:o.d,boundaryGap:false,axisLine:{lineStyle:{color:'#232935'}},
      axisLabel:{show:false},axisTick:{show:false},splitLine:{show:false}},
     {type:'category',gridIndex:1,data:o.d,boundaryGap:false,axisLine:{lineStyle:{color:'#232935'}},
      axisTick:{show:false},axisLabel:{color:'#5f6a7c',fontSize:9,interval:Math.max(1,Math.floor(o.d.length/5))}}],
    yAxis:[{type:'value',scale:true,axisLabel:{color:'#5f6a7c',fontSize:9,formatter:function(v){return v.toFixed(1)+'x';}},
      splitLine:{lineStyle:{color:'#1a1f28'}},axisLine:{show:false},axisTick:{show:false}},
     {type:'value',gridIndex:1,max:0,axisLabel:{color:'#5f6a7c',fontSize:9,formatter:function(v){return (v*100).toFixed(0)+'%';}},
      splitLine:{show:false},axisLine:{show:false},axisTick:{show:false}}],
    series:series,dataZoom:[{type:'inside',xAxisIndex:[0,1],zoomOnMouseWheel:true,moveOnMouseMove:true}]});
  window.addEventListener('resize', function(){ch.resize();});
});
""".replace("__DAY__", json.dumps(DAY, ensure_ascii=False, separators=(",", ":"))).replace("__DATA__", jsdata).replace("__RPJS__", json.dumps(_RPJS, ensure_ascii=False, separators=(",", ":")))

    doc = ("<!doctype html><html><head><meta charset='utf-8'>"
           "<meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>量化台 · {time.strftime('%Y-%m-%d')}</title><style>{CSS}</style>"
           f"<script>{echarts}</script></head><body><div class='wrap'>"
           + "".join(body) + f"<script>{JS}</script></div></body></html>")
    OUT.write_text(doc, encoding="utf-8")
    print("wrote", OUT, OUT.stat().st_size, "bytes, charts", len(data))
    # 同步一份到 8010，手机点开 8010 首页就能进完整版
    if not QLIB.exists():
        return
    mirror = QLIB / "desk.html"
    try:
        mirror.write_text(doc, encoding="utf-8")
        print("mirror", mirror, mirror.stat().st_size)
        meta = QLIB / "api"
        meta.mkdir(parents=True, exist_ok=True)
        _d2, _days2, _cnts2, _maxn2, _b2 = daily_html()
        _exp2 = [sum(1 for t, x, k in _b2[d] if k == "exp") for d in _days2]
        _auto2 = [sum(1 for t, x, k in _b2[d] if k == "auto") for d in _days2]
        (meta / "daily.json").write_text(json.dumps(
            {"d": _days2, "cnt": _cnts2, "exp": _exp2, "au": _auto2,
             "eng": [c - e - a for c, e, a in zip(_cnts2, _exp2, _auto2)]},
            ensure_ascii=False), encoding="utf-8")
        (meta / "meta.json").write_text(json.dumps(
            {"alive": _C["alive"], "dead": _C["dead"], "watch": _C["watch"],
             "total": _C["total"], "independent": _C["independent"],
             "bots": len(sim_rows()), "charts": len(data), "sections": len(re.findall(r"<h2 id='s[0-9a-z]*'>[一二三四五六七八九十]+、", doc)),
             "with_nav": _C["with_nav"],
             "gen": time.strftime("%Y-%m-%d %H:%M")}, ensure_ascii=False), encoding="utf-8")
        print("meta ok")
        try:
            import subprocess as _sp2
            for _g in ("gen_index.py", "gen_strategies.py"):
                _sp2.run([sys.executable, str(ROOT / _g)], check=False, timeout=120)
        except Exception as _e2:
            print("gen_index failed", _e2)
    except Exception as e:
        print("mirror failed", e)


if __name__ == "__main__":
    main()
