# 我们回测一般怎么跑

> 写给兄弟看的版本。2026-12-11 整理。
> 一句话：**只有一套回测，入口是 `qv.py run`；先写 BRIEF（预注册门槛），再跑，跑完不管过不过都记账，不过不换参数重跑。**

---

## 0. 先分清三套东西，别混

| 名字 | 是什么 | 在哪 | 算不算「回测」 |
|---|---|---|---|
| `qv.py run` | **唯一的策略回测** | `/root/quant/qvstrategies/*.py` → `runs/` | ✅ 是，日常就这一套 |
| `replay/` | 5 分钟级重放（1008 tick / 21 天） | `/root/quant/replay/` | ❌ 是「日内执行的体检」，不是选股回测 |
| `sweep/all.json` | 参数扫描成绩单 | `replay/sweep/` | ❌ 是探索，不进判决 |

被问到「你们怎么回测」时，讲第一套。第二套只在问「实盘执行会不会走样」时才提。

---

## 1. 环境（不设这两个会读错目录）

```sh
export QV_ROOT=/root/quant
export QV_DATA=/root/quant/data
cd /root/quant
```

**坑**：`qvcore/core.py` 里 `DATA` 原来的默认值是 `~/shit-projects/quant-v2/data`（早年的旧路径，早就不存在）。
2026-12-11 已改成「优先 `ROOT/data`，不存在才回落旧路径」。但手动跑任何脚本前，**习惯性带上 `QV_DATA` 最稳**。

数据在 `data/all_daily_bs/*.csv.gz`：约 1.09 万个文件，一只票一个，字段
`date, open, close, pctChg, isST, tradestatus, volume, turn`。

---

## 2. 数据更新（跑之前先确认数据是新的）

```sh
python3 daily_tx_inc.py || python3 daily_bs_inc.py
```

- `daily_tx_inc.py`：腾讯批量拉增量，快，优先。
- `daily_bs_inc.py`：Baostock 兜底（**不要给它设 socket 超时**，同一出口 IP 多会话会互踢）。
- 小市值 / 因子类策略还要基本面：`data/fin/`。可转债要 `data/cb/`、`data/cbdn/`。

**确认最新日期**（比看日志快）：

```sh
python3 -c "
import sys; sys.path.insert(0,'/root/quant')
import pandas as pd
from qvstrategies.factor import load_pool
p=load_pool()
print(max(df['date'].iloc[-1] for df in p.values()))"
```

`load_pool()` 会把 1.09 万 csv 合并缓存成 `~/.cache/qvcache/daily_all_v2.pkl`（约 900MB）。
第一次或删缓存后要 **19 秒左右**重建；之后直接读缓存。**别随手删这个 pkl**，删了下次全部脚本第一次都慢。

---

## 3. 跑一条回测（唯一入口）

```sh
python3 qv.py list                      # 看有哪些策略

python3 qv.py run factor --set arm=size --set risk=trend --set holdings=50 \
        --set start=2020-12-01 --set end=2026-12-10

# bt 是同一个东西的别名
python3 qv.py bt smallcap --set holdings=20
```

`--set k=v` 的值会先尝试 JSON 解析，所以 `--set cost=true`、`--set holdings=50`、`--set risk=null` 都能直接写。
可重复 `--set`。

### 现有策略模块（`qvstrategies/`）

| 模块 | 说明 |
|---|---|
| `factor.py` | **主力**。因子/小市值/趋势风控全在这一个 `run()` 里 |
| `smallcap.py` | 微盘轮动（整族已结案） |
| `divlowvol`（在 factor 体系里） | 红利低波腿 |
| `etf_rot.py` | ETF 动量轮动 |
| `fund.py` | 基本面选股（低 PB / 高 ROE / 组合） |
| `lhb.py` | 龙虎榜事件 |
| `cb_dblow.py` | 转债双低 |

### `factor.run()` 关键参数

```python
run(arm="size",              # 因子：size / pb / pe / ps / roe / gm / nm / yoy_np /
                             #       vol60 / mom120 / mdd60 …
    holdings=50,             # 持仓只数（等权）
    rebalance="monthly",     # monthly / weekly
    risk=None,               # None / "trend" / "vol" / "dd"（组合层风控）
    target_vol=0.25,         # risk="vol" 时的目标波动
    dd_trigger=0.15,         # risk="dd" 的回撤触发
    ma_window=200,           # risk="trend" 的均线窗口
    cost=True,               # 是否扣成本（**一律 True**）
    include_last=False,      # True 时把「当前这个月的月末」也当月度决策点
    start="2020-12-01", end="2026-12-10")
```

