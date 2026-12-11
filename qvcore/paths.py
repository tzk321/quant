"""路径唯一出口。

全项目（含 tools/）只从这里取路径，不再写死绝对路径。全部支持环境变量覆盖：

  QV_ROOT   项目根：代码、runs/、reports/、paper/   默认 = 本文件的上两级目录
  QV_DATA   数据根：data/                            默认 = $QV_ROOT/data
  QV_AMCP   amcp 根：sim/、qlib-report/              默认 = $QV_ROOT/amcp
  QV_SIM    虚拟盘目录                               默认 = $QV_AMCP/sim
  QV_QLIB   qlib 报表目录                            默认 = $QV_AMCP/qlib-report
  QV_CACHE  日线面板缓存                             默认 = ~/.cache/qvcache

例：把数据放到外置盘
  QV_DATA=/mnt/d/quant-data python qv.py list

历史兼容：旧容器里代码在 /root/quant、amcp 在 /root/amcp；未显式设 QV_AMCP 且
$QV_ROOT/amcp 不存在时，自动退回 /root/amcp（仅当该目录真实存在）。
"""
import os
from pathlib import Path

__all__ = ["ROOT", "DATA", "AMCP", "SIM", "QLIB", "CACHE", "RUNS", "REPORTS", "PAPER"]


def _env(name):
    v = os.environ.get(name)
    return Path(v).expanduser().resolve() if v else None


ROOT = _env("QV_ROOT") or Path(__file__).resolve().parents[1]
DATA = _env("QV_DATA") or ROOT / "data"

_LEGACY_AMCP = Path("/root/amcp")
AMCP = _env("QV_AMCP") or ROOT / "amcp"
if _env("QV_AMCP") is None and not AMCP.exists():
    try:
        if _LEGACY_AMCP.is_dir():
            AMCP = _LEGACY_AMCP
    except OSError:
        pass  # 非 root 用户读不到 /root，忽略

SIM = _env("QV_SIM") or AMCP / "sim"
QLIB = _env("QV_QLIB") or AMCP / "qlib-report"
CACHE = _env("QV_CACHE") or Path.home() / ".cache" / "qvcache"

RUNS = ROOT / "runs"
REPORTS = ROOT / "reports"
PAPER = ROOT / "paper"


def ensure(*dirs):
    """按需建目录（import 时不建，避免只读场景产生副作用）。"""
    for d in dirs:
        Path(d).mkdir(parents=True, exist_ok=True)
