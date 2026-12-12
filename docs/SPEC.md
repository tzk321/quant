# 量化策略回测规范

版本 `v1.0` ｜ 生效 2026-12-11 ｜ 维护：量化台
适用范围：本仓库（`$QV_ROOT`）下全部选股类与事件类策略的回测、评估与判决。

---

## 1. 总则

1.1 本项目只承认**一套**策略回测：`qv.py run`（别名 `qv.py bt`）。除此之外的任何试算结果，
包括参数扫描（`replay/sweep/`）与 5 分钟级重放（`replay/out/`），均**不得用于策略判决**。

1.2 回测结论必须来自**预注册实验**。实验启动前须先写 BRIEF，固定判定门槛与搜索空间；
执行中不得修改门槛，不得扩大搜索空间。

1.3 未通过实验一律记录为「不通过」并结案，**不得**以更换参数、改变持仓数、缩小子样本等方式重跑求通过。

1.4 任何收益数字须注明是否已扣除交易成本；未扣成本或假设零滑点的结果，不具有效力。

---

## 2. 术语

| 术语 | 定义 |
|---|---|
| 策略（strategy） | `qvstrategies/` 下的一个模块，须提供 `run(**kwargs)` |
| 实验（experiment） | 一次 `qv.py run` 调用及其对应的 BRIEF 与判决 |
| 合格池（eligible pool） | 当期通过资格条件的全部标的集合 |
| 名册（roster） | 当期的持仓标的集合，即 `holdings` 指定的数量 |
| 期（period） | 一个决策日至下一决策日之间的持有区间 |
| 超额（excess） | 策略收益与基准收益之差 |
| pp | 百分点（percentage point） |

---

## 3. 数据规范

3.1 行情数据位于 `data/all_daily_bs/`，一只标的一个 `*.csv.gz`，13 列全字段为
`date, code, open, high, low, close, preclose, volume, amount, turn, tradestatus, pctChg, isST`
（不复权，口径见 `docs/DATA.md` §1）。`tradestatus` 在仓库数据里恒为 1（停牌日不入文件）。

3.2 基本面数据位于 `data/fin/`；可转债数据位于 `data/cb/`、`data/cbdn/`。

3.3 日线更新走 `tools/dl_daily.py`（默认 baostock，`--inc` 只补已有文件末行之后的数据；
`--src em` 为东财应急后端，字段不全，不得用于因子回测）。`tools/daily_tx_inc.py`（腾讯批量增量）、
`tools/daily_bs_inc.py` 是历史一次性脚本，不再作为主路径。
Baostock **不得**设置 socket 超时（同一出口 IP 多会话会互踢），也不可开多进程并发。

3.4 回测开始前须确认数据最新交易日，确认方式：

```python
uv run python -c "import sys;sys.path.insert(0, '.');import pandas as pd;\
from qvstrategies.factor import load_pool;p=load_pool();print(max(df['date'].iloc[-1] for df in p.values()))"
```

3.5 行情合并缓存为 `~/.cache/qvcache/daily_all_v6_<md5(QV_DATA)[:8]>.pkl`（全量约 1.5 GB，
本机实测 1542 MB）。v6 起 `_load_one` 多读 `high/low/amount`，供量价因子使用（`ah`/`al` 为后复权 high/low，
`amt` 为原始成交额）；v5 及更早的缓存没有这三列，遇到旧缓存请 `load_pool(force=True)` 重建。
文件名带数据目录哈希，不同 `QV_DATA` 不共用缓存。该文件可重建（全量约 1~2 分钟），
**不得在无必要的情况下删除**。若缓存文件小于 1 KB，或抛出 `NotImplementedError: dtype('<M8[us]')`
（旧版 pandas 写的 pickle），删掉重建即可，`load_pool()` 已内置异常回退。

---

## 4. 运行环境

4.1 运行前**不强制**手设置环境变量：`qvcore/paths.py` 默认用仓库根与 `$QV_ROOT/data`，
`uv run python qv.py ...` 开箱可用。只有数据不在仓库内时才需要：

```sh
export QV_ROOT=$(pwd)
export QV_DATA=$QV_ROOT/data
cd $QV_ROOT
```

4.2 路径全部由 `qvcore/paths.py` 解析（全仓唯一允许出现绝对路径的地方），
取值顺序：环境变量 `QV_XXX` → 仓库根下的默认位置。旧容器 `/root/amcp` 的兵底仅当
`$QV_ROOT/amcp` 不存在且 `/root/amcp` 真实存在时生效（非 root 用户读不到会被忽略）。
因此手动跑脚本时**不需要**先 `export QV_DATA`；只有数据在外置盘等非默认位置时才需要。

---

## 5. 回测接口

5.1 调用形式：

```sh
python3 qv.py run <strategy> [--set k=v ...]
python3 qv.py report [--run runs/<dir>]
```

