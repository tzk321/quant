# qv · A股量化回测系统
# 常用：make setup / make data SMALL=1 / make check / make bt / make report

SHELL := /bin/sh
PY ?= uv run python
DATA ?= $(if $(QV_DATA),$(QV_DATA),data)
UNIVERSE ?= $(DATA)/universe_all.json
START ?= 2019-01-01
END ?= $(shell date +%Y-%m-%d)
FIN_START ?= 2019-03-31
STRAT ?= smallcap
SMALL ?=
INC ?=
ifeq ($(SMALL),1)
  LIMIT := 20
  HOLDINGS ?= 5
else
  LIMIT := 0
  # 持仓数按数据量自适应：≥150 只票用 N=50，小样本自动降到 N/3（最少 3）
  N_DATA := $(words $(wildcard $(DATA)/all_daily_bs/*.csv.gz))
  HOLDINGS ?= $(shell n=$(N_DATA); if [ $$n -ge 150 ]; then echo 50; elif [ $$n -lt 9 ]; then echo 3; else echo $$((n/3)); fi)
endif
SET ?=
STRICT_FLAG := $(if $(STRICT),--strict,)

.PHONY: help setup data listing check bt report clean

help:
	@echo "make setup            uv sync（建 .venv、装依赖，锁版本；首次 30~60 秒）"
	@echo "make data            全量日线 + 财务快照（票池 universe_all.json，约 5568 只 / 8~15 小时）"
	@echo "make data SMALL=1    小样本：全量池前 20 只 + 财务快照（从零 clone 实测约 3~5 分钟 / 16MB）"
	@echo "make data UNIVERSE=… 换票池文件（默认 data/universe_all.json，含退市）"
	@echo "make data INC=1      增量：只补已有文件末行之后的数据（文件不存在才全量）"
	@echo "make listing         上市/退市日表 listing.json（上市满一年的判定用它，约 1.5 分钟）"
	@echo "make check           数据质检（对照 data/manifest.json）"
	@echo "make bt              跑一条基线回测（默认 smallcap，STRAT/HOLDINGS/SET 可改）"
	@echo "make report          渲染最新一次 run 的报告"
	@echo "make clean           删 runs/ reports/（不动 data/）"

setup:
	uv sync --frozen

data: listing
	$(PY) tools/dl_daily.py --start $(START) --end $(END) --limit $(LIMIT) --universe $(UNIVERSE) $(if $(INC),--inc,)
	$(PY) tools/dl_fin.py --start $(FIN_START) --end $(END)

# 上市/退市日表：factor 的「上市满一年」默认走真实 ipoDate，缺这份文件会退化成行序号口径（BRIEF47）
listing:
	$(PY) tools/dl_listing.py $(if $(INC),--inc,)

check:
	$(PY) tools/verify_manifest.py --data $(DATA) $(STRICT_FLAG)

bt:
	$(PY) qv.py bt $(STRAT) --set holdings=$(HOLDINGS) $(SET)

report:
	$(PY) qv.py report

clean:
	rm -rf runs reports
