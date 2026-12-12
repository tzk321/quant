# 回测方法论（Methods）

本文回答「这些数字到底是怎么算出来的」。
规范（该怎么做实验、门槛多少）在 [`SPEC.md`](SPEC.md)；本文讲**实现细节**：数据从哪来、怎么清洗、
因子怎么定义、成交怎么撮合、成本怎么扣、基准是什么、指标怎么算，以及已知的近似与局限。

所有条目都对应仓库里的具体代码位置，可以逐条核对。

---

## 1. 研究范式

一条结论要能上台面，必须同时满足三件事：

1. **预注册**：实验前写 BRIEF，固定假设、门槛、搜索空间（可变参数及候选值），未列出的参数视为固定。
2. **单口径**：只用 `qv.py run` 出结论。参数扫描（`replay/sweep/`）和 5 分钟重放（`replay/out/`）只用于执行体检与探索，不参与判决。
3. **不过即结案**：不换参数重跑、不缩子样本、不事后挑最优 N。事后择优的结果必须另开 BRIEF 重新预注册。

判决门槛见 `SPEC.md` §10。主线选股类为四条：年化超额 ≥ +5pp、Sharpe > 1.0、MaxDD 优于基线、
2025–2026 超额为正；四条全过才算「通过」。

---

## 2. 数据源

### 2.1 行情（主数据）

| 项 | 内容 |
|---|---|
| 接口 | baostock `query_history_k_data_plus(adjustflag="3")`，日频、不复权 |
| 落盘 | `data/all_daily_bs/<代码>.<sz\|sh>.csv.gz`，一票一文件 |
| 字段 | `date, code, open, high, low, close, preclose, volume, amount, turn, tradestatus, pctChg, isST` |
| 覆盖 | 沪深主板 / 创业板 / 科创板（`60/00/30/68` 前缀），2019-01-01 起 |
| 体量 | 5454 个文件，约 307MB；单票约 1,900 行 |
| 更新 | `make data`（全量）或 `tools/dl_daily.py --inc`（增量补最近几天） |
| 兜底 | `--src em` 走东财 push2his（前复权）。字段缺 `turn/isST/tradestatus`，仅应急 |

**为什么用不复权 + 自建后复权**：baostock 复权序列会随除权日重算历史，跨版本对不上；
用 `pctChg` 复利自建，序列只依赖已发生的日收益，可复现。

### 2.2 财务

| 项 | 内容 |
|---|---|
| 接口 | 东财 `RPT_LICO_FN_CPD`，按报告期归档 |
| 落盘 | `data/fin/<报告期>.csv.gz`，31 期（2019Q1 起） |
| 关键字段 | `SECURITY_CODE, REPORTDATE, NOTICE_DATE, QDATE, BPS, WEIGHTAVG_ROE, XSMLL, YSTZ, SJLTZ, PARENT_NETPROFIT, TOTAL_OPERATE_INCOME` |
| 更新 | `tools/dl_fin.py` |

### 2.3 辅助数据

| 数据 | 路径 | 用途 |
|---|---|---|
| 可转债 | `data/cb/`、`data/cbdn/` | 双低、下修事件 |
| ETF 日线 | `data/etf/` | 轮动 |
| 龙虎榜 | `data/lhb/<年>.jsonl.gz` | 席位事件 |
| 分红 | `data/div/div.jsonl` | 股息率 |
| 5 分钟线 | `data/minute/adj/` | 日内执行重放 |

这五类数据都**不在 git 里**（`.gitignore` 忽略 `data/*`），也不在 `make data` 的下载范围内。
各自有没有重建脚本、能不能开箱跑，见 [`DATA.md`](DATA.md) §10。主线回测（`make bt`）只需要日线 + 财务。

### 2.4 数据质检

`make check`（`tools/verify_manifest.py::check`）对照 `data/manifest.json`（每文件 sha256 / 字节 / 行数 / 首末日期）逐项校验：

- 文件缺失：`STRICT=1` 时才判失败（`tools/verify_manifest.py:133-141`）
- 截断：序列类文件行数少于清单、或末日早于清单末日（`tools/verify_manifest.py:152-161`）。
  财务 `fin/` 是横截面快照，行数会随退市/更正变化，**只比 sha256，不比行数**
  （`SERIES_PREFIX` / `tools/verify_manifest.py:37`）
