#!/bin/sh
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
# 本机便携工具链（若存在）优先；Docker/系统工具照常使用
if [ -d "$ROOT/.toolchain/bin" ]; then
  PATH="$ROOT/.toolchain/bin:$PATH"; export PATH
fi
OUT="$ROOT/data/runs"
mkdir -p "$OUT"
cd "$ROOT"
PYTHONPATH="$ROOT" python3 -m harness.edge_caliber gen-header >/dev/null
RTL="rtl/period_counter.v rtl/duty_compare.v rtl/deadtime_insert.v rtl/edge_stamp.v rtl/mid_reload.v rtl/dual_channel.v rtl/fault_sticky.v rtl/batch_pack.v rtl/pwm_shaper.v rtl/pwm_top.v"
iverilog -g2012 -I rtl -o "$OUT/neighbor.vvp" $RTL tb/tb_neighbor_dual.v
vvp "$OUT/neighbor.vvp" | tee "$OUT/neighbor.log"
grep -q "TB_PASS" "$OUT/neighbor.log"
PYTHONPATH="$ROOT" python3 -m harness.dual_slot verify --log "$OUT/neighbor.log"
echo "NEIGHBOR_SCRIPT_PASS"
