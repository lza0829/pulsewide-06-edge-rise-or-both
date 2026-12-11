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
yosys -Q -p "
  read_verilog -I rtl $RTL
  hierarchy -check -top pwm_top
  proc; opt; fsm; opt; memory; opt
  check -assert
  stat
" 2>&1 | tee "$OUT/synth.log"
if grep -E '\\$_DLATCH|\\$dlatch' "$OUT/synth.log" >/dev/null 2>&1; then
  echo "SYNTH_FAIL latch_markers_present" | tee -a "$OUT/synth.log"
  exit 1
fi
if grep -Ei "inferred latch|latches were inferred" "$OUT/synth.log" >/dev/null 2>&1; then
  echo "SYNTH_FAIL inferred_latch_wording" | tee -a "$OUT/synth.log"
  exit 1
fi
echo "SYNTH_PASS no_latch_markers" | tee -a "$OUT/synth.log"
