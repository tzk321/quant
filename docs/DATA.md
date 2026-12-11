# 数据字典

数据根默认 `$QV_ROOT/data`（可用 `QV_DATA` 覆盖）。所有文件都可重建，不入 git；唯一入库的是
`data/manifest.json`（每个文件的 sha256 / 字节数 / 行数 / 首末日期）。

快照基线（生成 `manifest.json` 时）：日线 5454 个文件 / 约 307MB / 2019-01-02 ~ 2026-12-04；
财务 31 个报告期 / 约 14MB。重新下载会得到更新（更长）的数据，这是预期行为。

---

## 1. `all_daily_bs/*.csv.gz` — 个股日线（回测主数据）

| 项 | 值 |
|---|---|
| 粒度 | 一只股票一个文件：`<代码>.<sz\|sh>.csv.gz`，如 `000001.sz.csv.gz` |
| 复权 | **不复权**（原始成交价）。后复权净值由 `pctChg` 复利重建：`fac=(1+pctChg/100).cumprod()/close` |
| 行数 | `000001.sz` 1926 行（2019-01-02 ~ 2026-12-10，随时间增长） |
| 覆盖 | 沪深主板/创业板/科创板，2019-01-01 起；清单快照 5454 只（含退市），baostock 现存活清单约 5200 只 |
| 来源 | baostock `query_history_k_data_plus(adjustflag="3", frequency="d")` |
| 更新 | 每交易日收盘后；`tools/dl_daily.py` 只补缺、不重写已有文件 |
| 重建 | `uv run python tools/dl_daily.py --start 2019-01-01`（`--limit 20` 小样本） |

字段：

| 字段 | 类型 | 含义 |
|---|---|---|
| `date` | str | 交易日 `YYYY-MM-DD`，单调递增、无重复 |
| `code` | str | baostock 写法 `sz.000001` / `sh.600000`（与文件名顺序相反） |
| `open` `high` `low` `close` | float | 不复权价（元） |
| `preclose` | float | 前收盘（除权日已按除权价调整） |
| `volume` | int | 成交量（股，不是手） |
| `amount` | float | 成交额（元） |
| `turn` | float | 换手率（%） |
| `tradestatus` | int | 1=正常交易，0=停牌（仓库数据已过滤掉停牌日，故恒为 1） |
| `pctChg` | float | 涨跌幅（%），已含除权，用它复利即得后复权因子 |
| `isST` | int | 1=ST，0=非 ST |

注意：

- 文件里没有退市/停牌日行；某只票的 `date` 区间短于全市场日历属正常（新股、退市、长期停牌）。
- 市值因子用 `close × volume × 100 / turn` 反推（`turn` 为 0 或空时置 NaN），依赖 `turn` 的准确性。
- 备用后端 `--src em`（东财 push2his，前复权）没有 `turn`/`isST`/`tradestatus`，`volume` 已从「手」换算成股；口径不同，**不要用于因子回测**。

## 2. `fin/<报告期>.csv.gz` — 财务快照（因子回测）

| 项 | 值 |
|---|---|
| 粒度 | 一个报告期一个文件，全市场横截面：`2019-03-31.csv.gz` … `2026-09-30.csv.gz`，共 31 个 |
| 行数 | 每期约 1.1 万行（全 A 股，含北交所） |
| 来源 | 东财 datacenter `RPT_LICO_FN_CPD`（业绩报表，`columns=ALL`） |
| 更新 | 财报季滚动；同一报告期会被后续修正，需要重下加 `--force` |
| 重建 | `uv run python tools/dl_fin.py --start 2019-03-31` |

字段：

| 字段 | 含义 |
|---|---|
| `SECURITY_CODE` | 6 位代码（补零字符串） |
| `SECURITY_NAME_ABBR` | 简称 |
| `REPORTDATE` | 报告期（`YYYY-12-31 00:00:00`） |
| `NOTICE_DATE` | **公告日**，回测必须按它对时间轴，见 `docs/PIT.md` |
| `QDATE` | 报告期标签 `2025Q4` |
| `BASIC_EPS` | 基本每股收益（元） |
| `BPS` | 每股净资产（元）——市净率因子的分母 |
| `WEIGHTAVG_ROE` | 加权平均 ROE（%），非年化 |
| `PARENT_NETPROFIT` | 归母净利润（元，累计值） |
| `TOTAL_OPERATE_INCOME` | 营业总收入（元，累计值） |
| `XSMLL` | 销售毛利率（%），银行等可能为空 |
| `YSTZ` | 营收同比（%） |
| `SJLTZ` | 净利同比（%） |
| `ISNEW` | 东财原始标记（1=本期新披露） |

