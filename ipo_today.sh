#!/bin/sh
# 打新清单出单（BRIEF46 第一级）。可挂 systemd timer / cron，每天 18:02 跑一次。
# 只出清单不下单；结果写 paper/ipo-today.json + 追加 paper/ipo.log
cd "$(dirname "$0")" || exit 1
: "${QV_ROOT:=$(pwd)}"
export QV_ROOT
export QV_DATA="${QV_DATA:-$QV_ROOT/data}"
mkdir -p "$QV_ROOT/paper"
{
  echo "=== $(date '+%Y-%m-%d %H:%M:%S')"
  python3 qv.py ipo
  echo ""
} >> "$QV_ROOT/paper/ipo.log" 2>&1
