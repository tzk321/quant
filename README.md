# qv · A股量化回测系统

一套单口径的 A 股日频回测：数据统一从 `qvcore/data.py` 取，策略是 `qvstrategies/` 下带 `run()` 的模块，成本与指标口径写死在 `qvcore/core.py`，结论只认 `qv.py run`。路径全部经 `qvcore/paths.py`（支持 `QV_ROOT`/`QV_DATA` 等环境变量），数据可用自带工具重建（日线 baostock、财务东财）；路径只走 `qvcore/paths.py`，全仓无写死的本机路径（唯一例外是它对旧容器 `/root/amcp` 的兼容兜底）。实验纪律与判定门槛见 [docs/SPEC.md](docs/SPEC.md)。

```bash
make setup          # uv sync：建 .venv、锁版本装依赖
make data SMALL=1   # 小样本：前 20 只日线 + 全市场财务快照（约 5~10 分钟 / 17MB）
make check          # 数据质检：缺失 / 截断 / 日期不连续
make bt             # 基线回测 → runs/<时间戳>_smallcap/summary.json
```

- 从零搭建、耗时与数据量：[docs/SETUP.md](docs/SETUP.md)
- **回测方法论（数据源/复权/因子/撮合/成本/基准/指标/局限）：[docs/METHODS.md](docs/METHODS.md)**
- 数据字典（字段 / 来源 / 更新频率 / 如何重建）：[docs/DATA.md](docs/DATA.md)
- 时点纪律（财务按公告日而非报告期对齐）：[docs/PIT.md](docs/PIT.md)
- 回测与判决规范：[docs/SPEC.md](docs/SPEC.md)

> 只在本仓库内工作；不要改远程/容器里正在跑的副本。数据与 `runs/`、`reports/`、`paper/` 均在 `.gitignore` 中，唯一入库的数据描述文件是 `data/manifest.json`。
