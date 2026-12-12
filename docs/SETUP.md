# 从零搭建

## 0. 前置

| 依赖 | 版本 | 说明 |
|---|---|---|
| uv | ≥ 0.5 | 唯一需要手动装的；Python 由 uv 管（`.python-version` 固定 3.13） |
| make | 任意 GNU make | 也可以用下文的裸命令 |
| git | 任意 | 仅 clone 用 |

不需要系统 Python、不需要 pip、不需要预先建虚拟环境。

## 1. 取代码并装依赖

```bash
git clone <repo> quant && cd quant
make setup          # = uv sync --frozen
```

- 预计耗时：首次约 30~60 秒（下载 numpy/pandas/scipy 轮子，约 60MB）。
- 产物：`.venv/`（Python 3.13 + 5 个依赖，版本由 `uv.lock` 锁定）。
- `--frozen` 不会改 `uv.lock`；想升级依赖用 `uv lock --upgrade`，不要用 `uv sync` 隐式改锁。

## 2. 拿数据

```bash
make data SMALL=1   # 小样本：上市日表 + 票池前 20 只 + 全部 31 个报告期财务快照
make data           # 全量：上市日表 + 全市场 A 股日线 + 财务快照
```

| 模式 | 内容 | 数据量 | 预计耗时（家用宽带实测口径） |
|---|---|---|---|
| `SMALL=1` | 20 只 × 2019-01-01~今天；财务 31 期 | 约 16MB（财务占 14MB） | 3~10 分钟（2026-12-11 从零 clone 实测 3 分 26 秒：日线 20 只 113 秒 + 财务 31 期；网络差时明显更久） |
| 全量 | 约 5568 只（含退市）× 2019-01-01~今天；财务 31 期 | 约 320MB | 8~15 小时（baostock 限速，实测 10~25 秒/只，且不支持并发；财务约 2 分钟） |

- 日线写 `data/all_daily_bs/<代码>.csv.gz`，字段与仓库口径一致（不复权，见 `docs/DATA.md`）。
- 票池默认读 `data/universe_all.json`（**含退市**，当前 5568 只 = 上市 5224 + 退市 344；`SMALL=1` 只取前 20 只）。
  文件不存在时首次运行会从 baostock 现场生成，并同时写 `universe_all.json`（权威）与 `universe.json`（兼容视图）。
  换票池：`make data UNIVERSE=/path/to/list.json`。票池与数据不一致时用 `uv run python tools/rebuild_universe.py` 重建。
  退市早于 `--start` 的票默认跳过（区间内本来没数据），`--all-delisted` 可以全拉。
- 已存在的文件默认跳过；要重下加 `--force`：
- 全量下载建议放后台：`nohup make data > data-download.log 2>&1 &`（baostock 单会话串行，请勿开多进程并发，会互相卡死）。

```bash
uv run python tools/dl_daily.py --start 2019-01-01 --limit 20 --force
uv run python tools/dl_fin.py --force
```

- 只补最近一段（增量）：

```bash
uv run python tools/dl_daily.py --start 2026-01-01      # 会跳过已存在文件
```

> `tools/dl_daily.py` 默认走 baostock。备用 `--src em`（东财 push2his 前复权）字段不全且口径不同，只用于应急，不要拿它跑因子。

## 3. 数据质检

```bash
make check            # 缺文件只提示；截断/日期不连续/表头错 → 非零退出
make check STRICT=1   # 严格：缺任何文件都算失败（只适合核对同一份数据）
```

- 对照 `data/manifest.json`（5488 个文件的 sha256 / 行数 / 首末日期，快照日见文件里的 `generated`）。
- 小样本只有 20 只，会显示「缺失 5400+」；有错误的条目才会列在汇总里，**退出码只看错误数**，缺失不影响（除非 `STRICT=1`）。
- 小样本重新下载会得到比快照更新的行数，所以会显示 52 个「内容变化」，不是错误。
- 清单快照含 5454 只日线（含退市票）；baostock 的存续清单约 5200 只，所以全新全量下载后会「缺失」约 200~300 只已退市票，这不是错误。核对完自己的数据后用 `uv run python tools/verify_manifest.py --write` 重建清单即可。
- 首次跑全量后如果数据比清单新（更长的行数、更晚的末日），只会记为「内容变化」，不算错误。

## 4. 跑基线回测

```bash
make bt                                  # smallcap；持仓数按数据量自适应（小样本 N/3，≥150 只用 50）
make bt STRAT=factor SET="--set arm=pb"  # 因子回测（需要 fin/ 数据）
make bt SET="--set start=2024-01-01 --set end=2026-12-04"
```

输出目录 `runs/<YYYYmmdd-HHMM>_<策略>/`：

```
summary.json   # 唯一口径：strat.cagr / sharpe / maxdd / by_year，bench 同结构
nav.csv        # 组合净值（date,nav）
trades.csv     # 每期调仓明细
```

再渲染一页报告（`reports/<run>.md`）：

```bash
make report
uv run python qv.py report --run runs/20261211-1330_smallcap
```

## 5. 环境变量（都可选）

| 变量 | 默认 | 用途 |
|---|---|---|
| `QV_ROOT` | 本仓库根 | 代码、`runs/`、`reports/`、`paper/` 的位置 |
| `QV_DATA` | `$QV_ROOT/data` | 数据根；可指向外置盘 |
| `QV_AMCP` | `$QV_ROOT/amcp` | 虚拟盘/报表根（旧容器为 `/root/amcp`） |
| `QV_SIM` | `$QV_AMCP/sim` | 虚拟盘 state |
| `QV_QLIB` | `$QV_AMCP/qlib-report` | HTML 报表输出 |
| `QV_CACHE` | `~/.cache/qvcache` | 日线面板 pickle 缓存（可删，自动重建） |

例：数据放外置盘，代码随便放：

```bash
QV_DATA=/mnt/d/quant-data make bt
```

## 6. 目录结构

```
qv.py                统一入口：list/run/bt/report/daily/signal/paper/ipo/ic
qvcore/paths.py      路径唯一出口（本文件是全仓库唯一允许出现绝对路径的地方）
qvcore/core.py       成本口径、指标、run 落盘
qvcore/data.py       日线/ETF/分钟数据层
qvstrategies/        策略（每个模块提供 run(**kwargs)）
qvlive/              虚拟盘（signal/paper/ipo）
qvreports/           把 runs/ 渲染成 md
replay/              5 分钟级重放与参数扫描（不用于策略判决）
tools/dl_daily.py    日线下载（baostock / em）
tools/dl_fin.py      财务快照下载（东财）
tools/verify_manifest.py  数据清单生成与校验
docs/                SETUP / DATA / PIT / SPEC
```

## 7. 常见问题

- **`ModuleNotFoundError: qvcore`**：从仓库根跑，或 `uv run python qv.py ...`；`tools/` 里的脚本已自行把仓库根加进 `sys.path`。
- **东财 push2his 直连超时**：正常，部分网络被墙/被 WAF；日线用默认 baostock 即可。
- **`PermissionError: /root/amcp`**：非 root 用户读不到 `/root`，`paths.py` 已吞掉该异常；设 `QV_AMCP` 或用默认 `$QV_ROOT/amcp`。
- **缓存报 `NotImplementedError: dtype('<M8[us]')`**：旧版 pandas 写的 pickle。直接删 `~/.cache/qvcache/daily_all_v3.pkl`；代码里也已做异常回退重建。
- **想复现历史结论**：数据是每日快照，重新下载会得到更新的数据；需要严格复现时用 `data/manifest.json` 记录的行数/末日作为基准，或保留当时的数据副本。
