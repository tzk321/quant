# 文献综述（Literature）

本文只干一件事：把**外部文献**里跟我们这套系统直接相关的结论列清楚，并逐条说明「对我们意味着什么」。
不是读书笔记，凡是不能落到我们的策略、代码或文档上的条目，不收。

**检索与校验方式**（2026-12-12 实测）：全部条目经 Crossref REST API 登记库校验，
`curl -s -o /dev/null -w "%{http_code}" https://api.crossref.org/works/<DOI>` 一律返回 `200`。
校验脚本见文末附录，可原样重跑。**没有一条是凭记忆写的**：期刊/卷/页取自 Crossref 返回的元数据。
Semantic Scholar 有 429 限流，未使用；中文期刊库（知网/万方）不在 Crossref，未检索到可靠条目，见 §5。

---

## 1. 回测过拟合与多重检验

### The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting and Non-Normality
- Bailey, D. H., & López de Prado, M. / 2014 / *The Journal of Portfolio Management* 40(5), 94–107 / DOI `10.3905/jpm.2014.40.5.094`（工作论文版 `10.2139/ssrn.2460551`）
- 结论：报告一个 Sharpe 之前，必须扣掉「试了多少次」带来的选择偏差。给定试验次数 N、样本长度 T、偏度 γ₃、峰度 γ₄，
  纯运气能达到的 Sharpe 上限是 `SR₀ = √Var(SR) · [(1-γ)·Φ⁻¹(1-1/N) + γ·Φ⁻¹(1-1/(N·e))]`（γ = Euler–Mascheroni ≈ 0.5772），
  校正后的 DSR 为 `Φ( (SR - SR₀)√(T-1) / √(1 - γ₃·SR + (γ₄-1)/4·SR²) )`。
- **对我们意味着什么**：我们 62 个 run / 23 份 BRIEF 全在同一个 2020-12 ~ 2026-12 区间上跑，`SPEC.md` §10.2 的四条门槛
  （年化超额 ≥ +5pp、Sharpe > 1.0、MaxDD 优于基线、25–26 超额为正）**全是单实验门槛，一条也没管 N**。
  Sharpe > 1.0 这个数字在 N=62 的情况下含义要打折：凭借运气从 62 次里挑出一次 Sharpe 很高的概率并不小。
  实现见 `qvcore/stats.py::deflated_sharpe` 与 `tools/dsr_report.py`，实测结论见 `docs/DSR.md`。

### The Probability of Backtest Overfitting（PBO / CSCV）
- Bailey, D. H., Borwein, J., López de Prado, M., & Zhu, Q. / 2016 / *The Journal of Computational Finance* 20(4) / DOI `10.21314/JCF.2016.322`
- 结论：把整段样本切成 S 组，反复取一半做「训练」一半做「测试」（组合对称交叉验证，CSCV），
  统计「训练集上最优的配置在测试集上的排名是否落到中位数以下」，这个频率就是过拟合概率 PBO。
  它不需要假设收益正态，也不需要知道真实策略空间的大小。
- **对我们意味着什么**：PBO 是我们**没有**的工具，但它要的输入我们其实已经具备——过去几十个 run 的净值曲线
  （`runs/*/nav.csv`）。也就是说「不同参数配置 × 同一段时间」的面板能直接从历史 run 里拼出第一版，
  不必重跑。这比 DSR 更直接：DSR 只判断「最好那条是否显著」，PBO 直接回答「我们的选优流程本身是否在自我欺骗」。
  列为下一步最高优先级（见 §6）。

