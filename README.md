# 脉宽（pulsewide）

模块级可综合 Verilog · PWM 周期/占空/死区观测栈。

- 观测页 http://127.0.0.1:8300
- 控制面 http://127.0.0.1:13300
- `docker compose up -d --build`
- 页面只展示可读摘要与表格，不出现原始结构包。

## 高低边沿口径

「高低边沿」页的边沿戳记只有两种统计口径，整套仿真、页面与核验都用同一口径出账：

| 口径 | 编号 | 规则 |
| --- | --- | --- |
| 只计升高 | `edge_rise_only` | 戳记总数严格等于本圈内的电平升高次数，降低沿一律不计 |
| 升降都计 | `edge_both` | 戳记总数等于升高次数与降低次数的合计 |

- 同一份有翻转的完整圈样本上，两种口径算出的个数截然不同（短周期 7 / 15，长周期 1 / 3）。
- 四档样本全程统一：短周期多次翻转、长周期少量翻转、死区同低空隙、中途清相半残圈；
  常低无翻转对照在两种口径下都为零。
- 翻面：拨到另一侧后，多翻转与少翻转两份样本的戳记个数从旧口径列换到新口径列，
  各自换成新口径的值，不沿用旧数。
- 口径落盘在 `data/state/edge_caliber.json`，每次读取都重读该文件，冷启动后仍紧贴同一套口径；
  运行时生成 `rtl/active_edge.vh`，仿真试验台按落盘口径接线并打印 `EDGE_HEADER` 供对拍。
- 拨杆入口：页面「高低边沿」右上角按钮，或控制面 `POST /api/edges/caliber`（`{"caliber": "edge_both"}`）。
  本地临时用环境变量 `PULSE_EDGE_CALIBER` / `EDGE_CALIBER` 覆盖也可；环境变量在设置期间优先于落盘文件。

## 核验

```sh
sh scripts/run_sim.sh       # 波形巡检基线
sh scripts/run_edge.sh      # 边沿口径矩阵（5 样本 × 2 口径 × 64 拍）
sh scripts/run_synth.sh     # 综合晒单无锁存
sh scripts/run_neighbor.sh  # 双路旁听与并行读取
sh scripts/verify_task.sh   # 交付总验：页面互证 + 两件独立核验 + 翻面 + 冷启动
```

`scripts/verify_task.sh` 会把逐条结论写到 `data/runs/acceptance.json`，
页面互证读的是同一份口径台账：高低边沿页每档样本的戳记总数必须与占空对照页的
升高描述吻合；终局并读读的是同一份一致性结论，不借用另一套计数规则放行。