- 表头不符：日线与财务表头必须与定义逐字一致（`tools/verify_manifest.py:31-35, 163-167`）
- 日期异常：重复、非递增、相邻两条间隔 > `GAP_DAYS`=30 天（`tools/verify_manifest.py:38, 168-185`）
- 内容变化：行数与末日不短于清单但 sha256 不同（数据更新，算警告不算错误）
- 清单外文件：本地有、清单没有（新增或重下，提示 `--write`）

当前全量：5488 个文件，**错误 0 / 警告 0 / 缺失 0**。

---

## 3. 清洗与复权

每个票文件读入后（`factor.py::_load_one`）：

```python
fac = (1 + pctChg/100).cumprod() / close   # 后复权因子
ao  = open  * fac                          # 后复权开盘
ah  = high  * fac                          # 后复权最高（v6）
al  = low   * fac                          # 后复权最低（v6）
ac  = close * fac                          # 后复权收盘
amt = amount                               # 原始成交额（元，不复权，v6）
mc  = close * volume / turn                # 流通市值（元；volume 单位=股，turn 单位=%）
age = 上市以来第几根 K 线（行序号）
```

- 后复权价（`ao/ac`，v6 起还有 `ah/al`）**只用于算收益和净值**。
- 原始价 `close`（面板里的 `RAW`）**用于下单价、整手数量、低价剔除**；
  成交额 `amt`（面板里的 `AMT`）与 `volume` 保留原始口径（不复权），供 `alpha_mine` 的量价因子使用。
- `mc = close × volume / turn`：`volume` 是股数、`turn` 是百分比换手率，反解流通股数再乘价格，
  单位是元（例：`000001.sz` 2026-12-10 = 12.09 × 1.1268e8 / 0.5807% ≈ 2345 亿，与平安银行流通市值吻合）。
  `turn = 0` 或缺失时市值为 NaN，该票当日不进池。
- `age` 是**行序号**（`np.arange(len(d))`），只作 `--set age=row` 的对照口径保留，默认不再使用。
  默认改用真实上市日：`data/listing.json`（`tools/dl_listing.py` 由 baostock `query_stock_basic` 生成）
  里的 `ipoDate` / `outDate`，面板里算成 `AGED`（当日 − ipoDate 的自然日数）与 `OUT`（当日 ≥ outDate）。
  年线过滤 `AGED >= 365`（默认 `age_min=365`）≈「上市满一年」。见 BRIEF47。

---

## 4. 面板

`_panel(pool, cal)` 把一票一文件的宽表转成矩阵：

| 矩阵 | 含义 | dtype |
|---|---|---|
| `OP` | 后复权开盘 | float32 |
| `AH` | 后复权最高 | float32 |
| `AL` | 后复权最低 | float32 |
| `AC` | 后复权收盘 | float32 |
| `RAW` | 不复权收盘 | float32 |
| `AMT` | 原始成交额（元，不复权、不折算） | float32 |
| `MC` | 流通市值 | float32 |
| `ST` | 是否 ST（缺失按 1 处理，宁可排除） | int8 |
| `TS` | 是否正常交易（缺失按 0） | int8 |
| `AGE` | 行序号（`--set age=row` 对照用） | int32 |
| `AGED` | 距 `ipoDate` 的自然日数（-1 = 未知） | int32 |
| `OUT` | 1 = 当日 ≥ `outDate`（已退市） | int8 |
| `LIMUP` / `LIMDN` | 涨停 / 跌停标记（`limit_mode` 决定口径） | int8 |

交易日历 `cal` = 区间内所有票出现过日期的并集。停牌票对应位置留 NaN，等权计算时用 `nanmean`。

盘后缓存（`~/.cache/qvcache/daily_all_v6_<tag>.pkl`，覆盖 `2026-12-12` 快照）：

| 版本 | 新增列 | 用途 | 校验 |
|---|---|---|---|
| v5 | `OHLC/RAW/MC/PB/…` + `volume/turn/preclose/pctChg` | 基本面 + 动量因子 | — |
| **v6** | `AH/AL`（后复权高/低）、`AMT`（原始成交额） | 量价因子（`alpha_mine`） | **12 个单因子 + 5 个组合的数值与 v5 逐位相同**（`size+trend` N=50 全区间 `19.03% / 0.946 / −23.54% / +11.24pp`，逐位复现） |