---

## 4. 成本口径（COST-POLICY v1，不许自己改）

- 买：**4.5bp**（佣金 2.5bp + 滑点 2bp）
- 卖：**4.5bp**
- 印花税：2023-08-28 前 10bp，之后 5bp（`stamp_bp()` 按卖出日自动分段）
- 只对**名册变动**收双边成本；留存不收费（`period_cost()`）

汇报收益率时必须说「已扣费」。说「零滑点」的结论一律不算数——历史上就吃过这个亏
（日线动量那条 40 万基线靠一只票 + 零滑点，最后被预注册停止线终止）。

---

## 5. 复权与价格（这也是坑）

- `fac = cumprod(1 + pctChg/100) / close`，`ao = open*fac`、`ac = close*fac`：**后复权开/收**。
- 面板 `_panel()` 返回 `codes, OP, AC, RAW, MC, ST, TS, AGE`：
  - `OP/AC` 后复权（算收益）
  - `RAW` 不复权真实价（**下单价必须用它**，用后复权价买会算错股数）
  - `MC` 市值、`ST` 是否 ST、`TS` 是否正常交易、`AGE` 上市天数
- 选股资格一般是：`not ST & 正常交易 & RAW>=1.0 & AGE>=250`。

---

## 6. 时间口径（月末出信号，下一交易日收盘买）

- 决策点：`monthly` 取每个自然月的**最后一个交易日**；`weekly` 取每周最后交易日。
- 买入：决策日的**下一个交易日**，用当日收盘价（`b = S+1`）。
- 卖出：下一期买入日。
- **`b = S+1; if b >= T: break`** —— 数据最后一天刚好是月末时，这一期**不生成**，
  要等下一个交易日有价格后才落。所以 12-31 收盘后 plan 还停在上一期，01-04 才会出 12-31 这期。这是对的，别当 bug。

---

## 7. 存哪、怎么看结果

每次 `run` 由 `save_run()` 落一个目录：

```
runs/20261210-0801_factor/
├── summary.json   # 主结果
├── trades.csv     # 每期换仓明细
└── nav.csv        # 净值曲线（只有一列 nav，index 是日期）
```

```sh
python3 qv.py report                 # 看最新一次
python3 qv.py report --run runs/20261210-0801_factor
```

### summary.json 结构

```jsonc
{
 "strategy": "factor size+trend N=50",
 "arm": "size", "rebalance": "monthly", "risk": "trend",
 "strat": {"total","cagr","sharpe","maxdd","by_year":{...},"period":[起,止]},
 "bench": {同上},
 "excess_cagr": -0.05,      // 年化超额（小数）
 "rebal": 12,               // 换仓次数
 "avg_replaced": 0.4        // 平均每期换掉几成
}
```

### 指标定义（`qvcore/core.py::metrics`）

- `total` = 末值/首值 − 1
- `cagr` = (1+total)^(1/年数) − 1
- `sharpe` = 日收益均值/标准差 × √252（月频用 √12）
- `maxdd` = min(nav/cummax − 1)
- `by_year` = 每年首尾比

### 基准（bench）怎么算的

= **当期股票池等权持有**（不是沪深300、也不是等权全市场指数）。

源码 `factor.py` 第 380-405 行：每期取 `idx`（当期**合格池**，不是持仓 50 只），
用 `OP[b]` 买入、`OP[x]` 卖出，`bgross = mean(exb/eb - 1)`，然后

```python
vb = _path(AC, b, x, idb, eb)   # 池子等权的净值路径
for i, t in enumerate(range(b, x+1)): bench_pts.append((cal[t], bench_level*vb[i]))
bgross = float(np.mean(exb/eb - 1))
bench_level *= 1 + bgross
```

基准**不扣成本**（只有 strat 扣）。所以 `excess_cagr` 是「扣费后策略 − 不扣费池子等权」，
这是故意偏保守的口径：连这个都能跑赢，就是真超额。