### …and the Cross-Section of Expected Returns
- Harvey, C. R., Liu, Y., & Zhu, H. / 2016 / *The Review of Financial Studies* 29(1), 5–68 / DOI `10.1093/rfs/hhv059`
- 结论：文献里累计报告过 300 多个「显著」的截面因子，考虑到多重检验，新因子该用的 t 门槛不是 2.0 而是 **≈3.0**。
- **对我们意味着什么**：`SPEC.md` §10.3 事件类门槛写的是「t ≥ 3.0（按公告日聚类）」——这一条**已经踩在文献推荐线上**，
  是全仓唯一一处做对了多重检验门槛的地方（BRIEF44 可转债下修用它判过）。
  但选股类门槛（§10.2）仍然只对 Sharpe 说「> 1.0」，没有任何 t 值口径的等价约束；
  后续把选股类判决加上「IC/alpha 的 t 值 ≥ 3.0」这一条，比继续调 Sharpe 门槛更符合文献。

### A Reality Check for Data Snooping
- White, H. / 2000 / *Econometrica* 68(5), 1097–1126 / DOI `10.1111/1468-0262.00152`
- 结论：当你在同一份数据上比较很多个模型时，取「最好的那个」的统计量会严重高估；
  用 bootstrap 对**最大值统计量**做零分布，才能得到族的整体显著性（控制 FWER）。
- **对我们意味着什么**：这正是我们 BRIEF 系列的做法——每份 BRIEF 里比较若干候选（单因子 12 个、组合 5 个），
  然后挑超额最大的那个上报。White 的检验需要「所有候选在同一样本上的逐期表现」这个矩阵；
  我们的 `runs/` 里恰好每条策略都有 `nav.csv`，拼矩阵是可行的。当前**完全没做**，属于方法论缺口。

### A Test for Superior Predictive Ability
- Hansen, P. R. / 2005 / *Journal of Business & Economic Statistics* 23(4), 365–380 / DOI `10.1198/073500105000000063`
- 结论：White (2000) 的 Reality Check 对「明显很差的候选」太敏感、功效低；SPA 用 studentized 统计量并剔除劣质模型，
  在同样控制 FWER 的前提下功效更高。
- **对我们意味着什么**：我们的候选集里有大量**注定不行**的臂（比如 `factor` 的 12 个单因子里大半是噪声）。
  真要做族检验，直接上 SPA 比 Reality Check 更合适；不必自己发明。
  短期不需要：先把 PBO 做出来，PBO 对候选质量不敏感。

### Replicating Anomalies
- Hou, K., Xue, C., & Zhang, L. / 2020 / *The Review of Financial Studies* 33(5), 2019–2133 / DOI `10.1093/rfs/hhy131`
- 结论：452 个已发表异象，用 NYSE 断点 + 市值加权（把微盘股的影响剥掉）重做后，
  65% 过不了单检验门槛 |t| = 1.96，82% 过不了多重检验门槛 2.78；即便复现出来的，经济幅度也远小于原文。
- **对我们意味着什么**：**这条最扎心**。我们的 `factor` 策略持仓 N=50，池子是全 A（`qvstrategies/factor.py` 只按
  `60/00/30/68` 前缀筛，age_min=365 只挡新股），等权买入——本质上是「微盘 + 小市值」暴露。
  文献说的「微盘股制造的假异象」正好是我们这套系统的核心收益来源。
  `docs/LIMIT-IMPACT.md` 与成本口径 v2 的「最低 5 元佣金」处理是对的，但**市值加权 vs 等权**的敏感性我们从未测过。

### Backtesting
- Harvey, C. R., & Liu, Y. / 2015 / *The Journal of Portfolio Management* 42(1), 13–28 / DOI `10.3905/jpm.2015.42.1.013`
- 结论：回测报告应当把「haircut」显式化——按试验次数与相关性把 Sharpe 打折后再上报，
  并把「样本外」与「参数个数」写进报告，而不是只报一条漂亮的净值。
- **对我们意味着什么**：我们的 `qvreports/build.py` 渲染的报告里没有任何「试了多少次」的字段。
  最低成本的修补：summary.json 里加 `trials` 与 `dsr` 两个字段，报告页直接显示。
  这样每条历史结论都自带一个诚实的折扣系数，不用重跑。