v6 只是**多读三列**，不复权/复权口径、PIT 对齐、成交建模一律未动；旧 v3/v4/v5 缓存可以安全删除（`make` 会按需重建）。

---

## 5. 因子

### 5.1 单因子（12 个，方向统一为「越大越好」）

| 因子 | 定义 | 方向 |
|---|---|---|
| `pb` | `-RAW / BPS` | 低估好 |
| `pe` | `-MC / np_ttm`（`np_ttm ≤ 0` 置 NaN） | 低估好 |
| `ps` | `-MC / rev_ttm`（`rev_ttm ≤ 0` 置 NaN） | 低估好 |
| `roe` | 加权 ROE 年化 | 高好 |
| `gm` | 毛利率 | 高好 |
| `nm` | 净利率（`np_ttm / rev_ttm × 100`，%） | 高好 |
| `yoy_rev` | 营收同比 | 高好 |
| `yoy_np` | 净利同比 | 高好 |
| `vol60` | `-rolling(60, min_periods=40).std(日收益)` | 低波好 |
| `mdd60` | `-rolling(60, min_periods=40).min(AC / rolling_max(60, AC) - 1)` | 回撤浅好 |
| `size` | `-MC` | 小市值好 |
| `mom120` | `AC / AC.shift(120) - 1`（前 120 行为 NaN） | 动量 |

脏数据清理：`bps ≤ 0`、`|roe| > 100` 在 `load_fin()` 里置 NaN；`pe` 在 `np_ttm ≤ 0`、
`ps` 在 `rev_ttm ≤ 0`（亏损或无营收，比率无经济含义）时置 NaN。截面有效样本不足时
winsorize 需 ≥ 30 个、zscore 需 ≥ 10 个，否则整列 NaN、当期不进池。

### 5.2 多因子组合（zscore 等权）

`val_qual = [pb, roe]`、`val_lowvol = [pb, vol60]`、`qual_lowvol = [roe, vol60]`、
`val_qual_lowvol = [pb, roe, vol60]`、`all12 = 十二个单因子全部`。

每个因子先 **winsorize**（按分位截尾）再 **zscore**（减去截面均值除以标准差），
等权求和后除以因子个数。要求截面样本足够，否则分数为 NaN 不进池。

### 5.3 时点对齐（PIT）

财务指标按 **`NOTICE_DATE`（公告日）** 铺到交易日轴，不是 `REPORTDATE`：

- 同一 `(code, report)` 有多次公告（更正/重述）取最后一次；
- 同一 `(code, notice)` 同日多条取最后一条；
- 用 `searchsorted` 从公告日当天起向后生效，到下一次公告为止；
- 公告日之前一律 NaN —— 不是 0，不是上期值。

详见 [`PIT.md`](PIT.md)。

### 5.4 TTM 与年化

- ROE：`WEIGHTAVG_ROE × 4/期数`（Q1×4、H1×2、Q3×4/3、年报×1）。
- 净利/营收 TTM：`本期累计 + 上年年报 - 上年同期累计`；缺上年同期则按季度比例折算。

---

## 6. 选股与撮合

### 6.1 决策日与成交日

- **月频**（默认）：决策日 = 每个自然月**最后一个交易日**的收盘后。
- **周频**：每个 ISO 周最后一个交易日。
- **买入**：决策日的**下一个交易日，以开盘价成交**（`entry = OP[b]`）。
- **卖出**：下一期买入日开盘（`exit = OP[x]`）；若下一期跨越数据末端，则按数据最后一日收盘平仓（`partial`）。

> 注意：是**开盘价**，不是收盘价。决策用当日收盘信息，成交放到次日开盘，避免同日同价的前视偏差。

`b = S + 1; if b >= T: break` —— 数据最后一天恰好是决策日时，该期不生成，要等下一交易日有开盘价。
所以 12-31 收盘后信号要等 01-04 才落。

### 6.2 合格池

```python
elig = isfinite(RAW[S]) & isfinite(score) & (ST[S] == 0) & (TS[S] == 1) & (RAW[S] >= 1.0)
       & (AGED[S] >= age_min) & (OUT[S] == 0)       # 默认 age_min=365 自然日
```

即：非 ST、当日正常交易、不复权价 ≥ 1 元、上市满一年（真实上市日起算）、未退市、因子有值。
`listing.json` 缺失时自动退回 `AGE[S] >= round(age_min × 250/365)` 并打印警告（`age_src: fallback:row`）。
合格数 < `holdings` 时跳过该期（不做不足额持仓）。