## 3. `cb/` — 可转债

| 文件 | 内容 | 字段 | 重建 |
|---|---|---|---|
| `cb/list.json` | 转债发行清单（数组，含已退市） | `SECURITY_CODE` `SECUCODE` `SECURITY_NAME_ABBR` `LISTING_DATE` `DELIST_DATE` `CONVERT_STOCK_CODE` `INITIAL_TRANSFER_PRICE` `TRANSFER_START_DATE` `EXPIRE_DATE` `ACTUAL_ISSUE_SCALE` `RATING` 等 | `uv run python fetch_cb.py` |
| `cb/day/<代码>.csv.gz` | 单只转债日线 | `date,open,close,high,low,volume` | 新浪财经 `CN_MarketData.getKLineData`（见 `paper` 侧脚本）；量纲为「张」，与股不同的口径 |

双低策略（`qvstrategies/cb_dblow.py`）读 `cb/`；转股溢价率需结合正股日线与转股价。

## 4. `etf/*.csv` — ETF 日线

字段 `date,open,close,high,low,volume`；文件名 `sh510300.csv`，代码带交易所前缀。
ETF 轮动（`qvstrategies/etf_rot.py`）用 `sh511010` 当现金腿、`sh510300` 当基准。

## 5. `lhb/<年>.jsonl.gz` — 龙虎榜明细

东财龙虎榜（`RPT_DAILYBILLBOARD_DETAILSNEW`），每年一个 gz，一行一个 JSON，关键字段：
`TRADE_DATE` `SECURITY_CODE` `EXPLAIN`（含「机构」字样）`BILLBOARD_NET_AMT` `BILLBOARD_DEAL_AMT`
`DEAL_AMOUNT_RATIO` `FREE_MARKET_CAP` `ACCUM_AMOUNT` 等。事件策略见 `qvstrategies/lhb.py`。

## 6. `div/div.jsonl` — 分红明细

东财 `RPT_SHAREBONUS_DET`，字段：`SECURITY_CODE` `SECURITY_NAME_ABBR` `PRETAX_BONUS_RMB`
（每 10 股税前派息）`EX_DIVIDEND_DATE` `REPORT_DATE` `ASSIGN_PROGRESS`。
重建：`uv run python fetch_div.py`（从 2019 起，支持断点续抓）。

## 7. `minute/adj/<代码>/<年>.csv.gz` — 5 分钟线

字段 `date,time,open,high,low,close,volume,amount`；`time` 形如 `20200102093500000`（收盘时刻，毫秒）。
仅 256 只票有分钟数据，用于 `replay/` 的 5 分钟重放，**不用于策略判决**（见 `docs/SPEC.md` §1.1）。

## 8. 其它

| 路径 | 内容 |
|---|---|
| `universe.json` | 票池（`{"source": "...", "stocks": [...]}`），`tools/dl_daily.py` 首次生成 |
| `index-000300.json` | 沪深 300 历史成分/权重快照 |
| `industry.json` | 行业分类快照 |
| `repo/gc001.csv` | 国债逆回购 GC001 日利率（现金计息口径） |
| `ipo/ipo.jsonl` | 新股申购清单（`qv.py ipo` / `qvlive/ipo.py`） |
| `cbdn/events.jsonl` | 转债下修公告事件（cninfo + 东财） |
| `manifest.json` | 本目录所有文件的校验清单（入库的唯一文件） |

## 9. 质检口径（`make check`）

`tools/verify_manifest.py` 对每个本地文件做：

1. **表头**：日线必须与 13 列定义逐字一致。
2. **截断**：行数少于清单，或末日早于清单末日。
3. **日期不连续**：重复日期、非递增、相邻两条相隔 > 30 天（停牌或漏数，按警告列出）。
4. **内容变化**：行数与末日不短于清单但 sha256 不同（数据更新，提示重跑 `--write`）。
5. **缺失**：清单里有、本地没有（`STRICT=1` 时算失败）。

清单重建：`uv run python tools/verify_manifest.py --write`（扫描 `$QV_DATA`，写回 `data/manifest.json`）。