### A Backtesting Protocol in the Era of Machine Learning
- Arnott, R., Harvey, C. R., & Markowitz, H. / 2019 / *The Journal of Financial Data Science* 1(1), 64–74 / DOI `10.3905/jfds.2019.1.064`
- 结论：给出一套可执行的回测纪律清单（先立假设再跑数、保留真样本外、记录全部尝试、成本必须进回测、参数个数要少）。
- **对我们意味着什么**：我们的 `SPEC.md` §1（预注册、不换参数重跑）已经在往这个方向走，
  缺的正是清单里的两条：**真样本外**（我们全是 2020-12 ~ 2026-12 全区间）与**记录全部尝试**（只有 23 份 BRIEF，62 个 run 无索引）。
  这两条分别对应任务 4（walk-forward）与任务 2（DSR 的 N 从 run 数量取）。

---

## 2. 因子与截面

### Common risk factors in the returns on stocks and bonds
- Fama, E. F., & French, K. R. / 1993 / *Journal of Financial Economics* 33(1), 3–56 / DOI `10.1016/0304-405X(93)90023-5`
- 结论：市场、规模（SMB）、价值（HML）三因子能解释大部分美股截面收益差。
- **对我们意味着什么**：我们的基准是**全市场等权**（`bench.csv` / summary.json 的 `bench`），不是市值加权指数，
  也不是三因子模型下的 alpha。所以「年化超额 11.74pp」里有相当一部分是**规模因子暴露**，不是真 alpha。
  这一点在 `docs/METHODS.md` 里没明说，只在 BRIEF47 附近隐含提到微盘影响；应补一句口径说明。

### A five-factor asset pricing model
- Fama, E. F., & French, K. R. / 2015 / *Journal of Financial Economics* 116(1), 1–22 / DOI `10.1016/j.jfineco.2014.10.010`
- 结论：在三因子上加盈利（RMW）与投资（CMA）；在美股，加入这两个后 HML 变得冗余。
- **对我们意味着什么**：我们 `factor` 的 12 个单因子里有 `roe/gm/nm`（盈利类）、`pb/pe/ps`（价值类），
  但没有投资因子（资产增速），也没有做**因子之间的冗余检验**。
  BRIEF19 的「17 个候选封闭搜索」是逐个比 Sharpe，不是做联合回归——所以「`size` 最好」这个结论有可能是
  因为它顺手吸收了盈利/投资的信息。补一个多元回归（Fama–MacBeth）比再加因子的价值更高。

### The other side of value: The gross profitability premium
- Novy-Marx, R. / 2013 / *Journal of Financial Economics* 108(1), 1–28 / DOI `10.1016/j.jfineco.2013.01.003`
- 结论：毛利率（毛利/总资产）的溢价强度与价值因子相当，且与价值因子相关性低。
- **对我们意味着什么**：我们的 `gm` 用的是东财 `XSMLL`（销售毛利率），**分母是营业收入，不是总资产**——
  与文献定义不同（文献是 GP/A）。这个差别会系统性偏好轻资产公司（软件/服务），
  而我们的池子是全 A（制造业占大头）。要么改字段，要么在 `docs/METHODS.md` 的因子定义表里注明「非 Novy-Marx 口径」。

### Value and Momentum Everywhere
- Asness, C. S., Moskowitz, T. J., & Pedersen, L. H. / 2013 / *The Journal of Finance* 68(3), 929–985 / DOI `10.1111/jofi.12021`
- 结论：价值与动量在 8 个市场/资产类别里都有稳定溢价，且两者**负相关**，合并后夏普显著高于单独使用。
- **对我们意味着什么**：我们 BRIEF23 做过「跨资产」、BRIEF33 做过「combo」，但 `factor` 主线里 `mom120` 只是 12 个单因子之一，
  从未与 `size` 做过正式的**负相关合并检验**（等权 zscore 的 `all12` 不算，那是把 12 个塞一起）。
  文献说这两条腿天然对冲——如果 `size` 与 `mom120` 的月收益相关系数确实是负的，
  那么「size+trend」的 trend 用 MA 择时，可能不如直接用动量选股。