### 6.3 持仓

按分数降序取前 `holdings` 只，**等权**。买入价缺失（停牌/退市）或买入日涨停（`limit=true`）的票剔除，
剩余票等权分摊——不是补下一名（等权分母同步缩小）。

### 6.4 组合层风控（可选，`risk=`）

风控只调整**仓位系数 w ∈ [0,1]**，不改变选股。

| 模式 | 判定 | 数据来源 |
|---|---|---|
| `trend` | 基准净值 < 其 MA200 → w=0，否则 1 | 基准净值序列（截至信号日） |
| `vol` | `w = min(1, 0.25 / 近 60 日年化波动)`（观测不足 40 个则 w=1） | 策略净值序列 |
| `both` | `w = w_trend × w_vol` | 两者 |
| `dd` | 策略净值距历史高点回撤 > 15% → w=0.5，否则 1 | 策略净值 |

**关键约束**：风控只用**信号日 S 及之前**已经形成的净值 / 基准历史，绝不引用未来数据。

净值的 w 作用方式：`nav *= 1 + w × (本期组合收益)`。空仓时资金按 0 收益处理（策略本身不计息；
空仓吃逆回购的增益由 `_archive/20261211-cleanup/cash.py.deprecated` / `_archive/20261211-cleanup/cash_repo.py.deprecated` 单独计算并作为增量报告）。

### 6.5 涨跌停与停牌的成交建模（`limit=True`，默认开）

一字涨停买不到、一字跌停卖不掉，是回测最容易高估收益的地方。现在默认建模，
`factor.py` 与 `smallcap.py` 共用 `qvcore/trading.py`：

| 环节 | 规则 | 实现 |
|---|---|---|
| 板幅 | 主板 10%；ST/\*ST 5%；创业板（30）2020-08-24 起 20%、之前 10%；科创板（68）20%。20% 板块的 ST 在改革后仍按 20% | `trading.py::band_pct` |
| 判定 `limit_mode=open`（**默认**） | **一字板**：`open ≥ preclose ×(1+板幅/100) − 0.005` → 涨停 `limup=1`；`open ≤ preclose ×(1−板幅/100) + 0.005` → 跌停 `limdn=1`。0.005 元 = 0.01 元报价步长的一半，吸收「涨跌停价按分四舍五入」的误差 | `trading.py::limit_flags_open` |
| 判定 `limit_mode=pct`（旧） | 当日 `pctChg ≥ 板幅 − 0.2` → 涨停；`pctChg ≤ −板幅 + 0.2` → 跌停 | `trading.py::limit_flags` |
| 回退 | 缺 `preclose` 或 `open ≤ 0` 的位**逐位**回退到 `pct` 判定 | `limit_flags_open` 内 `np.where(ok, …)` |
| 买入 | 买入日 `limup=1` 的票**剔除**，不补下一名，等权分母同步缩小 | `factor.py` `keep = LIMUP[b, cols] != 1` |
| 卖出 | 卖出日 `limdn=1` 的票顺延到下一个「非跌停且有价」的交易日，最多 5 个交易日；顺延不了按卖出日收盘计（视作持有到区间末） | `trading.py::sell_plan` |
| 退市 | 持仓期内永久失去行情的票，在**最后一个有价日按 `AC` 清仓**，记入 `trades.csv` 的 `notes` | `factor.py` `gone` |
| 计数 | `summary.json`：`limit_mode` / `limit_skips`（剔了多少仓次）/ `sell_delayed`（顺延仓次）/ `delisted`（退市清仓仓次） | — |

口径边界（读结论时要知道）：

- 两种判定的差别：`pct` 把「收盘涨停但当天开过板、开盘买得进」的票也剔掉 → **偏保守**；
  `open`（默认）只在开盘即一字时剔除。实测 `smallcap` 的剔除量 70 → 16 个仓次，
  `size+trend` 30 → 5；年化影响从 −0.12~−0.91pp 收到 −0.26~+0.27pp（`pb` −0.53pp）。
  对照见 `docs/LIMIT-IMPACT.md`。
- `open` 仍偏保守的一端：开盘一字但盘中打开的票按买不到处理。
- 净值路径：卖出日之后按卖出价**冻结**（`trading.py::path_with_sales`）；没有顺延/退市时
  与旧口径（`AC` 算到卖出日）逐位一致，所以开关只影响成交建模本身。
