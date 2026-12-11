HANDOFF · 量化软件 qv（2026-12-08 02:15）

目标：把散在 ~/shit-projects/quant-v2 的 20+ 脚本收成一个软件 qv，能在 sblinux 桌面启动器里点开。
不重写算法，只做壳 + 统一口径 + 桌面入口。

════════ 环境 ════════
- 机器：sblinux（ssh sb / sbtzk@10.56.116.5），Arch + niri，登录 shell 是 fish
- Python：/home/sbtzk/.venv-qv2/bin/python（3.13，pandas/numpy/requests），
          /home/sbtzk/.venv-qlib/bin/python（3.11，pyqlib）
- 现有项目：/home/sbtzk/shit-projects/quant-v2
- 数据：data/all_daily_bs（5454 只日线）、data/minute/adj（256 只 5 分钟）、data/etf、data/qlib/cn

════════ 目录结构（照这个建） ════════
/home/sbtzk/qv/
  qv.py              CLI：status / daily / report / serve / bt <name>
  core/              唯一口径：日历、复权、成本（COST-POLICY v1）、撮合
  data/              抓取与 QC 的薄封装（调用 quant-v2/newsys 现有脚本）
  research/          IC / 分位 / 归因的封装
  strategies/        一个策略一个文件：smallcap.py / etf_rot.py / orb.py / r1.py
  live/              每日增量、出信号、纸上账本
  reports/           生成的 index.html 与静态资源
  bin/qv             包装脚本 → .venv-qv2/bin/python /home/sbtzk/qv/qv.py "$@"
  bin/qv-serve.sh    启动 serve（8020），已在跑就直接 xdg-open
  DONE               完成标记

════════ 功能（最小可用） ════════
1) `qv status`：打印各数据集的完成度（all_daily_bs done 数、minute adj 文件数、最新 REPORT 编号）
2) `qv report`：读现有结果 JSON 生成 reports/index.html，含三块：
   - 因子体检（qlib_ic_result.json + qlib_ic2_result.json）
   - 小市值（smallcap_result.json / div_result.json / costsens_result.json）
   - ETF 轮动（etf_rot_result.json）
   每块一张表，红正绿负，附 REPORT 文件链接
3) `qv serve`：http.server 起在 127.0.0.1:8020，根目录 reports/，顺带把 REPORT*.md 挂到 /docs/
4) `qv bt smallcap|etf|orb|r1`：调用 quant-v2 现有脚本跑一次，输出到 qv/out/<name>/，并刷新 report
5) `qv daily`：调用增量抓取（若 quant-v2/newsys 里还没有 fetch_minute_daily.py，就先建一个：
   只抓当天 256 只 5 分钟，追加到 data/minute/raw，跑 QC；失败重试 3 次）

════════ 桌面入口（关键） ════════
写 ~/.local/share/applications/qv.desktop：
[Desktop Entry]
Type=Application
Name=量化台
Comment=qv · 因子/回测/报告
Exec=/home/sbtzk/qv/bin/qv-serve.sh
Icon=utilities-terminal
Terminal=false
Categories=Office;Finance;
然后 update-desktop-database ~/.local/share/applications（有就执行，没有忽略）。
验收：桌面启动器搜「量化台」能出现，点击后浏览器打开 http://127.0.0.1:8020。

════════ 规矩 ════════
- 不改 /home/sbtzk/shit-projects/quant-v2 下任何已有文件与 data/；只调用
- 成本口径统一用 quant-v2/newsys/COST-POLICY.md v1
- 不扫参、不联网下载新数据源、不碰 /root/amcp/sim、不 push
- 每步落文件，别只在聊天里说
- 完成后写 /home/sbtzk/qv/DONE，并在 /home/sbtzk/qv/README.md 里写用法

════════ 验收清单 ════════
[ ] qv status 有输出
[ ] qv report 生成 index.html，浏览器能看，含三块表
[ ] qv serve 起在 8020，curl 返回 200
[ ] qv bt smallcap 能跑通（复用现有脚本）
[ ] 启动器搜「量化台」能打开页面
[ ] README + DONE 存在

先做 1/2/3 + 桌面入口，做通了再做 4/5。遇到必须改现有代码才能跑通的地方，停下来写进 qv/NOTES.md，不要擅自改 quant-v2。
