HANDOFF · 虚拟盘档案（给新会话的接手人）
写于 2026-12-08 00:1x

任务：写一份《虚拟盘-档案.md》，把 kali 容器里的模拟炒股 App 和 8 只 bot 讲清。

一、它是什么
路径 /root/amcp/sim（手机 kali 容器，droidspaces）。不是回测，是每天跟实时行情跑的模拟盘：
- App：app.py（ThreadingHTTPServer，PORT=8002），前端 index.html（约 114KB 单文件）
- 引擎：botx.py（tick/买卖/费用/状态机，约 1400 行）
- 参数：profiles/*.json；状态：*-state.json；数据缓存：data/
- 调度：systemd timer 每 1–5 分钟 tick，只在交易日 09:30–11:35 / 13:00–15:05 真正动手
- 手机访问 http://172.28.1.1:8002，桌面图标「模拟操盘」

二、8 只 bot（各 5 万初始）
1) x-mom 动量轮动：mom20>5% 且站上 MA20/MA60；tp15/sl8；卖出动量转负、跌破20日线；3仓，单票30%
2) x-rev 超跌回归：RSI<30、回撤≥6%、不低于MA60×0.98；卖出回MA5+2%或RSI>62；tp8/sl5；5仓，18%
3) x-brk 唐奇安突破：破20日高+0.1%、量比≥1.2、站上MA20；卖出ATR×2跟踪、跌破10日线；tp20/sl7；4仓，22%
4) x-pb 回调买入：MA20>MA60、MA20上翘、回撤2–5%、贴MA10/20、量比≤1.2、RSI35–62、收阳；卖跌破MA20×0.96；tp6/sl3；4仓
5) x-cppi CPPI保本：评分≥60；仓位=3×(总资产−45000)/总资产，cap0.9；卖评分<45；tp10/sl6；5仓
6) x-ai：原按市场宽度 on/neutral/off + 评分；2026-12-07 改 algo=bench_eq「基准空仓」：
   开盘清仓、不下单、每天14:55后把 universe 等权涨跌幅累进 bench_nav，作为其他 bot 的标尺
7) bot 早期规则版（bot-config.json）：动量+止损混合
8) aggr 激进版（aggr-config.json）：8仓、高换手

三、状态与账本
state 字段：init/cash/pos{code:{sh,cost,name,frozen,frozenDate}}/realized/fees/
trades[](t,side,code,name,price,qty,amt,fee,reason)/equity[]/last/created/rebal/cashflow
T+1：买入写 frozen+frozenDate，refresh_frozen 次日解冻，当日不可卖
费用：calc_fee 买卖各 2.5bp，卖出加印花（日期分段）
12-04 收盘快照：合计19仓、现金约27.4万、已实现−1,981
x-mom 22965/3/−688；x-brk 40671/1/0；x-pb 50000/0/0；x-rev 50000/0/0；
x-cppi 36368/4/−412；bot 19757/4/−160；aggr 19774/6/−493

四、App 接口
/api/kline /quote /quotes /trends /indices /fastnews /ann /news /article /riskfeed
/api/quant /strategy /bot /aggr /x /x/<name> /suggest /watch /health /echarts.min.js
行情走东财 push2，报价/新闻/公告带缓存

五、前端 index.html
单文件暗色。顶部指数条；资讯区 #newsTabs 四个 tab：快讯 fast / 公告 ann / 新闻 news / 风险否决 risk
「风险否决」2026-12-07 新增：loadRisk() 拉 /api/riskfeed，顶部两行摘要（VETO 剔30天 / REDUCE 降权10天），
下面逐条事件（日期·代码、chip、原文标题、来源 rule|llm、命中词）

六、风险否决数据链
sblinux newsys/news_veto.py（规则表 v1.1 + pi 兜底）→ data/news/news_events.jsonl 与 veto_YYYYMMDD.json
→ push_news.sh 每15分钟 scp 到 kali /root/amcp/sim/data/news → app.py riskfeed()
定时：qv2-news.timer（15:10/20:10）、qv2-news-push.timer（每15分钟）

七、坑
- app.py 模块级没有 import os，函数里要 import glob as _glob, os
- 端口 8002，不是 8080/8081
- BrokenPipeError 栈是客户端提前断开，无害
- botx.py 40KB，env_edit_file 会 base64 失败，用 python 按标记插入
- 改完 ast.parse 再 restart
- 盘中别乱重启

八、它和量化的关系
这 8 只是古法规则（动量/突破/反转/回调/CPPI），正是 12-04～12-07 被逐条证伪的那一类。
只当对照组和 UI 演示，盈亏不能当证据；bench_eq 才是标尺。
真结论只认 sblinux 上 REPORT7–14 的预注册回测。

九、交付要求
文件名 虚拟盘-档案-20261208.md，写到 /root/amcp/sim/，同时拷一份到手机 Download
中文分节带日期；每个 bot 一小节：规则、参数、当前状态、最近成交
引用 state 要现场读并写时间戳；不改任何策略代码，只写文档