- 开关：`--set limit=false` 回到「不管涨跌停」，`--set limit_mode=pct` 回到旧判定，
  `--set delist=false` 单独关退市清仓。

---

## 7. 成本（COST-POLICY v1 / v2）

| 项 | 数值 | 说明 |
|---|---|---|
| 买入 | 4.5bp | 佣金 2.5bp + 滑点 2bp |
| 卖出 | 4.5bp | 同上 |
| 印花税 | 10bp（2023-08-28 前）/ 5bp（之后） | 按卖出日分段 |
| 计费范围 | 仅名册变动部分 | 留存不收费 |
| 首期建仓 | 仅收买入 4.5bp | `first=True` |

实现：

```python
replaced = 1.0 if 首期 else len(新名册 - 旧名册) / len(新名册)
cost_w   = max(w, w_prev)              # 空仓卖出也要收费
c_       = replaced × (BUY + SELL + stamp_bp(sell_date)/1e4)
nav     *= 1 - cost_w × c_
```

**基准不扣成本**，所以 `excess_cagr` = 扣费后策略 − 不扣费池子等权，是保守口径。

> v1 是固定 bp 的近似；v2 按真实单笔费用算（含**最低 5 元佣金**），`--set capital=600000` 触发。
> 小资金差异很大：20 万口径六年成本从 1.92% 涨到 4.48%（年化 −0.43pp）。详见 [COST.md](COST.md)。

---

## 8. 基准

不是沪深 300，是**当期合格池等权**：

```python
eb  = OP[b, idx]                 # 当期合格池全部股票，次日开盘买
exb = OP[x, idx]                 # 下期开盘卖
bgross = mean(exb/eb - 1)
bench_level *= 1 + bgross
```

路径用 `nanmean` 逐日等权推进（`_path`），停牌票 NaN 不参与。

含义：策略跑赢「无脑等权买下全部合格票」才算有选股能力。这个基准比指数难跑，
但换来的结论更干净——赢的是自己的选股逻辑，不是风格暴露。

---

## 9. 指标

`qvcore/core.py::metrics(nav)`：

| 指标 | 公式 |
|---|---|
| `total` | 末值/首值 − 1 |
| `cagr` | `(1+total)^(1/年数) − 1`，年数 = 日历天数/365.25 |
| `sharpe` | `mean(期收益)/std(期收益) × √年化因子`；年化因子由 `freq` 决定（`"D"`→252，其他→12） |
| `maxdd` | `min(nav/cummax(nav) − 1)` |
| `by_year` | 每年首末净值比 |

`sharpe` 用净值点计算的期收益。`factor.py` / `smallcap.py` / `lhb.py` / `fund.py` 都固定传
`freq="D"`（净值点是逐日的），所以本仓库所有回测的 Sharpe 年化因子都是 **√252**，与调仓频率
（月频/周频）无关——月频只是调仓稀疏，净值仍然是逐日推进的。无风险利率取 0。

---

## 10. 一次完整回测的执行

```bash
export QV_ROOT=$PWD QV_DATA=$PWD/data
make data            # 或 --inc 补最近
make check
uv run python qv.py bt factor --set arm=size --set risk=trend --set holdings=50 \
        --set cost=true --set start=2020-12-01 --set end=2026-12-10
uv run python qv.py report
```

产物：

```
runs/20261211-1647_factor/
├── summary.json   # strat / bench / excess_cagr / rebal / by_year
├── trades.csv     # 每期：signal_date, buy_date, sell_date, n_pool, picks,
│                  #        replaced, w, gross, cost, net, nav, codes
└── nav.csv        # 日期, nav
```

`trades.csv` 的 `gross` 是本期毛收益、`cost` 是本期成本占比、`net` 是扣费后、`nav` 是累计净值。
查「哪一期亏的、为什么」就看这张表。

---

## 11. 基线结果（2026-12-11，全量数据）

样本：2020-12-01 ～ 2026-12-10，5454 只票（含退市），成本口径 v1，无风险利率 0。

| 策略 | 年化 | Sharpe | MaxDD | 年化超额 | 换仓次数 |
|---|---|---|---|---|---|
| `factor size+trend N=50` | 18.84% | 0.939 | −25.04% | +11.04pp | 72 |
| `smallcap N=50` | 10.08% | 0.524 | −40.62% | +3.35pp | 72 |

