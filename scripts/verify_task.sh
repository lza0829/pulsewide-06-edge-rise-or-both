#!/bin/sh
# 交付总验：页面互证 + 两件独立核验 + 翻面契约 + 冷启动 + 邻路旁听。
# 波形/综合在本机用 .toolchain 下的 iverilog/yosys；缺失时用系统安装的同名工具。
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
if [ -d "$ROOT/.toolchain/bin" ]; then
  PATH="$ROOT/.toolchain/bin:$PATH"; export PATH
fi
cd "$ROOT"
mkdir -p "$ROOT/data/runs"
# 口径只认落盘 state；验收期间外层环境变量不得偷偷改口径。
unset PULSE_EDGE_CALIBER
unset EDGE_CALIBER
PYTHONPATH="$ROOT" python3 -m harness.acceptance --json "$ROOT/data/runs/acceptance.json"
echo "VERIFY_TASK_PASS"
