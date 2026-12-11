#!/bin/sh
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
# 本机便携工具链（若存在）优先；Docker/系统安装的 iverilog 照常使用
if [ -d "$ROOT/.toolchain/bin" ]; then
  PATH="$ROOT/.toolchain/bin:$PATH"; export PATH
fi
OUT="$ROOT/data/runs"
mkdir -p "$OUT"
cd "$ROOT"
# 按落盘口径重生成 active_edge.vh，保证冷启动后仍是同一套计数口径
PYTHONPATH="$ROOT" python3 -m harness.edge_caliber gen-header >/dev/null
RTL="rtl/period_counter.v rtl/duty_compare.v rtl/deadtime_insert.v rtl/edge_stamp.v rtl/mid_reload.v rtl/dual_channel.v rtl/fault_sticky.v rtl/batch_pack.v rtl/pwm_shaper.v rtl/pwm_top.v"
iverilog -g2012 -I rtl -o "$OUT/edge.vvp" $RTL tb/tb_pwm_edge.v
vvp "$OUT/edge.vvp" | tee "$OUT/edge.log"
grep -q "TB_PASS" "$OUT/edge.log"
# 口径契约：RTL 逐拍记录与 harness.edge_caliber 模型/翻面不变量对拍
PYTHONPATH="$ROOT" python3 -m harness.edge_caliber verify --log "$OUT/edge.log"
echo "EDGE_SCRIPT_PASS"