原始记录（可直接对比）：`runs/20261211-1750_factor_2/summary.json`、`runs/20261211-1751_smallcap_2/summary.json`。
两条都是 `cost=true`、`risk=trend`（小市值线无风控）、月频、`start=2020-12-01`、`end` 为数据末日，
**默认成交口径（`limit=true` 涨跌停建模 + `delist=true` 退市清仓）**。

口径变更说明（2026-12-11）：上一版的基线是 19.06% / 0.943 / −24.19% / +11.26pp 与
11.08% / 0.559 / −40.48% / +4.35pp（旧口径 = 不管涨跌停、退市按 0 收益）。
新口径的差额来自两块：退市清仓 −0.10pp / −0.16pp，涨跌停 −0.12pp / −0.84pp；
完整对比与分年表见 `docs/LIMIT-IMPACT.md`。双开关都关掉时能复现旧数字（逐位一致）。

`factor size+trend N=50` 分年（策略 / 基准 / 超额 pp）：

| 年 | 策略 | 基准 | 超额 |
|---|---|---|---|
| 2021 | +47.86% | +25.25% | +22.61 |
| 2022 | −22.21% | −10.45% | −11.75 |
| 2023 | +36.65% | +5.12% | +31.53 |
| 2024 | −6.31% | +3.08% | −9.39 |
| 2025 | +80.16% | +40.56% | +39.61 |
| 2026 | −4.97% | −12.20% | +7.23 |

对照四条门槛：超额 ✅、Sharpe 0.939 ❌、MaxDD −25.04% ❌、25–26 超额为正 ✅ → **2/4**。

诚实结论：这条线的收益主要来自**小市值 beta + 熊市空仓**，不是稳定 alpha。
2022 和 2024 都是负超额，说明趋势风控在震荡市会反复挨打。容量约 1,600 万（小市值票的流动性上限）。

---

## 12. 已知近似与局限

写在这里是为了让读结论的人知道该打几折。

1. **上市年龄**默认用真实 `ipoDate`（`AGED >= 365` 自然日），但 `--set age=row` 仍是行序号近似。
   行序号与真实年龄的差异见 BRIEF47：每期只差 8.7 只合格票、选股重叠 49.1/50，年化差 0.33pp。
2. **流通市值用换手率反解**，`turn` 缺失或为 0 时无法计算，该票当日出池。
3. **等权、开盘成交、无冲击成本**。真实大资金无法在开盘价一次性成交 `holdings` 只票，
   尤其小市值票。滑点只按 2bp 固定计，实际冲击成本随规模上升。
4. **涨跌停是近似建模**：买入日涨停剔除、卖出日跌停顺延（≤5 个交易日）。默认按**一字板**判定
   （`limit_mode=open`：开盘价贴住涨跌停价才算买不到），`limit_mode=pct` 是旧的收盘涨跌幅口径（偏保守）。
   实测影响 −0.26pp（`size+trend`）~ +0.27pp（`smallcap`）/ −0.53pp（`pb`），见 `docs/LIMIT-IMPACT.md`。
   涨停板排队、盘中开板无法建模。
5. **停牌按 NaN 处理**，等权时剔除；真实持仓无法在停牌期间调仓。
6. **退市票**：票池已改为「baostock 全量清单（含退市）」共 5568 只（`data/universe_all.json`，
   `alive` 5224 / `delisted` 344；本地已有 5454 只日线，其中 232 只是已退市票）。
   持仓期内若某票永久失去行情，就在**最后一个有价日按 `AC` 清仓**，并在 `trades.csv` 的 `notes`
   写 `退市:<代码>@<日期>`——不再按 0 收益静默留着。仍有 112 只退市票本地无数据（多数在 2019 年前退市，
   区间内本来没有 bar）。历史时点成分股仍未做，见 §13.1。
7. **财务数据存在延迟与更正**：我们按 `NOTICE_DATE` 对齐，但如果公告日当天数据尚未入库，会滞后一日生效。
8. **分红不单独建模**：用 `pctChg` 复权已隐含除权，但股息再投资的精确路径与真实账户有差异。
9. **基准不扣成本**：这是故意的保守设定，会让超额看起来偏低。
10. **回测区间 2020-12 起**，只覆盖一轮完整的牛熊（2021 小票牛、2022 熊、2024 震荡、2025 反弹）。
    样本外时间短，统计显著性有限。