### The relationship between return and market value of common stocks
- Banz, R. W. / 1981 / *Journal of Financial Economics* 9(1), 3–18 / DOI `10.1016/0304-405X(81)90018-0`
- 结论：小市值股票平均收益显著高于大市值（size effect 的原始文献）。
- **对我们意味着什么**：我们的 `size` 臂（`-MC`，流通市值倒数选前 N）就是这条的直系后代。
  但 Banz 的样本是 1936–1975 的美股，此后 size 溢价在美股基本消失（这也是后来 Fama-French 2015 里 SMB 变弱的原因）。
  我们拿 2021–2026 的 A 股验证出 size 有效，是「A 股尚未美股化」的**区域性结论**，
  不能当作永久 alpha——这一点决定了我们该关注**容量上限**（`BRIEF40-capital.md` 试过资金规模，方向对）。

---

## 3. A 股本土实证

### Size and value in China
- Liu, J., Stambaugh, R. F., & Yuan, Y. / 2019 / *Journal of Financial Economics* 134(1), 48–69 / DOI `10.1016/j.jfineco.2019.03.008`
- 结论：A 股不能用美股口径照搬。最关键的发现是**市值最小的 30% 股票带有「壳价值」期权**（借壳上市预期），
  其价格行为被污染，应剔除；剔除后，用**市盈率倒数（EP）**而非账面市值比（BM）构造的价值因子才稳健，
  由此提出 CH-3（市场、规模、EP）。
- **对我们意味着什么**：**这是全篇最该马上落地的一条**。我们的 `factor` 直接把 `-MC` 最小的一批买进来，
  正好是「壳价值污染区」；`pb`（BM 口径）在 12 个单因子里排不上号也许正是这个原因。
  两个具体动作：①`factor.py` 的资格条件加一条「剔除流通市值最小的 30%」做成开关，跑 A/B；
  ②把 `bm` 口径的价值因子换成 `1/pe`（我们已有 `pe`，方向 `-pe`），单独登记为一个臂。

### Fama–French in China: Size and Value Factors in Chinese Stock Returns
- Hu, G. X., Chen, C., Shao, Y., & Wang, J. / 2019 / *International Review of Finance* 19(1), 3–44 / DOI `10.1111/irfi.12177`
- 结论（原文摘要）：A 股**规模效应显著**（SMB 零成本组合月均 0.61%，t = 2.89），
  但**价值效应不稳健**（HML 与市场组合的平均溢价与 0 无显著差异）；SMB 是解释中国截面最强的因子。
- **对我们意味着什么**：与我们自己的实测高度一致——`factor` 里 `size` 臂最强，`pb/pe/ps` 三个价值臂都不出彩。
  这算一条**外部交叉验证**，可以在 README 或 BRIEF 里引用，说明「size 主导」不是我们数据挖出来的偶然。
  同时提醒：价值因子在我们这套系统里**没有可靠的外部支持**，别再为它调参。

### Cross-sectional stock return predictability in China
- Cakici, N., Chan, K., & Topyan, K. / 2017 / *The European Journal of Finance* 23(7–9), 581–605 / DOI `10.1080/1351847X.2014.997369`
- 结论：系统检验 A 股多个截面特征的可预测性，多数美股异象在 A 股不能稳定复现；能站住的特征数目有限。
- **对我们意味着什么**：我们 `factor` 一次性搜 12 个单因子 + 5 个组合，本质上是**异象动物园**式搜索，
  与 DSR 的 N 恰好对应。这条文献给我们的现实预期是：**搜出来的大多数不该当真**，
  只保留有外部支持的（size、EP）与有机制的（trend 择时）。

### Individualism and Momentum around the World
- Chui, A. C. W., Titman, S., & Wei, K. C. J. / 2010 / *The Journal of Finance* 65(1), 361–392 / DOI `10.1111/j.1540-6261.2009.01532.x`
- 结论：动量收益与「文化个人主义程度」正相关；集体主义市场（含东亚）动量弱。
- **对我们意味着什么**：我们 `mom120` 在中性池里表现平平，与这条一致；但 `risk=trend`（MA200 择时）在**时序**上有效，
  与时序动量/趋势跟踪不是一回事（文献讲的是截面动量）。这条提醒：别把「截面动量弱」误读成「趋势择时无效」，
  我们 BRIEF 里这两件事的命名需要区分（`mom120` = 截面动量；`risk=trend` = 时序均线择时）。

