# qv · A股量化回测系统
# 常用：make setup / make data SMALL=1 / make check / make bt / make report

SHELL := /bin/sh
PY ?= uv run python
DATA ?= $(if $(QV_DATA),$(QV_DATA),data)
START ?= 2019-01-01
END ?= $(shell date +%Y-%m-%d)
FIN_START ?= 2019-03-31
STRAT ?= smallcap
SMALL ?=
ifeq ($(SMALL),1)
  LIMIT := 20
  HOLDINGS ?= 5
else
  LIMIT := 0
  HOLDINGS ?= 50
endif
SET ?=
STRICT_FLAG := $(if $(STRICT),--strict,)

.PHONY: help setup data check bt report clean

help:
	@echo "make setup            uv sync（建 .venv、装依赖，锁版本）"
	@echo "make data            全量日线 + 财务快照（约 300MB / 2~4 小时）"
	@echo "make data SMALL=1    小样本：前 20 只 + 财务快照（约 1 分钟 / 1MB）"
	@echo "make check           数据质检（对照 data/manifest.json）"
	@echo "make bt              跑一条基线回测（默认 smallcap，STRAT/HOLDINGS/SET 可改）"
	@echo "make report          渲染最新一次 run 的报告"
	@echo "make clean           删 runs/ reports/（不动 data/）"

setup:
	uv sync --frozen

data:
	$(PY) tools/dl_daily.py --start $(START) --end $(END) --limit $(LIMIT)
	$(PY) tools/dl_fin.py --start $(FIN_START) --end $(END)

check:
	$(PY) tools/verify_manifest.py --data $(DATA) $(STRICT_FLAG)

bt:
	$(PY) qv.py bt $(STRAT) --set holdings=$(HOLDINGS) $(SET)

report:
	$(PY) qv.py report

clean:
	rm -rf runs reports