---

## 13. 稳健性、样本外与偏差专项

### 13.1 幸存者偏差

票池的来源已经改了（`tools/rebuild_universe.py`），不再是「当前存活清单」：

| 项 | 数 | 说明 |
|---|---|---|
| 票池全量 `data/universe_all.json` | 5568 | `alive` 5224 + `delisted` 344（来源：baostock `query_stock_basic`，含退市） |
| 本地已有日线 | 5454 | 历史上已经下过，其中 **232 只是已退市票**（退市前的行情完整保留） |
| 退市但本地无数据 | 112 | 多数在 2019 年前就退市，回测区间内本来没有 bar |

所以「全量重下会只剩存活股」这个问题已经不存在了：`make data` 默认按 `universe_all.json` 拉，
退市票也会被列入清单。**还没做的**是两件更贵的事：

1. **历史时点成分股**（当时该买哪些）——现在是「今天能买到的全量 + 已退市的能拉到就拉」，
   仍偏向「活到今天且当年就有数据」的公司。
2. **退市前的估值陷阱**：本仓库不建模「退市前停牌 N 个月、最后一天暴跌 90%」这种路径，
   只在最后一个有价日清仓（§12 第 6 条）。

影响量级（可量化）：`factor size+trend` 的 6 个仓次、`smallcap` 的 4 个仓次碰到持仓期内退市，
年化影响 −0.10pp / −0.16pp（`docs/LIMIT-IMPACT.md` §3 的「双关 vs 只开退市」两列）。
方向仍是高估，但已不再是「完全没建模」。

### 13.2 停牌与涨跌停

- **停牌**：`data/all_daily_bs/*.csv.gz` 里没有停牌日的行（`tradestatus` 实测恒为 1，见 `docs/DATA.md` §1），
  面板里对应位置是 NaN：信号日停牌的票不进池（`elig` 里的 `TS[S]==1` 实际上是空条件），
  持仓期间停牌的票在等权收益里被 `nanmean` 剔除——相当于「停牌期间按 0 波动、复牌当日跳空一次性计入」。
- **涨跌停**：**已建模**（2026-12-11 起，默认 `limit=true`）。买入日涨停剔除、卖岀日跌停顺延 ≤ 5 个交易日，
  板幅按主板 10% / ST 5% / 创业板与科创板 20% 逐日判定（创业板 2020-08-24 才放宽到 20%）。
  实现与边界条件见 §6.5，实测影响与分年表见 `docs/LIMIT-IMPACT.md`。
  仍未建模的：一字板砸开、涨停板排队、盘中成交量约束。

### 13.3 参数敏感性

持仓数稳健性已跑过（`LOOP.md` #2 / BRIEF31，月频 size+trend，同一区间与成本口径）。
**注意：下表是旧口径（无涨跌停、退市按 0 收益）**，新口径绝对值会低 0.2~1pp（`docs/LIMIT-IMPACT.md`），
N=30/50/70 的相对顺序不变：

| N | 年化 | Sharpe | MaxDD |
|---|---|---|---|
| 30 | 19.51% | 0.941 | −25.32% |
| 50 | 19.11% | 0.945 | −24.20% |
| 70 | 18.42% | 0.917 | −23.44% |

三个点落在同一档 → N=50 不是「拟合出来的最优点」。N=20 另有两个旁证（口径不同，不可与上表并列）：
单腿 `smallcap` N=20 = 15.99% / 0.68 / −36.24%（`runs/20261211-1330_smallcap`），
组合 50/50 的 N=20 = 12.40% / 0.943 / −17.48%（BRIEF42，2/4 不过）。

### 13.4 样本内 / 样本外

没有独立的「样本外」段，实际做法是：

- 全区间 2020-12 ~ 2026-12 一起评估，门槛第四条（2025–2026 超额为正）充当**时间上的留出期**；
- 事件类（`lhb` / `cbdn`）用「≥4/6 年为正 + 留出期 2025–26 为正」双条件（`SPEC.md` §10.3）。

但严格意义上 2025–2026 也参与过早期 BRIEF 的探索，属于**弱样本外**，不是干净 holdout。
要真正干净：留出最后 12 个月完全不看，只在最终验收时打开一次。这是后续实验应遵守的纪律，
本文不做事后追溯调整。

