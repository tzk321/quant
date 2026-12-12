# qv · A 股日频量化回测系统

一个**单口径**的 A 股日频策略回测框架。核心不是「策略多」，而是**口径唯一、结论可复现、失败要记账**。

- 回测只有一个入口：`qv.py run`（别名 `qv.py bt`），所有结论都从它出
- 成本、复权、撮合、基准、指标写死在一处（`qvcore/core.py`），改就等于改全局口径
- 每条策略结论都经过**预注册**（先写 BRIEF 固定门槛和搜索空间），不过就结案，不换参数重跑
- 数据大部分可重建：日线 baostock、财务东财、转债/分红/5 分钟线有抓取脚本；
  **ETF 与龙虎榜的数据抓取脚本不在本仓库**（`etf_rot` / `lhb` 需自备数据，见 `docs/DATA.md` §10）
- 数据入库的只有 `data/manifest.json`（sha256 + 行数 + 日期区间），数据本体 gitignore

```
qv.py                 统一入口（list / run / bt / report / daily / ic / signal）
qvstrategies/         策略模块，每个提供 run(**kwargs)
  factor.py             主力：12 个单因子 + 5 个多因子组合 + 4 种组合层风控
  smallcap.py           微盘轮动
  etf_rot.py            ETF 动量轮动
  fund.py               基本面选股
  lhb.py                龙虎榜事件
  cb_dblow.py           转债双低
qvcore/
  core.py               成本口径 / 指标 / 落盘
  data.py               面板构建、交易日历、行情新鲜度
  paths.py              路径唯一出口（QV_ROOT / QV_DATA / QV_AMCP / QV_CACHE）
tools/
  dl_daily.py           日线下载（baostock 默认，--inc 增量补数）
  dl_fin.py             财务快照（东财，按报告期）
  rebuild_universe.py   重建全量票池（含退市）→ data/universe_all.json
  verify_manifest.py    数据质检（缺失/截断/表头/日期不连续）
  fetch_*.py            转债/分红/下修/打新等辅助数据（历史保留）
  desk/                 展示与台账（gen_desk / gen_html / mkbench / log_day …）
runs/<时间戳>_<策略>/    summary.json + trades.csv + nav.csv
docs/                  规范、方法论、数据字典、时点纪律、搭建指南
_archive/              已归档的一次性脚本与历史产物（含 `20261211-cleanup/README.md` 移动清单）
BRIEF*.md（根目录）   每个实验的立项书：假设 + 门槛 + 搜索空间
LOOP.md                实验台账：编号 / 实验 / BRIEF / 结果 / 判决
```

## 快速开始

```bash
# 0. 只需要 uv（Python 由它管理）
git clone https://github.com/tzk321/quant && cd quant

make setup          # uv sync --frozen：建 .venv，装 5 个锁定依赖（首次 30~60 秒）
make data SMALL=1   # 小样本：上市日表 + 前 20 只日线 + 31 期财务（实测约 5~7 分钟 / 16MB）
make check          # 数据质检，应显示「错误 0」
make bt             # 基线回测 → runs/<时间戳>_smallcap/
make report         # 渲染成可读报告
```

全量数据（约 320MB，8~15 小时，baostock 串行限速）：

```bash
nohup make data > data-download.log 2>&1 &   # 别开并发，会互相卡死
```

已有旧数据时只补最近几天：

```bash
uv run python tools/dl_daily.py --inc --end 2026-12-10
```

## 跑一条自己的策略

```bash
uv run python qv.py bt factor \
  --set arm=size --set risk=trend --set holdings=50 \
  --set cost=true --set start=2020-12-01 --set end=2026-12-10
```

参数见 `docs/METHODS.md` §5-6。结果看 `runs/<时间戳>_factor/summary.json`，
逐期换仓明细看 `trades.csv`（`signal_date / buy_date / sell_date / n_pool / picks / replaced / w / gross / cost / net / nav / codes`）。

## 基线结果（2026-12-12，全量 5467 只，2020-12-01 ~ 2026-12-10）

默认成交口径：`limit=true` + `limit_mode=open`（**一字板**：开盘价贴住涨跌停价才算买不到 / 卖不掉）、
`delist=true`（持仓期内退市按最后有价日清仓）、`age=day age_min=365`（上市满一年按**真实上市日**算）。
口径细节见 `docs/METHODS.md` §6.5 与 `BRIEF47-pit-listing.md`。

| 策略 | 年化 | Sharpe | MaxDD | 年化超额 | 门槛 |
|---|---|---|---|---|---|
| `factor size+trend N=50` | 19.03% | 0.946 | −23.54% | +11.24pp | **2/4** |
| `smallcap N=50` | 11.19% | 0.564 | −40.29% | +4.46pp | 2/4 |
| `factor pb N=50` | 9.99% | 0.585 | −28.02% | +1.82pp | 2/4 |

与上一版（`size+trend` 18.84% / `smallcap` 10.08%）的差别拆成两处：

1. **上市门槛改真实上市日**（BRIEF47，`--set age=row` 可退回）：`size+trend` 18.84% → 19.16%（`pct` 口径下）。
2. **涨跌停判定改一字板**（`--set limit_mode=pct` 可退回）：`size+trend` 19.16% → 19.03%，
   `smallcap` 10.08% → 11.19%，`pb` 9.61% → 9.99%。