---

## 4. 交易成本与执行

### Optimal execution of portfolio transactions
- Almgren, R., & Chriss, N. / 2001 / *The Journal of Risk* 3(2), 5–39 / DOI `10.21314/JOR.2001.041`
- 结论：把执行拆成「冲击成本（随交易速度上升）」与「波动风险（随交易速度下降）」的权衡，
  给出最优执行路径（指数衰减形状），并明确冲击成本是**非线性**的。
- **对我们意味着什么**：我们的成本口径 v1/v2（`qvcore/core.py::period_cost`）是**线性**的
  （固定 4.5bp 或「佣金 + 过户费 + 2bp 滑点」），与单笔成交金额成正比，**没有容量弹性**。
  对 N=50、月频、调仓替换率约 17% 的规模，这套线性口径够用；但 `BRIEF40-capital.md` 想加资金规模时，
  线性口径会**系统性低估**大资金成本——这正是 Almgren-Chriss 说的非线性项。

### Anomalous Price Impact and the Critical Nature of Liquidity in Financial Markets
- Tóth, B., Lempérière, Y., Deremble, C., de Lataillade, J., Kockelkoren, J., & Bouchaud, J.-P. / 2011 / *Physical Review X* 1(2), 021006 / DOI `10.1103/PhysRevX.1.021006`
- 结论：单笔交易的**平方根冲击律**——价格冲击 ≈ Y·σ·√(Q/V)，只弱依赖于执行速度；这是跨市场的经验规律。
- **对我们意味着什么**：这是「加资金规模后成本怎么涨」的**唯一简单可落地**公式。
  我们手上有 `volume` 与 `pctChg`（可从 `data/all_daily_bs/*.csv.gz` 算 σ），
  所以能直接估「某只票买 N 万元」的冲击：`Q/V` 就是我们的成交额占当日成交额比例。
  当前 `docs/COST.md` 只讨论了固定 bp 与最低 5 元佣金，**没有容量维度**，建议补一节用平方根律做粗估。

### A Taxonomy of Anomalies and Their Trading Costs
- Novy-Marx, R., & Velikov, M. / 2016 / *The Review of Financial Studies* 29(1), 104–147 / DOI `10.1093/rfs/hhv063`
- 结论：很多异象在扣掉真实交易成本后不再显著；换手率高的异象最脆弱，低成本异象（如价值）反而更稳。
- **对我们意味着什么**：我们 `factor` 是**月频**、替换率约 17%，属于换手偏低的类型，这点是优势；
  但 `BRIEF37-39-freqgrid.md` 试过更高频，结论应当按这条文献的口径重新解读——
  「高频版本超额更高」在扣成本后才算数，我们的 v2 逐笔成本口径（含最低 5 元佣金）正是必需的。

### Trading Costs
- Frazzini, A., Israel, R., & Moskowitz, T. J. / 2018 / SSRN 工作论文 / DOI `10.2139/ssrn.3229719`
- 结论：用机构实际成交数据估计成本，发现「按 AUM 缩放后」异象净收益大幅下降，且成本对规模高度非线性。
- **对我们意味着什么**：与我们 `BRIEF40-capital.md` 的实测方向一致（资金越大、超额越薄）。
  这条给了一个外部锚点：成本随规模的非线性不是我们数据的问题，是行业事实。
  我们的 `--set capital=` 触发 v2 逐笔口径这个设计（`qvcore/core.py::period_cost`）是对的，可以继续沿这个方向做容量曲线。

---

## 5. 没找到的（诚实记录）