2026-12-12 起增加了**滚动 walk-forward** 作为第二种样本外口径（`tools/walkforward.py`）：
训练 24 个月选参（9 个候选）→ 测试 6 个月 → 步长 6 个月，样本外 2022-12 ~ 2026-12 连续。
实测样本外 Sharpe 0.939 / 年化 19.45%（全区间 0.945 / 19.02%），固定参数同窗口 0.950——
「没掉，但选参也没加分」，且训练窗与测试窗 Sharpe 是负相关（−0.85）。见 [`WALKFORWARD.md`](WALKFORWARD.md)。
参数敏感性另见 [`SENSITIVITY.md`](SENSITIVITY.md)（holdings 单调平原、ma_window 180–200 平台）。

### 13.5 多重检验校正（DSR，2026-12-12 起）

四条门槛（`SPEC.md` §10.2）都是**单实验**门槛，不管我们试了多少次。论文上的补丁是 Deflated Sharpe Ratio：
按试验次数 N 反推「纯靠运气能拿到的 Sharpe 上限」SR₀，再看目标 Sharpe 超出 SR₀ 多少个标准误。

实现：`qvcore/stats.py::deflated_sharpe`（每期口径）＋ `tools/dsr_report.py`（扫 `runs/*/summary.json` 出表）。
判决线：DSR ≥ 0.95 显著 ｜ 0.90~0.95 边缘 ｜ < 0.90 不显著。

实测（全区间、扣成本、含涨跌停建模）：基线 `factor size+trend N=50`（Sharpe 0.946）在 N=61 下
**DSR = 0.862 → 不显著**；即便只用去重后的 6 个配置（N=6）也只有 0.950 刚好压线。
也就是说，按 §10.4 的「不设部分通过」，这条结论应记为**不显著**。
完整表格、N 与 Var(SR) 的敏感性、以及为什么「62 次 run 其实只有 6 个配置」见 [`DSR.md`](DSR.md)。

### 13.6 前视偏差自查清单

| 检查点 | 做法 | 位置 |
|---|---|---|
| 财务指标 | 按 `NOTICE_DATE` 生效，不是 `REPORTDATE` | `factor.py::load_fin` / `_pit`，见 `PIT.md` |
| 成交价 | 决策日收盘出信号，**次日开盘**成交 | `factor.py` `entry = OP[b]` |
| 风控 | 只用信号日 S 及之前的净值 / 基准 | `factor.py` `nh/bh = reindex(cal[:S+1])` |
| 因子窗口 | 全部向后看，无居中窗口、无全样本统计量 | `factor.py` `vol60` / `mdd60` / `mom120` |
| 合格池 | 只甩信号日 S 当天已知的 `RAW/ST/TS/AGE` | `factor.py` `elig` |
| 涨跌停 | 买入日剔除用当日 `pctChg` 判涨停，严格应用开盘时已知的 `preclose×(1+板幅)`；多甩了当日收盘信息 → **偏保守**（多剔买入） | `trading.py::limit_flags` |
| 已知近似 | 公告日当天即生效（严格应 T+1） | `PIT.md`「已知近似」 |

---

## 14. 复现检查清单

别人拿到这份仓库，按下面顺序验证能对上：

1. `make data SMALL=1` + `make check` → 数据链路通
2. `make bt` → `runs/<时间戳>_smallcap/summary.json` 存在且字段齐全
3. 全量数据下 `make bt STRAT=factor SET="--set arm=size --set risk=trend --set holdings=50"`
   → 年化应落在 18.8% 附近（旧口径 `--set limit=false --set delist=false` 为 19.06%）
4. 抽查 `trades.csv`：`buy_date` 应是 `signal_date` 的下一个交易日，`w` 只取 0 或 1（trend 模式）
   （vol / both 模式下 `w` 是连续值，不适用这一条）
5. 抽查任意一期：`codes` 里的票在 `signal_date` 当天应全部满足 ST=0、tradestatus=1、close ≥ 1；
   这些票在 `buy_date` 当天不应是涨停（`summary.json` 里的 `limit_skips` 就是为此剔除的仓次）
6. `trades.csv` 的 `notes` 列：全区间应有少量 `退市:<代码>@<日期>` 与 `跌停顺延:<代码>@<日期>`，
   基线下量级是 6/5（`factor size+trend`）与 4/11（`smallcap`）；全是空列说明成交建模没生效

对不上就说明数据或口径有差异，先查 `make check`。