5.2 `--set` 的值为 JSON 优先解析：`holdings=50`、`cost=true`、`risk=null` 均为合法写法；可重复指定。

5.3 主策略模块为 `factor.py`，其 `run()` 参数如下：

| 参数 | 取值 | 说明 |
|---|---|---|
| `arm` | `pb`/`pe`/`ps`/`roe`/`gm`/`nm`/`yoy_rev`/`yoy_np`/`vol60`/`mdd60`/`size`/`mom120`/五个多因子组合 | 选股因子（全名单见 `factor.py::SINGLE`/`MULTI`） |
| `holdings` | 整数 | 持仓数量，等权 |
| `rebalance` | `monthly`/`weekly` | 调仓频率 |
| `risk` | `None`/`trend`/`vol`/`both`/`dd` | 组合层风控类型 |
| `target_vol` | 浮点，默认 0.25 | `risk=vol` 的目标年化波动 |
| `dd_trigger` | 浮点，默认 0.15 | `risk=dd` 的回撤触发阈值 |
| `ma_window` | 整数，默认 200 | `risk=trend` 的均线窗口 |
| `cost` | 布尔 | 是否计交易成本，**回测须为 `true`** |
| `limit` | 布尔，默认 `true` | 是否建模涨跌停（买入日涨停剔除、卖出日跌停顺延），关掉回旧口径，见 `docs/LIMIT-IMPACT.md` |
| `delist` | 布尔，默认 `true` | 持仓期内退市的票是否按最后一个有价日清仓（`trades.csv` 的 `notes` 记一笔） |
| `include_last` | 布尔 | 是否将数据末日那个月的月末也当决策点（末日即决策日时不生成，无副作用） |
| `start` / `end` | `YYYY-MM-DD` | 回测区间 |

5.4 其余策略模块：`smallcap`（微盘轮动，同样支持 `limit` / `delist` / `cost`）、`etf_rot`（ETF 动量）、`fund`（基本面）、
`lhb`（龙虎榜事件）、`cb_dblow`（转债双低）。

---

## 6. 成本口径（COST-POLICY v1 / v2）

6.1 **v1（默认）**：买入成本 4.5 bp（佣金 2.5 bp + 滑点 2 bp）；卖出成本 4.5 bp。

6.2 印花税按卖出日分段：2023-08-28 之前 10 bp，之后 5 bp。

6.3 成本仅对名册变动部分双边计提；存续标的不计成本。

6.4 上述口径为固定值，**不得**在单次实验中调整。调整须以新版本成本政策发布，并重跑全部基线。

6.5 **v2（逐笔口径，`--set capital=<总资金>` 触发）**：佣金按
    `max(5.0, 成交额 × 0.025%)` 收（**含最低 5 元**，对小资金影响极大），另加过户费 0.001%（双边）、
    滑点 2 bp，印花同上。`capital=0` 或不传即退回 v1。

6.6 两套口径的差别必须写进结论：**60 万以上几乎无差（≤0.06pp）；20 万口径年化低 0.37pp**。
    报「这条策略年化多少」时，必须说明用的是哪套、资金规模多少，否则数字不可比。
    完整推导见 `docs/COST.md`。

---

## 7. 价格与复权口径

7.1 面板 `_panel()` 返回：`codes, OP, AC, RAW, MC, ST, TS, AGE, AGED, OUT, LIMUP, LIMDN`。

7.2 `OP` / `AC` 为后复权开盘价 / 收盘价，用于计算收益与净值。

7.3 `RAW` 为不复权真实价，**下单价与股数计算必须使用 `RAW`**。使用后复权价计算股数将导致数量错误。

7.4 合格池基本条件：非 ST、正常交易、`RAW >= 1.0`、上市满一年（`AGED >= 365` 自然日，真实 `ipoDate`）、
    未退市（`OUT == 0`）。`--set age=row` 退回行序号近似 `AGE >= 250`，仅供对照。

---

## 8. 时间口径

8.1 `monthly`：决策点为每个自然月的最后一个交易日；`weekly`：每周最后一个交易日。

8.2 买入时点为决策日的**下一交易日**，以当日**开盘价**成交（`entry = OP[b]`，后复权开盘价）。

8.3 卖出时点为下一期买入日开盘价；若下一期跨越数据末端，则按数据最后一日收盘价平仓。

8.4 当数据最后一日恰为决策日时，该期不生成（`b = S + 1 >= T` 时终止），须待下一交易日数据到位后生成。
此行为符合「决策日收盘出信号、次日开盘执行」的定义，非缺陷。

---

## 9. 输出规范

9.1 每次运行由 `save_run()` 生成目录 `runs/<YYYYmmdd-HHMM>_<strategy>/`，包含：

| 文件 | 内容 |
|---|---|
| `summary.json` | 汇总指标，判决依据 |
| `trades.csv` | 逐期换仓明细 |
| `nav.csv` | 净值序列（单列 `nav`，索引为日期） |