> 面试/讨论时别说「对标沪深300」——我们从来不对标指数，对标的是**自己那条池子**。

---

`trades.csv` 每行：`signal_date, buy_date, sell_date, n_pool, picks, replaced, w, gross, cost, net, nav`。
查「哪一期亏的」就看这个。

---

## 8. 判决：四条门槛（每条 BRIEF 先写死，不能事后改）

**选股类（BRIEF30/32/33/37-39/42 那一套，主线）**

1. 年化超额 ≥ **+5pp**
2. Sharpe > **1.0**
3. MaxDD 优于基线（各 BRIEF 会写具体数，如 −20% / −24.2%）
4. 2025–2026 超额为正

**事件类（BRIEF22/44）**

1. 平均超额 ≥ **+0.30pp/笔**
2. t ≥ **3.0**（按公告日聚类）
3. 分年 ≥ **4/6 年为正**
4. 留出期 2025–2026 为正

**四条全过才算「活」**。差一条就是「不过」，记「不过」，**不换参数重跑、不扫参、不事后挑 N**。

---

## 9. 规矩（这是最容易被兄弟忽略的部分）

1. **一个 BRIEF 一个实验**：BRIEF 里先写门槛 + 搜索空间（能不能调 N、能不能换 hold），再跑。
2. **搜索空间固定**：写了「候选数 1，不改 N、不调阈值」，就真的一个都不改。扫参 = 事后拟合。
3. **不过就结案**：`LOOP.md` 队列表里记 `done: 结果 → x/4 不过`，然后开下一个。
4. **事后挑出来的不算数**：可转债下修 N=5 判死后 N=10/20 全过，也必须新开 BRIEF44 预注册重跑才认。
5. **只看完整表，不挑单个数字讲故事**（BRIEF39 原话）。
6. **一次只跑一个**，跑完记一笔再开下一个。

`LOOP.md` 是账本：上面是队列表（#1–#16），下面是每个实验的详细记录。
`BRIEF*.md` 是每个实验的立项书。

---

## 10. 组合层（不是回测，但会用到）

```sh
python3 combo_live.py     # 按两腿出下单清单 → paper/combo-plan.json
python3 mk_rebal.py       # 把 plan 渲染成能照着点的 COMBO-REBAL.md
python3 check_1231.py     # 只读：w 翻 1 时钱够不够、差多少
```

- `combo_live.py` **每天**都被 `qv-chain.sh`（18:00）重算一次，本身无副作用（只是重写 plan）。
- w 由「全市场等权指数 vs MA200」决定：上方=1（满仓 50 只），下方=0（这半仓全现金）。
- 2026-12-11 实测：等权在 MA200 下方 11.47%，近期不会翻 1。

---

## 11. 常见坑速查

| 症状 | 原因 / 处置 |
|---|---|
| 跑出 0 只 / `IndexError: list index out of range` | 没带 `QV_DATA`，读到不存在的旧路径；或缓存 pkl 是空文件（5 字节）→ 删掉重跑 `load_pool()` |
| `runs/` 里某条 nav.csv 只有 1 行 | 那次跑挂了（`strat: {}`），是废账，别引用；`gen_desk.pick()` 会自动跳过 |
| 最后一期没出 | 数据最后一天就是月末，正常，等下一交易日 |
| 结果和上次差一点 | 数据增量了 / `end` 不同 / 缓存新旧不同，先对 `period` |
| 策略超时 | `Pool(8)` 合并 1.09 万 csv，机器忙时会慢；缓存命中就是秒级 |
| 5 分钟重放和日线回测数字对不上 | 正常，重放只覆盖 21 天、10 只策略，是执行体检不是收益结论 |

---

## 12. 一条最短路径（抄这个跑）

```sh
export QV_ROOT=/root/quant QV_DATA=/root/quant/data
cd /root/quant
python3 daily_tx_inc.py || python3 daily_bs_inc.py
python3 qv.py run factor --set arm=size --set risk=trend --set holdings=50 \
        --set start=2020-12-01 --set end=2026-12-10
python3 qv.py report
```

然后打开 `runs/<最新>/summary.json`，对着四条门槛一条一条打勾。

**页面**：`http://172.28.1.1:8010/`（「策略总览」和「完整总览」跟这条链路同源）。