收盘涨停口径把「收盘封板但开盘买得进」的票也剔掉了，三个策略多剔了 70/29/27 个仓次，换成一字板后只剩 16/5/28 个。
逐项对比（含无涨跌停锚点）在 `docs/LIMIT-IMPACT.md`。

> ⚠️ 2026-12-11 之前发布的基线数字是**旧口径**（无涨跌停建模 / 收盘涨停判定 / 票池 256 只或部分），
> 不要与上表直接比较。历史记录保留在原样，口径变化见 `docs/LIMIT-IMPACT.md` 与 `docs/METHODS.md` §6.5、§12。

**诚实结论**：主线的收益主要来自小市值 beta + 熊市空仓，不是稳定 alpha；
2022、2024 两年都是负超额，趋势风控在震荡市会反复挨打。容量约 1300 万（按「单只 ≤ 当日成交额 1%」反推，
中位成交额 2656 万）。完整分年数据和已知局限见 `docs/METHODS.md` §11-12。

**成本口径**：上表用 v1 固定 bp（佣金 2.5bp + 滑点 2bp + 印花）。真实逐笔口径要传
`--set capital=600000`，会按 `max(5 元, 成交额×0.025%)` 收佣金 —— **最低 5 元对 100 万以下的资金影响很大**：

| 总资金 | 年化 | 相对 v1 |
|---|---|---|
| 不传（v1） | 19.03% | — |
| 20 万 | 18.66% | −0.37pp |
| 60 万 | 18.97% | −0.06pp |
| 200 万 | 19.03% | 0.00pp |

推导、费率和四种规模的实跑对照见 [docs/COST.md](docs/COST.md)。

## 三层文档

| 文档 | 讲什么 | 什么时候看 |
|---|---|---|
| **[docs/METHODS.md](docs/METHODS.md)** | 数字怎么算的：数据源、复权、因子定义、撮合、成本、基准、指标、局限 | **想知道回测细节，先看这个** |
| [docs/COST.md](docs/COST.md) | 成本口径：佣金/最低 5 元/过户费/印花/滑点，小资金为什么吃亏 | 想知道「扣完费还剩多少」 |
| [docs/SPEC.md](docs/SPEC.md) | 规范：门槛条款、实验纪律、缺陷清单 | 要做正式实验、要下判决 |
| [docs/SETUP.md](docs/SETUP.md) | 从零搭建，逐步骤带耗时和数据量 | 换机器、给别人搭 |
| [docs/DATA.md](docs/DATA.md) | 数据字典：每个文件的字段、来源、更新频率、如何重建 | 对数据有疑问 |
| [docs/PIT.md](docs/PIT.md) | 时点纪律：财务按公告日而非报告期对齐，避免未来函数 | 检查有没有偷看未来 |
| [docs/LITERATURE.md](docs/LITERATURE.md) | 文献综述：20 篇（多重检验/因子/A 股/成本），每条都写「对我们意味着什么」 | 想知道某个设计有没有文献依据 |
| [docs/DSR.md](docs/DSR.md) | 多重检验校正：DSR 怎么算、我们那条策略扣完后**不显著**（0.862 @ N=61） | 想引用 Sharpe 之前先看这个 |
| [docs/SENSITIVITY.md](docs/SENSITIVITY.md) | 参数敏感性：holdings 是单调平原、ma_window 是「180–200 平台 + 右侧衰减」 | 想调参、或怀疑某个参数是拟合出来的 |
| [docs/WALKFORWARD.md](docs/WALKFORWARD.md) | 滚动样本外：8 个 fold，样本外 Sharpe 0.939（全区间 0.945），选参无加分 | 想知道「参数选出来的结论靠不靠」 |
| [docs/PBO.md](docs/PBO.md) | 回测过拟合概率（CSCV）：现有 runs 上 PBO 0.47~0.56，跨在判决线上 | 想知道「选优流程是不是在骗自己」 |
| [docs/ALPHA-MINING.md](docs/ALPHA-MINING.md) | 表达式树 GP 挖因子：算子集、PIT 保证、搜索预算、为什么不用 gplearn | 想挖新因子、或想复核挖掘口径 |

## 实验纪律（这是这套东西真正的价值）

1. **一个 BRIEF 一个实验**：先写假设、门槛（四条）、搜索空间，再动手
2. **搜索空间固定**：写了「不调 N、不扫参」就真的不改
3. **不过就结案**：`LOOP.md` 里记「done: 结果 → x/4 不过」，然后开下一个
4. **事后挑的不算**：从多个结果里挑最好的必须另开 BRIEF 重新预注册
5. **只认 `qv.py run`**：参数扫描和 5 分钟重放的数字不参与判决

门槛（主线选股类，四条全过才算「通过」）：年化超额 ≥ +5pp、Sharpe > 1.0、
MaxDD 优于基线、2025–2026 超额为正。

## 环境

| 项 | 值 |
|---|---|
| Python | 3.13（`.python-version` 固定，由 uv 管理） |
| 依赖 | numpy 2.1.3 / pandas 2.2.3 / baostock 0.9.4 / requests 2.32.5 / scipy 1.14.1，全部 `==` 锁死（`uv.lock`） |
| 磁盘 | 全量数据约 320MB + 面板缓存约 890MB |
| 内存 | 全量面板约 2~3GB（5454 × 1900 交易日） |

---

> 数据、`runs/`、`reports/`、`paper/` 都在 `.gitignore` 里；唯一入库的数据描述文件是 `data/manifest.json`。
> 本仓库由作者自用，结论不构成任何投资建议。