9.2 `summary.json` 字段：

```jsonc
{
  "strategy": "factor size+trend N=50",
  "strat":   {"total","cagr","sharpe","maxdd","by_year","period"},
  "bench":   {"total","cagr","sharpe","maxdd","by_year","period"},
  "excess_cagr": 0.0,
  "rebal": 0,
  "avg_replaced": 0.0
}
```

9.3 `trades.csv` 字段：`signal_date, buy_date, sell_date, n_pool, picks, replaced, w, gross, cost, net, nav, codes`
（`n_pool` 当期合格池大小；`picks` 实际持仓数；`gross` 本期毛收益；`cost` 本期成本率；`net` 扣费后；`codes` 本期名册）。

9.4 指标定义：

- `total` = 末值 / 首值 − 1
- `cagr` = (1 + total)^(1/年数) − 1
- `sharpe` = 期收益均值 / 标准差 × √年化因子；年化因子由 `freq` 决定（`"D"`→252，其他→12）。
  本仓库所有回测（`factor`/`smallcap`/`lhb`/`fund`）净值都是逐日推进，均传 `freq="D"`，
  即 Sharpe 一律按 √252 年化，与调仓频率（月频/周频）无关。
- `maxdd` = min(净值 / 累计最高净值 − 1)
- `by_year` = 各年度首尾净值比

9.5 基准定义为**当期合格池等权持有**，区间与策略同步，**不扣除成本**。
因此超额为「扣费后策略 − 未扣费合格池等权」，属保守口径。

9.6 净值只有单行（`strat` 为空）的运行结果视为无效记录，不得引用。

---

## 10. 判定规范

10.1 判定门槛须在 BRIEF 中预先写明，实验执行后不得变更。

10.2 选股类实验门槛（四条全过方为「通过」）：

1. 年化超额 ≥ +5 pp
2. Sharpe > 1.0
3. MaxDD 优于当期基线（具体数值由 BRIEF 指定）
4. 2025—2026 年超额为正

10.3 事件类实验门槛（四条全过方为「通过」）：

1. 单笔平均超额 ≥ +0.30 pp
2. t 值 ≥ 3.0（按公告日聚类）
3. 分年度 ≥ 4/6 年为正
4. 留出期 2025—2026 年为正

10.4 判定结论仅取「通过」或「不通过」。不设「部分通过」「有潜力」等中间结论。

10.5 事后从多个候选参数中择优所得的结果不具效力；如需采纳，须以新 BRIEF 预注册并重跑。

---

## 11. 实验管理

11.1 一项目标对应一份 BRIEF，内容须含：编号、假设、门槛、搜索空间、数据区间、成本口径、预期结论形式。

11.2 同一时间仅允许一个实验在跑；完成并记录后方可启动下一个。

11.3 所有实验及结论按序记录于 `LOOP.md`，格式：编号 / 实验名 / BRIEF 编号 / 结果 / 判定。

11.4 搜索空间须明确列出可变参数及其候选值；未列出的参数一律视为固定。

11.5 回测流程与口径变更须同步更新本文档，并在 `PROGRESS.md` 追加变更记录。

---

## 12. 缺陷清单（验收时逐项核对）

| 现象 | 判定 | 处置 |
|---|---|---|
| `IndexError: list index out of range` | 数据路径错误 | 检查 `QV_DATA` |
| 合格池为 0 / 无持仓 | 缓存损坏或数据缺失 | 检查缓存文件大小；重建 `load_pool()` |
| `nav.csv` 仅 1 行 | 运行失败，`strat` 为空 | 判为无效记录，不引用 |
| 最后一期缺失 | 数据末日即决策日 | 正常，待下一交易日 |
| 与上次结果存在小幅差异 | 数据增量、`end` 不同或缓存新旧 | 先比对 `period` 与数据版本 |
| 收益显著高于历史水平 | 疑似成本缺失或未来函数 | 核对 `cost=true` 与信号日/买入日顺序 |

---

## 13. 附录：标准执行序列

```sh
export QV_ROOT=$(pwd) QV_DATA=$QV_ROOT/data   # 可选：paths.py 默认值已是这两个
cd $QV_ROOT

# 1. 更新数据
uv run python tools/dl_daily.py --inc     # 增量补最近几天（全量：make data）
uv run python tools/dl_fin.py

# 2. 确认最新交易日
uv run python -c "import sys;sys.path.insert(0, '.');\
from qvstrategies.factor import load_pool;p=load_pool();\
print(max(df['date'].iloc[-1] for df in p.values()))"

# 3. 预注册（先写 BRIEF，含门槛与搜索空间）

# 4. 执行
uv run python qv.py run factor --set arm=size --set risk=trend --set holdings=50 \
        --set cost=true --set start=2020-12-01 --set end=2026-12-10

# 5. 查看结果
uv run python qv.py report

# 6. 按门槛逐条判定，记录至 LOOP.md
```
