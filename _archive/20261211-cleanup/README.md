# 2026-12-11 根目录清理 · 移动清单

根目录原来有 41 个 `.py`，只有 `qv.py` 是真入口。这次把 40 个一次性脚本归位，
根目录只留 `qv.py`。历史文档（`BRIEF*.md` / `REPORT*.md` / `LOOP.md` / `PROGRESS.md` /
`HANDOFF-*.md` / `PLAN-*.md`）里的旧路径**没有改写**——那些是当时的工作记录，
按本表对照即可。

## 1. 归档（`_archive/20261211-cleanup/`，统一加 `.deprecated` 后缀）

> 后缀是 `.py.deprecated`：不再维护、不保证能跑，改口径时不要照着它算。
> 文件依赖 `qvcore`，但加了后缀就无法 `import`，需要复活时先去掉后缀。

| 原路径 | 新路径 | 是什么 |
|---|---|---|
| `analyze_cbipo.py` | `_archive/20261211-cleanup/analyze_cbipo.py.deprecated` | 转债打新测算（BRIEF25 后续） |
| `cash.py` | `_archive/20261211-cleanup/cash.py.deprecated` | 空仓吃逆回购的增量测算（BRIEF34） |
| `cash_real.py` | `_archive/20261211-cleanup/cash_real.py.deprecated` | 同上，按真实费率 |
| `cash_repo.py` | `_archive/20261211-cleanup/cash_repo.py.deprecated` | 同上，GC001 回购 |
| `cbdn_clean.py` | `_archive/20261211-cleanup/cbdn_clean.py.deprecated` | 下修公告清洗 |
| `cbdn_econ.py` | `_archive/20261211-cleanup/cbdn_econ.py.deprecated` | 下修事件经济学（BRIEF44） |
| `check_1231.py` | `_archive/20261211-cleanup/check_1231.py.deprecated` | 12-31 资金够不够的一次性核对 |
| `combo.py` | `_archive/20261211-cleanup/combo.py.deprecated` | 双腿组合（BRIEF33） |
| `combo_live.py` | `_archive/20261211-cleanup/combo_live.py.deprecated` | 组合实盘信号（BRIEF40） |
| `combo_min.py` | `_archive/20261211-cleanup/combo_min.py.deprecated` | 组合最小实现（已被 combo_live 取代） |
| `combo_n.py` | `_archive/20261211-cleanup/combo_n.py.deprecated` | 组合 N 扫描 |
| `daily_risk.py` | `_archive/20261211-cleanup/daily_risk.py.deprecated` | 日频风控（BRIEF26） |
| `divlowvol.py` | `_archive/20261211-cleanup/divlowvol.py.deprecated` | 红利低波腿（BRIEF32） |
| `ipo_overlay.py` | `_archive/20261211-cleanup/ipo_overlay.py.deprecated` | 打新增益叠加（BRIEF46） |
| `pead.py` | `_archive/20261211-cleanup/pead.py.deprecated` | 业绩超预期（BRIEF22） |
| `probe_premium.py` | `_archive/20261211-cleanup/probe_premium.py.deprecated` | ETF 折溢价探测 |
| `rev5_signal.py` | `_archive/20261211-cleanup/rev5_signal.py.deprecated` | 5 日反转实盘信号 |
| `rev5d.py` | `_archive/20261211-cleanup/rev5d.py.deprecated` | 5 日反转（BRIEF27） |
| `riskfreq.py` | `_archive/20261211-cleanup/riskfreq.py.deprecated` | 风控频率网格（BRIEF37-39） |
| `shadow.py` | `_archive/20261211-cleanup/shadow.py.deprecated` | 影子账本 |
| `weekly_risk.py` | `_archive/20261211-cleanup/weekly_risk.py.deprecated` | 周频风控（BRIEF30） |
| `weekly_vol.py` | `_archive/20261211-cleanup/weekly_vol.py.deprecated` | 周频波动率（BRIEF36） |
| `xasset.py` | `_archive/20261211-cleanup/xasset.py.deprecated` | 跨资产（BRIEF23） |
| `xrisk.py` | `_archive/20261211-cleanup/xrisk.py.deprecated` | 跨资产风控（BRIEF24） |

## 2. 抓取脚本 → `tools/`（与 `dl_daily.py` 并列，仍可运行）

| 原路径 | 新路径 |
|---|---|
| `daily_bs_inc.py` | `tools/daily_bs_inc.py` |
| `daily_em_inc.py` | `tools/daily_em_inc.py` |
| `daily_tx_inc.py` | `tools/daily_tx_inc.py` |
| `fetch_cb.py` | `tools/fetch_cb.py` |
| `fetch_cbdn.py` | `tools/fetch_cbdn.py` |
| `fetch_cbipo.py` | `tools/fetch_cbipo.py` |
| `fetch_cbipo2.py` | `tools/fetch_cbipo2.py` |
| `fetch_div.py` | `tools/fetch_div.py` |
| `fetch_ipo.py` | `tools/fetch_ipo.py` |

> 日常增量请用 `tools/dl_daily.py --inc`；`daily_*_inc.py` 是当时的应急路径（tx/em 后端），
> 保留只为重放历史。都补了 `sys.path` 兜底，在任意 cwd 下 `python tools/xxx.py` 可以直接跑。

## 3. 展示脚本 → `tools/desk/`

| 原路径 | 新路径 |
|---|---|
| `gen_desk.py` | `tools/desk/gen_desk.py` |
| `gen_html.py` | `tools/desk/gen_html.py` |
| `gen_index.py` | `tools/desk/gen_index.py` |
| `gen_strategies.py` | `tools/desk/gen_strategies.py` |
| `log_day.py` | `tools/desk/log_day.py` |
| `mkbench.py` | `tools/desk/mkbench.py` |
| `mk_rebal.py` | `tools/desk/mk_rebal.py` |

## 4. 产物（`_archive/20261211-cleanup/artifacts/`）

`cash_nav.csv`、`cash_real_nav.csv`、`etf_premium.csv`、`both_weekly.log`、`vol_daily.log`、
`fix-1211.log`、`fix-1211-run1.log`、`策略总览.html` —— 都是上面脚本的历史输出，不是输入。
`bench.csv` 留在根目录：它是 `tools/desk/gen_html.py` 的输入，可由 `tools/desk/mkbench.py` 重新生成。