1. **中文期刊文献（知网/万方/《经济研究》《金融研究》）**：不在 Crossref 登记库内，本机无订阅入口，
   检索不到可校验的 DOI。因此本节的 A 股实证全部是**英文期刊里的中国样本研究**，
   没有一篇是中文原生文献。实事求是的说法是：**没找到可验证的中文文献**，只能用国际文献 + 我们自己的数据验证。
2. **「最低 5 元佣金 / 小资金约束」的专门文献**：检索无果。这属于券商合同条款层面的工程常识，
   不是学术问题。我们的处理（`COMM_MIN = 5.0`、`--set capital=` 触发逐笔口径）见 `docs/COST.md`，无文献可引。
3. **A 股涨跌停导致的「买不进/卖不出」建模文献**：只找到零散的实务讨论，没有可校验的高质量条目。我们的
   `qvcore/trading.py`（`limit_flags_mode` / `sell_plan`）是自建的，无法引文献背书。
4. **A 股「壳价值」的独立文献**：Liu-Stambaugh-Yuan (2019) 是主要来源，未找到第二篇独立的、可校验的实证。

---

## 6. 我们缺什么

按「补上之后对结论可信度提升最大」排序：

1. **PBO（CSCV）**——DSR 已实现（`qvcore/stats.py`、`tools/dsr_report.py`），基线 0.946 在 N=61 下 DSR = 0.862（不显著）；
   **PBO 还没做**。它是直接回答「我们的选优流程是否在骗自己」的工具，输入只需已有的 `runs/*/nav.csv`；
   walk-forward 里已经观测到 −0.85 的「训练/测试 Sharpe 负相关」，正是 PBO 要量化的东西。
2. **真样本外**——所有实验都在 2020-12 ~ 2026-12 全区间，参数选完再在同区间报数。
   `tools/walkforward.py` 已落地并跑出结果（`docs/WALKFORWARD.md`）：样本外 Sharpe 0.939，与全区间 0.945 几乎相同，
   但**选参没有加分**（固定 50/200 同窗口 0.950）、训练窗与测试窗 Sharpe 负相关（−0.85）。
   缺口仍在：只有 factor size+trend 一个策略、9 个候选组合，2022–2026 也不是从未看过的干净 holdout。
3. **壳价值/微盘污染的处置**——Liu-Stambaugh-Yuan (2019) 说最小 30% 市值该剔除。
   我们的 `size` 臂恰恰买最前面的微盘，这是最容易证伪的一环，**必须在 `factor.py` 里做成开关跑 A/B**。
4. **基准口径**——基准是全市场等权（不是市值加权、也不是三因子），所以「超额 11.74pp」里混着规模因子暴露。
   要么换基准、要么在报告里明确写出这一点，否则读者会把 beta 当 alpha。
5. **容量/冲击成本**——成本口径是线性的，没有平方根律那一项。做容量曲线（`--set capital=`）时要标出
   「超过这个资金，成本口径不再可信」。

---

## 附录：DOI 校验脚本

```sh
for doi in 10.3905/jpm.2014.40.5.094 10.2139/ssrn.2460551 10.21314/JCF.2016.322 \
           10.1093/rfs/hhv059 10.1111/1468-0262.00152 10.1198/073500105000000063 \
           10.1093/rfs/hhy131 10.3905/jpm.2015.42.1.013 10.3905/jfds.2019.1.064 \
           10.1016/0304-405X\(93\)90023-5 10.1016/j.jfineco.2014.10.010 \
           10.1016/j.jfineco.2013.01.003 10.1111/jofi.12021 10.1016/0304-405X\(81\)90018-0 \
           10.1016/j.jfineco.2019.03.008 10.1111/irfi.12177 10.1080/1351847X.2014.997369 \
           10.1111/j.1540-6261.2009.01532.x 10.21314/JOR.2001.041 \
           10.1103/PhysRevX.1.021006 10.1093/rfs/hhv063 10.2139/ssrn.3229719 ; do
  printf '%s  %s\n' "$(curl -s -o /dev/null -w '%{http_code}' "https://api.crossref.org/works/$doi")" "$doi"
done
# 期望：全部 200
```
