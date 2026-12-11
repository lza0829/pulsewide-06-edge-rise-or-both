"""边沿戳记口径唯一事实源（single source of truth）。

题面给了两种统计口径：

- ``edge_rise_only`` 只计升高：边沿戳记总数严格等于本窗内的电平升高次数，
  降低沿一律不得计入。
- ``edge_both`` 升降都计：边沿戳记总数等于本窗升高次数与降低次数的合计。

四档样本（短周期多次翻转 / 长周期少量翻转 / 死区同低空隙 / 中途清相半残圈）
必须在同一份口径下全程统一；常低（无翻转）对照在两口径下都为零。

本模块负责：

1. 口径选择的持久化（``data/state/edge_caliber.json``），冷启动后仍读同一口径；
2. 生成 ``rtl/active_edge.vh`` 供 ``pwm_top`` 与试验台按口径接线（清晰可复核）；
3. 用与 ``tb/tb_pwm_edge.v`` 采样约定逐拍一致的相位模型给出每档样本的
   升高/降低/戳记总数预言；
4. 解析 ``data/runs/edge.log`` 的 EDGE_BEAT / EDGE_SUM，做逐样本口径对拍；
5. 翻面契约：拨到另一侧时，多翻转（short）与少翻转（long）两份样本的戳记
   个数按新口径互换对应；
6. 页面一致性：高低边沿页戳记个数与占空对照页升高描述同源。

RTL 侧 ``tb/tb_pwm_edge.v`` 在真实 Icarus 仿真里把 5 个样本 × 2 口径 × 64 拍
全部跑了一遍并逐拍打印 EDGE_BEAT，``verify`` 子命令把日志与模型逐拍对拍。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"
STATE_FILE = ROOT / "data" / "state" / "edge_caliber.json"
HEADER = ROOT / "rtl" / "active_edge.vh"
VERIFY_JSON = RUNS / "edge_verify.json"
EDGE_LOG = RUNS / "edge.log"

WINDOW = 64

CALIBER_RISE = "edge_rise_only"  # 只计升高
CALIBER_BOTH = "edge_both"       # 升降都计
CALIBERS: tuple[str, ...] = (CALIBER_RISE, CALIBER_BOTH)
MODE_OF: dict[str, int] = {CALIBER_RISE: 0, CALIBER_BOTH: 1}
CALIBER_LABELS: dict[str, str] = {
    CALIBER_RISE: "只计升高",
    CALIBER_BOTH: "升降都计",
}
CALIBER_RULES: dict[str, str] = {
    CALIBER_RISE: "边沿戳记总数只数 0→1 的升高沿，降低沿一律不计。",
    CALIBER_BOTH: "升高沿与降低沿各记一记，戳记总数等于升高+降低次数。",
}

# 样本定义：name 与 data/fixtures/scenario_names.txt 末尾五路同名对应。
# c 为中途清相拍位（None 表示全程不清相）。
SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "short",
        "cid": 0,
        "name": "短周期多次翻转",
        "c": None, "period": 8, "duty": 3, "dead": 0,
        "role": "窗内翻转次数多：短周期一圈只有八拍",
    },
    {
        "id": "long",
        "cid": 1,
        "name": "长周期少量翻转",
        "c": None, "period": 32, "duty": 4, "dead": 0,
        "role": "窗内翻转次数少：长周期一圈三十二拍",
    },
    {
        "id": "dead",
        "cid": 2,
        "name": "死区同低空隙核",
        "c": None, "period": 16, "duty": 8, "dead": 3,
        "role": "高低切换时插入同低空隙，电平翻转与戳记仍然统一",
    },
    {
        "id": "half",
        "cid": 3,
        "name": "中途清相半残圈",
        "c": 8, "period": 16, "duty": 6, "dead": 0,
        "role": "中途触发清相把相位拨回 0，跑完的半残圈也守同一口径",
    },
    {
        "id": "flat",
        "cid": 4,
        "name": "常低无翻转对照",
        "c": None, "period": 16, "duty": 0, "dead": 0,
        "role": "全程无翻转：两口径下戳记都必须为零",
    },
]
SCENARIO_BY_ID = {s["id"]: s for s in SCENARIOS}

# 翻面台账：多翻转（short）与少翻转（long）两份样本的戳记个数在新口径下互换。
# 这是题面强制的翻面不变量。
PAIR_IDS = ("short", "long")


# --------------------------------------------------------------------------- #
# 口径选择与持久化
# --------------------------------------------------------------------------- #
def env_caliber() -> str | None:
    for key in ("PULSE_EDGE_CALIBER", "EDGE_CALIBER"):
        value = os.environ.get(key)
        if value in CALIBERS:
            return value
    return None


def _persist(caliber: str) -> None:
    """把口径连同说明原子落盘（供冷启动后重读）。"""
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "caliber": caliber,
        "label": CALIBER_LABELS[caliber],
        "rule": CALIBER_RULES[caliber],
        "cold_start": "冷启动后重读本文件，保持同一套边沿计数口径",
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def get_caliber() -> tuple[str, str]:
    """返回 (口径 id, 来源 env|file|default)，每次重读以便外部拨杆即时生效。

    若落盘文件缺失（全新检出），把默认口径就地补写一次：这样“冷启动后仍紧贴
    同一套计数口径”在第一次读取之后就成立，不会随进程重启漂到别处。
    """
    env = env_caliber()
    if env is not None:
        return env, "env"
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        cal = data.get("caliber")
        if cal in CALIBERS:
            return cal, "file"
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    try:
        _persist(CALIBER_RISE)
    except OSError:
        return CALIBER_RISE, "default"
    return CALIBER_RISE, "default"


def set_caliber(caliber: str) -> str:
    if caliber not in CALIBERS:
        raise ValueError(f"未知边沿口径: {caliber!r}，可选 {CALIBERS}")
    _persist(caliber)
    write_header(caliber)
    return caliber


def write_header(caliber: str | None = None) -> str:
    """把口径写成 rtl/active_edge.vh，供所有仿真/综合 runner 前置生成。"""
    if caliber is None:
        caliber, _src = get_caliber()
    both = 1 if MODE_OF[caliber] == 1 else 0
    HEADER.write_text(
        "// 本文件由 harness.edge_caliber 按 data/state/edge_caliber.json 生成，勿手改\n"
        "`ifndef ACTIVE_EDGE_VH\n"
        "`define ACTIVE_EDGE_VH\n"
        f"`define EDGE_BOTH_DEFAULT {both}\n"
        f'`define EDGE_CALIBER "{caliber}"\n'
        "`endif\n",
        encoding="utf-8",
    )
    return str(HEADER)


def caliber_options() -> list[dict[str, str]]:
    return [
        {"id": c, "label": CALIBER_LABELS[c], "rule": CALIBER_RULES[c]}
        for c in CALIBERS
    ]


# --------------------------------------------------------------------------- #
# 逐拍参考模型（与 RTL 的流水线延迟、死区插入、使能门控、基准拍逐拍对齐）
# --------------------------------------------------------------------------- #
# 试验台在使能前先走 3 个稳定拍（enable=0），第 0 拍记录的是这 3 拍之后的状态；
# 模型在计数窗之前先走 SETTLE_BEATS=2 拍，窗内第一拍再走一拍，合计 3 拍对齐。
SETTLE_BEATS = 2


def simulate_case(spec: dict[str, Any], mode: int, wlen: int = WINDOW) -> dict[str, Any]:
    """逐拍复刻 pwm_top 走一拍的定义，返回窗口内的 pwm_p 与戳记序列。

    与 RTL 对齐的要点：
      * reset 后先有 3 拍 enable=0 的稳定期（此时 mid_reload 已装载设定），
        模型走 SETTLE_BEATS=2 拍 + 窗内首拍 1 拍与之对齐；
      * deadtime_insert 的输出、周期计数、戳记都在同一时钟沿按“沿前状态”更新；
      * 戳记在使能第一拍只取基准（primed），不计成一个沿；
      * 计数窗第 0 拍记录的是使能后第一拍的稳定值。
    """
    period, duty, dead, c = spec["period"], spec["duty"], spec["dead"], spec["c"]
    count = 0
    prev_raw = 0
    gap = 0
    rg = fg = 0
    out_high = 0
    out_low = 1
    stamp_prev = 0
    primed = False
    rise = 0

    def raw() -> int:
        return 1 if count < duty else 0

    def step(clear_pulse: int, enable: int) -> None:
        nonlocal count, prev_raw, gap, rg, fg, out_high, out_low
        nonlocal stamp_prev, primed, rise
        # 1) deadtime_insert：按沿前状态算出下一个 rg/fg/gap 与输出
        rh = raw()
        if rh and not prev_raw:
            nrg, nfg, ngap = 1, 0, dead
        elif (not rh) and prev_raw:
            nrg, nfg, ngap = 0, 1, dead
        elif gap != 0:
            nrg, nfg, ngap = rg, fg, gap - 1
        else:
            nrg, nfg, ngap = 0, 0, 0
        # 输出用沿前的 rg/fg/gap 判定（寄存器更新前）
        if rg and gap != 0:
            nout_high, nout_low = 0, 0
        elif fg and gap != 0:
            nout_high, nout_low = 0, 0
        else:
            nout_high, nout_low = rh, (0 if rh else 1)
        # 2) edge_stamp：用沿前的 out_high（即 pwm_p）判沿
        sample = out_high
        if enable:
            if not primed:
                stamp_prev = sample
                primed = True
            else:
                if sample and not stamp_prev:
                    rise += 1
                elif (not sample) and stamp_prev and mode == 1:
                    rise += 1
                stamp_prev = sample
        # 3) period_counter：清相优先于回绕
        if not enable:
            pass
        elif clear_pulse:
            count = 0
        elif count >= period - 1:
            count = 0
        else:
            count += 1
        # 4) 提交寄存器
        prev_raw, rg, fg, gap = rh, nrg, nfg, ngap
        out_high, out_low = nout_high, nout_low

    # 稳定期（enable=0）
    for _ in range(SETTLE_BEATS):
        step(0, 0)
    # 计数窗：试验台在第 c 拍收尾的时钟沿打清相，下一拍显示时计数已回零；
    # 模型在 b == c + 1 的这一拍打清相，记录沿后状态，逐拍与日志对齐。
    p_seq: list[int] = []
    rise_seq: list[int] = []
    for b in range(wlen):
        clear_pulse = 1 if (c is not None and b == c + 1) else 0
        step(clear_pulse, 1)
        p_seq.append(out_high)
        rise_seq.append(rise)
    return {"p": p_seq, "rise": rise_seq}


def raw_series(spec: dict[str, Any], wlen: int = WINDOW) -> list[int]:
    return simulate_case(spec, 0, wlen)["p"]


def edge_counts(spec: dict[str, Any], caliber: str, wlen: int = WINDOW) -> dict[str, Any]:
    """按口径给出某样本的升高 / 降低 / 戳记总数（来自同一逐拍模型）。"""
    mode = MODE_OF[caliber]
    sim = simulate_case(spec, mode, wlen)
    seq = sim["p"]
    rises = sum(1 for i in range(1, len(seq)) if seq[i] == 1 and seq[i - 1] == 0)
    falls = sum(1 for i in range(1, len(seq)) if seq[i] == 0 and seq[i - 1] == 1)
    total = sim["rise"][-1]
    return {
        "rises": rises,
        "falls": falls,
        "total": total,
        "glyph": "".join("H" if v else "L" for v in seq),
    }


def expected_counts(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {cal: edge_counts(spec, cal) for cal in CALIBERS}


# --------------------------------------------------------------------------- #
# 翻面契约
# --------------------------------------------------------------------------- #
def flip_ledger() -> dict[str, dict[str, int]]:
    """多翻转（short）与少翻转（long）两样本在各口径下的戳记总数。"""
    short = SCENARIO_BY_ID["short"]
    long = SCENARIO_BY_ID["long"]
    ledger: dict[str, dict[str, int]] = {}
    for cal in CALIBERS:
        ledger[cal] = {
            "short": edge_counts(short, cal)["total"],
            "long": edge_counts(long, cal)["total"],
        }
    return ledger


def pair_swap_view() -> dict[str, Any]:
    """翻面台账：把口径拨到另一侧时，每一份样本报出的戳记个数从旧口径值

    换成新口径值——多翻转（short）与少翻转（long）两份样本的个数按口径两列
    互换对应：旧口径列里的 (short, long) 在新口径列里各自换成另一口径的数，
    且绝不沿用旧数（无陈旧复用）。
    """
    led = flip_ledger()
    rise = led[CALIBER_RISE]
    both = led[CALIBER_BOTH]

    def pair(cal: str) -> dict[str, int]:
        return {"short": led[cal]["short"], "long": led[cal]["long"]}

    # 每份样本“互换对应”的两列值：旧口径 <- 新口径
    remap = []
    for sid, label in (("short", "短周期多次翻转"), ("long", "长周期少量翻转")):
        remap.append({
            "id": sid,
            "name": label,
            "rise_only": rise[sid],
            "both": both[sid],
            "swap_target": both[sid],
            "changed": rise[sid] != both[sid],
        })

    distinct = (
        rise["short"] != both["short"]
        and rise["long"] != both["long"]
    )
    # 互换对应成立：两份样本在另一口径下都换成了不同的数（不是沿用旧口径），
    # 且多翻转样本两口径都比少翻转样本多（排序不塌缩成同一个数）。
    swap_ok = (
        distinct
        and rise["short"] > rise["long"]
        and both["short"] > both["long"]
    )
    return {
        "ledger": {
            "rise_only": pair(CALIBER_RISE),
            "both": pair(CALIBER_BOTH),
        },
        "remap": remap,
        "distinct": distinct,
        "swap_on_flip": swap_ok,
        "rule": "拨到另一侧后，多翻转与少翻转两份样本的戳记个数从旧口径列换到新口径列，"
                "各自换成新口径的值、不沿用旧数。",
    }


# --------------------------------------------------------------------------- #
# 视图（占空对照 / 高低边沿 / 终局并读共用）
# --------------------------------------------------------------------------- #
def case_view(spec: dict[str, Any], caliber: str) -> dict[str, Any]:
    counts = edge_counts(spec, caliber)
    per_cal = expected_counts(spec)
    return {
        "id": spec["id"],
        "cid": spec["cid"],
        "name": spec["name"],
        "role": spec["role"],
        "c": spec["c"],
        "config": f"period={spec['period']} duty={spec['duty']} dead={spec['dead']}",
        "caliber": caliber,
        "caliber_label": CALIBER_LABELS[caliber],
        "rises": counts["rises"],
        "falls": counts["falls"],
        "total": counts["total"],
        "glyph": counts["glyph"],
        "counts_by_caliber": {
            cal: per_cal[cal]["total"] for cal in CALIBERS
        },
    }


def page_view(caliber: str | None = None) -> dict[str, Any]:
    source = "request"
    if caliber is None:
        caliber, source = get_caliber()
    cases = [case_view(s, caliber) for s in SCENARIOS]
    pair = pair_swap_view()
    flat_zero = all(
        edge_counts(SCENARIO_BY_ID["flat"], cal)["total"] == 0 for cal in CALIBERS
    )
    distinct = pair["distinct"]
    return {
        "title": "边沿口径台账",
        "caliber": caliber,
        "caliber_label": CALIBER_LABELS[caliber],
        "caliber_source": source,
        "options": caliber_options(),
        "cold_start_rule": "冷启动后仍紧贴同一套计数口径（读落盘选择）。",
        "scenarios": cases,
        "pair_swap": pair,
        "flat_zero": flat_zero,
        "ok": bool(distinct and flat_zero),
    }


def caliber_view() -> dict[str, Any]:
    caliber, source = get_caliber()
    pv = page_view(caliber)
    return {
        "title": "边沿口径拨杆",
        "caliber": caliber,
        "caliber_label": CALIBER_LABELS[caliber],
        "caliber_source": source,
        "options": caliber_options(),
        "cold_start_rule": pv["cold_start_rule"],
        "pair_swap": pv["pair_swap"],
        "ok": pv["ok"],
    }


# --------------------------------------------------------------------------- #
# 日志解析与逐拍对拍
# --------------------------------------------------------------------------- #
BEAT_RE = re.compile(
    r"EDGE_BEAT cid=(\d+) mode=(\d+) b=(\d+) cnt=(\d+) p=([01]) n=([01]) rise=(\d+) both=([01])"
)
SUM_RE = re.compile(
    r"EDGE_SUM cid=(\d+) mode=(\d+) rises=(\d+) falls=(\d+) total=(\d+)"
)
COLD_RE = re.compile(
    r"EDGE_COLD cid=(\d+) default=([01]) rises=(\d+) falls=(\d+) total=(\d+)"
)


def parse_edge_log(text: str) -> dict[str, Any]:
    beats: dict[tuple[int, int], list[dict[str, int]]] = {}
    sums: dict[tuple[int, int], dict[str, int]] = {}
    for line in text.splitlines():
        m = BEAT_RE.search(line)
        if m:
            cid, mode, b, cnt, p, n, rise, both = m.groups()
            beats.setdefault((int(cid), int(mode)), []).append(
                {"b": int(b), "cnt": int(cnt), "p": int(p), "n": int(n),
                 "rise": int(rise), "both": int(both)}
            )
            continue
        m = SUM_RE.search(line)
        if m:
            cid, mode, rises, falls, total = m.groups()
            sums[(int(cid), int(mode))] = {
                "rises": int(rises), "falls": int(falls), "total": int(total)
            }
    cold = None
    for line in text.splitlines():
        m = COLD_RE.search(line)
        if m:
            cid, default, rises, falls, total = m.groups()
            cold = {"cid": int(cid), "default": int(default), "rises": int(rises),
                    "falls": int(falls), "total": int(total)}
            break
    return {"beats": beats, "sums": sums, "cold": cold}


def check_log_contract(text: str) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    parsed = parse_edge_log(text)
    beats = parsed["beats"]
    sums = parsed["sums"]
    has_pass = "TB_PASS edge matrix" in text
    header = None
    for line in text.splitlines():
        if line.startswith("EDGE_HEADER "):
            header = line.strip()
            break
    want_caliber, want_source = get_caliber()
    header_has = header is not None
    header_ok = bool(
        header_has
        and f"caliber={want_caliber}" in header
        and f"default={MODE_OF[want_caliber]}" in header
    )

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("边沿矩阵试验台 TB_PASS", has_pass,
        "tb_pwm_edge.v 自检通过" if has_pass else "日志缺少 TB_PASS edge matrix")
    # 仿真读到的运行期口径必须与落盘选择一致：冷启动后仍紧贴同一套口径。
    add("仿真运行期口径与落盘一致", header_ok,
        (header or "日志缺少 EDGE_HEADER")
        + f"；落盘 {want_caliber}（来源 {want_source}）")
    # 冷启动现场：试验台不显式拨 mode，直接用头文件默认口径计戳。
    cold = parsed["cold"]
    if cold is None:
        add("冷启动现场按落盘口径计戳", False, "日志缺少 EDGE_COLD")
    else:
        want_total = (cold["rises"] if cold["default"] == 0
                      else cold["rises"] + cold["falls"])
        add("冷启动现场按落盘口径计戳",
            cold["default"] == MODE_OF[want_caliber] and cold["total"] == want_total,
            f"default={cold['default']} rises={cold['rises']} falls={cold['falls']} "
            f"total={cold['total']}；落盘 {want_caliber} 应计 {want_total}")

    expected_records = len(SCENARIOS) * len(CALIBERS) * WINDOW
    got_records = sum(len(v) for v in beats.values())
    add("逐拍记录完整（5 样本×2 口径×64 拍=640）", got_records == expected_records,
        f"实际解析到 {got_records} 条 EDGE_BEAT")

    for spec in SCENARIOS:
        exp = expected_counts(spec)
        for caliber in CALIBERS:
            mode = MODE_OF[caliber]
            tr = beats.get((spec["cid"], mode))
            srow = sums.get((spec["cid"], mode))
            tag = f"{spec['id']}/{caliber}"
            if not tr or len(tr) != WINDOW:
                add(f"日志轨迹存在 {tag}", False, f"记录数 {0 if tr is None else len(tr)}")
                continue
            # 汇总行必须与模型一致
            want = exp[caliber]
            sum_ok = bool(
                srow
                and srow["rises"] == want["rises"]
                and srow["falls"] == want["falls"]
                and srow["total"] == want["total"]
            )
            add(f"汇总行对拍 {tag}", sum_ok,
                f"日志 rises={srow['rises'] if srow else '-'} falls={srow['falls'] if srow else '-'} "
                f"total={srow['total'] if srow else '-'}；模型 "
                f"rises={want['rises']} falls={want['falls']} total={want['total']}")
            # 逐拍电平轨与模型一致
            model = raw_series(spec)
            log_raw = [x["p"] for x in tr]
            add(f"电平轨逐拍对拍 {tag}", log_raw == model,
                "RTL pwm_p 与相位模型 64 拍完全一致" if log_raw == model
                else f"不一致 log={''.join(map(str, log_raw))} model={''.join(map(str, model))}")
            # 末拍戳记总数严格贴口径
            final = tr[-1]["rise"]
            if caliber == CALIBER_RISE:
                ok_final = final == want["rises"]
                add(f"只计升高口径戳记==升高次数 {tag}", ok_final,
                    f"末拍 rise={final} 升高数={want['rises']}")
            else:
                ok_final = final == want["rises"] + want["falls"]
                add(f"升降都计口径戳记==升高+降低 {tag}", ok_final,
                    f"末拍 rise={final} 升高+降低={want['rises'] + want['falls']}")

    # 常低对照两口径皆零
    flat = SCENARIO_BY_ID["flat"]
    flat_ok = all(expected_counts(flat)[cal]["total"] == 0 for cal in CALIBERS)
    add("常低对照两口径戳记皆为零", flat_ok,
        f"rise_only={expected_counts(flat)[CALIBER_RISE]['total']} "
        f"both={expected_counts(flat)[CALIBER_BOTH]['total']}")

    return checks


def pure_contract_checks() -> list[dict[str, Any]]:
    pair = pair_swap_view()
    led = pair["ledger"]
    checks = [
        {"name": "同圈两口径戳记个数截然不同",
         "ok": pair["distinct"],
         "detail": f"rise_only={led['rise_only']} both={led['both']}"},
        {"name": "无翻转常低对照两口径皆零",
         "ok": all(expected_counts(SCENARIO_BY_ID["flat"])[c]["total"] == 0 for c in CALIBERS),
         "detail": "flat 样本 rise_only=0 both=0"},
        {"name": "四档样本齐全（短/长/死区/半残圈）",
         "ok": all(sid in SCENARIO_BY_ID for sid in ("short", "long", "dead", "half")),
         "detail": " + ".join(s["name"] for s in SCENARIOS[:4])},
        {"name": "四档样本口径原则全程统一（同口径下各自 total 唯一）",
         "ok": _uniform_rule(),
         "detail": "short/long/dead/half 在 rise_only 与 both 两口径下分别一致"},
    ]
    return checks


def _uniform_rule() -> bool:
    """同口径下，每档样本的 total 必须分别等于 rises 或 rises+falls（规则统一）。"""
    for cal in CALIBERS:
        for spec in SCENARIOS:
            c = edge_counts(spec, cal)
            if cal == CALIBER_RISE:
                if c["total"] != c["rises"]:
                    return False
            else:
                if c["total"] != c["rises"] + c["falls"]:
                    return False
    return True


def run_verify(log_path: Path | str | None = None, write: bool = True) -> dict[str, Any]:
    log_path = Path(log_path) if log_path else EDGE_LOG
    checks = pure_contract_checks()
    if log_path.exists():
        text = log_path.read_text(encoding="utf-8", errors="replace")
        checks.extend(check_log_contract(text))
    else:
        checks.append({"name": "边沿仿真日志存在", "ok": False, "detail": f"缺少 {log_path}"})
    passed = all(c["ok"] for c in checks)
    caliber, source = get_caliber()
    try:
        log_label = str(log_path.relative_to(ROOT))
    except ValueError:
        log_label = str(log_path)
    report = {
        "ok": passed,
        "caliber": caliber,
        "caliber_label": CALIBER_LABELS[caliber],
        "caliber_source": source,
        "log": log_label,
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "checks": checks,
    }
    if write:
        RUNS.mkdir(parents=True, exist_ok=True)
        VERIFY_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def consistency_check() -> dict[str, Any]:
    """占空对照 / 高低边沿 / 终局并读三处共用同一口径时的一致性结论。"""
    caliber, source = get_caliber()
    pv = page_view(caliber)
    verify = None
    if VERIFY_JSON.exists():
        try:
            verify = json.loads(VERIFY_JSON.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            verify = None
    clauses = [
        {"name": "三处页面读取同一持久化口径",
         "ok": pv["caliber"] == caliber,
         "detail": f"caliber={caliber} source={source}"},
        {"name": "同圈两口径戳记个数截然不同",
         "ok": pv["pair_swap"]["distinct"],
         "detail": json.dumps(pv["pair_swap"]["ledger"], ensure_ascii=False)},
        {"name": "常低对照两口径皆零",
         "ok": pv["flat_zero"],
         "detail": "flat 样本"},
        {"name": "边沿矩阵日志对拍全过",
         "ok": bool(verify and verify.get("ok")),
         "detail": VERIFY_JSON.name if verify else "尚未跑 run_edge.sh"},
        # 终局并读不得借用另一套计数规则：日志对拍结论也必须按当前这套口径复核。
        {"name": "边沿矩阵日志按当前口径复核",
         "ok": bool(verify and verify.get("caliber") == caliber),
         "detail": (f"日志口径={verify.get('caliber')} 当前口径={caliber}"
                    if verify else "尚未跑 run_edge.sh")},
    ]
    consistent = all(c["ok"] for c in clauses)
    return {"consistent": consistent, "caliber": caliber,
            "caliber_label": CALIBER_LABELS[caliber], "source": source, "clauses": clauses}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="边沿戳记口径契约核验")
    parser.add_argument("command", nargs="?", default="verify", choices=["verify", "gen-header"])
    parser.add_argument("--log", default=None, help="edge.log 路径")
    parser.add_argument("--no-write", action="store_true", help="不写 edge_verify.json")
    args = parser.parse_args(argv)
    if args.command == "gen-header":
        path = write_header()
        print(f"edge caliber header written: {path}")
        return 0
    report = run_verify(args.log, write=not args.no_write)
    print(f"边沿口径核验：{'PASS' if report['ok'] else 'FAIL'}"
          f"（当前口径 {report['caliber_label']}={report['caliber']}）")
    for chk in report["checks"]:
        print(f"  [{'PASS' if chk['ok'] else 'FAIL'}] {chk['name']} —— {chk['detail']}")
    if not report["ok"]:
        raise SystemExit(1)
    print("EDGE_CONTRACT_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
