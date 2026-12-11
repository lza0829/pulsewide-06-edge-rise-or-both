from __future__ import annotations

import subprocess
from pathlib import Path

from harness import duty_table, dual_slot, edge_caliber, synth_parse, wave_parse

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"

_NOISE = (
    "TB_PASS",
    "TB_FAIL",
    "SIM_PASS",
    "SIM_FAIL",
    "SYNTH_PASS",
    "CONJ_PASS",
    "HOOKS_PASS",
    "EDGE_SCRIPT_PASS",
    "NEIGHBOR_SCRIPT_PASS",
    "EDGE_CONTRACT_PASS",
    "NEIGHBOR_CONTRACT_PASS",
    "Yosys",
    "End of script",
    "Time spent",
    "Logfile hash",
    "CPU:",
    "MEM:",
    "$ne",
    "$not",
    "$reduce",
    "$sub",
    "opt_merge",
    "opt_expr",
    "Number of ",
    "Executing ",
    "Printing ",
    "Removed ",
    "Wire ",
    "Module ",
    "Dumping ",
    "Generating ",
)


def _run(script: str) -> tuple[bool, str]:
    path = ROOT / "scripts" / script
    RUNS.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["sh", str(path)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=240,
    )
    text = ((proc.stdout or "") + chr(10) + (proc.stderr or "")).strip()
    return proc.returncode == 0, text


def _clean_lines(log: str, fallback: list[str]) -> list[str]:
    """只留可读短句；丢掉仿真/综合工具原文与结构包痕迹。"""
    out: list[str] = []
    for ln in (log or "").splitlines():
        s = ln.strip()
        if not s:
            continue
        if s[0] in "{[":
            continue
        if s.startswith(("EDGE_", "NEIGH_", "VCD", "$dump", "```")):
            continue
        if s.startswith("     $") or s.startswith("$"):
            continue
        if any(tok in s for tok in _NOISE):
            continue
        if "=" in s and any(k in s for k in ("period", "duty", "expect_")):
            # 设定行留给表格，不进正文行
            continue
        out.append(s)
    return out[-6:] if out else list(fallback)


def catalog_view() -> dict:
    names = (ROOT / "data" / "fixtures" / "scenario_names.txt").read_text(
        encoding="utf-8"
    ).splitlines()
    return {
        "title": "脉册开场",
        "summary": f"已装夹具 {len(names)} 套，覆盖占空、死区、中途改册、边沿口径、双路与合装",
        "lines": [
            "本册主骨是周期占空与死区，不是片选移位，也不是起止位成帧。",
            "夹具只作现象样本；通关要仿真、综合晒单与页面对拍同时站住。",
            "边沿戳记按同一口径统一出账：只计升高，或升降都计；四档样本与常低对照逐一对拍。",
        ],
        "table": {
            "headers": ["序号", "夹具"],
            "rows": [[str(i), n] for i, n in enumerate(names, 1)],
        },
        "ok": True,
    }


def period_view() -> dict:
    return {
        "title": "周期刻度",
        "summary": "一圈从零数到期末再回绕",
        "lines": [
            "周期长度决定高低轮换的一圈有多长。",
            "改周期听边由策略空桩决定，题面不点名路径。",
        ],
        "table": {
            "headers": ["刻度", "对外观感"],
            "rows": [["回绕", "期末回到起点"], ["使能", "关掉则停在原地"],
                     ["清相", "中途清相拨回零相再跑完半残圈"]],
        },
        "ok": True,
    }


def run_duty() -> dict:
    ok, log = _run("run_duty.sh")
    pv = edge_caliber.page_view()
    lines = [
        *_caliber_lines(pv),
        *_clean_lines(log, ["高电平拍数已与设定对上"] if ok else ["占空高拍数未对上设定"]),
    ]
    rows = duty_table.duty_rows()
    # 占空对照额外给出各档样本的升高描述，供高低边沿页戳记个数对拍。
    for case in pv["scenarios"]:
        rows.append([
            f"升高·{case['name']}",
            f"升高 {case['rises']} 次 / 降低 {case['falls']} 次；"
            f"{case['caliber_label']}戳记 {case['total']}",
        ])
    return {
        "title": "占空对照",
        "summary": "占空夹具已跑通，升高描述与边沿戳记同源" if ok else "占空对照未过",
        "lines": lines,
        "table": {"headers": ["设定", "说明"], "rows": rows},
        "caliber": pv["caliber"],
        "caliber_label": pv["caliber_label"],
        "caliber_source": pv["caliber_source"],
        "options": pv["options"],
        "cold_start_rule": pv["cold_start_rule"],
        "pair_swap": pv["pair_swap"],
        "scenarios": pv["scenarios"],
        "edge": pv,
        "ok": ok and pv["ok"],
    }


def _caliber_lines(pv: dict) -> list[str]:
    pair = pv["pair_swap"]
    led = pair["ledger"]
    return [
        f"当前边沿口径：{pv['caliber_label']}（{pv['caliber']}，来源 {pv['caliber_source']}）；"
        f"{pv['cold_start_rule']}",
        f"同圈两口径截然不同：只计升高 {led['rise_only']} / 升降都计 {led['both']}。",
        "常低对照两口径皆为零：" + ("是" if pv["flat_zero"] else "否") + "。",
    ]


def edges_view() -> dict:
    pv = edge_caliber.page_view()
    lines: list[str] = [
        "升高沿会记戳；降低沿是否记戳由当前口径决定。",
        "死区空隙里高低可以同时安静。",
        *_caliber_lines(pv),
    ]
    rows: list[list[str]] = []
    for case in pv["scenarios"]:
        rows.append([
            case["name"],
            f"升高 {case['rises']} / 降低 {case['falls']}",
            str(case["total"]),
            case["caliber_label"],
        ])
    # 页面互证：戳记个数必须与占空对照的升高描述吻合。
    consistent = all(
        case["total"] == (
            case["rises"] if pv["caliber"] == edge_caliber.CALIBER_RISE
            else case["rises"] + case["falls"]
        )
        for case in pv["scenarios"]
    )
    return {
        "title": "高低边沿",
        "summary": (
            f"高脚与低脚对外可核，死区时可同低；戳记按「{pv['caliber_label']}」统一出账"
            if pv["ok"] and consistent else "高低边沿口径未对齐"
        ),
        "lines": lines,
        "table": {
            "headers": ["场景", "升高/降低", "戳记总数", "口径"],
            "rows": rows,
        },
        "caliber": pv["caliber"],
        "caliber_label": pv["caliber_label"],
        "caliber_source": pv["caliber_source"],
        "options": pv["options"],
        "cold_start_rule": pv["cold_start_rule"],
        "pair_swap": pv["pair_swap"],
        "scenarios": pv["scenarios"],
        "flat_zero": pv["flat_zero"],
        "page_consistent": consistent,
        "edge": pv,
        "ok": bool(pv["ok"] and consistent),
    }


def run_dead() -> dict:
    ok, log = _run("run_dead.sh")
    return {
        "title": "死区空隙",
        "summary": "死区夹具已跑通" if ok else "死区空隙未过",
        "lines": _clean_lines(
            log,
            ["高低同低的空隙拍数已核"] if ok else ["死区空隙拍数未核过"],
        ),
        "table": {"headers": ["设定", "说明"], "rows": duty_table.dead_rows()},
        "ok": ok,
    }


def run_mid() -> dict:
    ok, log = _run("run_mid.sh")
    return {
        "title": "中途改册",
        "summary": "中途改册激励已跑通" if ok else "中途改册未过",
        "lines": _clean_lines(
            log,
            ["中途改动已按激励走完一圈"] if ok else ["中途改册激励未过"],
        ),
        "ok": ok,
    }


def neighbor_view() -> dict:
    ok_n, log = _run("run_neighbor.sh")
    probe = dual_slot.probe_parallel()
    log_check = dual_slot.verify_neighbor_log()
    ok = ok_n and probe["ok"] and log_check["ok"]
    key = [
        c for c in log_check["checks"]
        if c["name"].startswith("甲路升高戳记")
        or c["name"].startswith("乙路升高戳记")
        or c["name"].startswith("邻路戳记")
        or c["name"].startswith("主路戳记")
    ]
    return {
        "title": "双路旁听",
        "summary": ("甲乙两路私有标记与邻路戳记分开核对、无串改" if ok
                    else "双路旁听未过：旁路戳记可能被改写或双线程读串了"),
        "lines": [
            f"甲路私有读：{' '.join(probe['a'])}",
            f"乙路私有读：{' '.join(probe['b'])}",
            f"双线程并行重读 {probe['rounds']} 轮："
            f"{'序列各自独立无串扰' if probe['stress_ok'] else '发生串扰'}",
            *[f"{'通过' if c['ok'] else '未过'}：{c['name']}（{c['detail']}）" for c in key],
            *_clean_lines(log, ["双路激励已分开核对"] if ok_n else ["双路激励未过"]),
        ],
        "table": {
            "headers": ["项", "结果"],
            "rows": [
                ["激励脚本", "通过" if ok_n else "失败"],
                ["私有标记并行读", "分开" if probe["ok"] else "串了"],
                ["甲路升高戳记不串改", "通过" if all(c["ok"] for c in log_check["checks"] if c["name"].startswith("甲路升高")) and any(c["name"].startswith("甲路升高") for c in log_check["checks"]) else "失败"],
                ["乙路升高戳记不串改", "通过" if all(c["ok"] for c in log_check["checks"] if c["name"].startswith("乙路升高")) and any(c["name"].startswith("乙路升高") for c in log_check["checks"]) else "失败"],
                ["旁路戳记不受主路口径改写", "通过" if any(c["ok"] and c["name"].startswith("邻路戳记不受") for c in log_check["checks"]) else "失败"],
                ["主路戳记随口径改变", "通过" if any(c["ok"] and c["name"].startswith("主路戳记确实") for c in log_check["checks"]) else "失败"],
            ],
        },
        "ok": ok,
    }


def batch_view() -> dict:
    ok, log = _run("run_batch.sh")
    return {
        "title": "合装名册",
        "summary": "合装基线已跑" if ok else "合装名册未过",
        "lines": _clean_lines(
            log,
            ["合装名册基线已齐"] if ok else ["合装名册基线未过"],
        ),
        "ok": ok,
    }


def wave_view() -> dict:
    ok_sim, log = _run("run_sim.sh")
    # 边沿波形巡检是独立于综合晒单的另一项核验
    ok_edge, edge_log = _run("run_edge.sh")
    verify = edge_caliber.run_verify()
    lines = _clean_lines(
        log, ["基线高低轮换已能对上夹具"] if ok_sim else ["基线波形巡检未过"],
    )
    lines.append(
        f"边沿口径矩阵：{'全部可核' if ok_edge and verify['ok'] else '存在未过项'}；"
        f"契约 {sum(1 for c in verify['checks'] if c['ok'])}/{len(verify['checks'])} 项通过。"
    )
    return {
        "title": "波形巡检",
        "summary": ("基线波形与边沿四档样本均已绿"
                    if ok_sim and ok_edge and verify["ok"] else "波形巡检未过"),
        "lines": lines,
        "table": {
            "headers": ["序号", "夹具", "状态"],
            "rows": wave_parse.scenario_rows(),
        },
        "ok": ok_sim and ok_edge and verify["ok"],
    }


def run_synth() -> dict:
    ok, log = _run("run_synth.sh")
    st = synth_parse.synth_status()
    clean = ok and not st["latch_hit"]
    return {
        "title": "综合晒单",
        "summary": "综合无锁存痕迹" if clean else "综合晒单未过或仍见锁存痕迹",
        "lines": st["lines"]
        or _clean_lines(
            log,
            ["综合晒单已干净"] if clean else ["综合晒单仍见异常"],
        ),
        "ok": clean,
    }


def run_suite() -> dict:
    ok_c, _log_c = _run("run_conj.sh")
    ok_h, _log_h = _run("run_hooks.sh")
    # 终局并读不得借用另一套计数规则放行：读同一份边沿口径一致性结论
    cons = edge_caliber.consistency_check()
    ok = ok_c and ok_h and cons["consistent"]
    return {
        "title": "终局并读",
        "summary": ("仿真与综合合取已过，钩子激励已核，边沿口径三页一致"
                    if ok else "终局并读未齐或边沿口径借用另一套规则"),
        "lines": [
            "波形与综合合取已齐" if ok_c else "波形与综合合取未齐",
            "中途与旁路钩子已核" if ok_h else "中途与旁路钩子未核",
            f"终局边沿口径：{cons['caliber_label']}（{cons['caliber']}，来源 {cons['source']}）",
            *[f"{'过' if c['ok'] else '不过'}：{c['name']}（{c['detail']}）" for c in cons["clauses"]],
            wave_parse.sim_banner(),
        ],
        "table": {
            "headers": ["项", "结果"],
            "rows": [
                ["波形与综合合取", "通过" if ok_c else "失败"],
                ["中途与旁路钩子", "通过" if ok_h else "失败"],
                ["边沿口径三页一致", "通过" if cons["consistent"] else "失败"],
                ["波形条幅", wave_parse.sim_banner()],
            ],
        },
        "caliber": cons["caliber"],
        "caliber_label": cons["caliber_label"],
        "caliber_source": cons["source"],
        "consistency": cons,
        "ok": ok,
    }


def edge_caliber_view() -> dict:
    return edge_caliber.caliber_view()


def set_edge_caliber(body: dict) -> dict:
    caliber = (body or {}).get("caliber", "")
    edge_caliber.set_caliber(caliber)  # 未知口径抛 ValueError，交后端转 400
    pv = edge_caliber.page_view(caliber)
    return {
        "title": "边沿口径拨杆",
        "summary": f"已拨到「{pv['caliber_label']}」，落盘并即时生效",
        "lines": [
            f"当前边沿口径：{pv['caliber_label']}（{pv['caliber']}）",
            *_caliber_lines(pv),
        ],
        "caliber": pv["caliber"],
        "caliber_label": pv["caliber_label"],
        "caliber_source": pv["caliber_source"],
        "options": pv["options"],
        "cold_start_rule": pv["cold_start_rule"],
        "pair_swap": pv["pair_swap"],
        "scenarios": pv["scenarios"],
        "edge": pv,
        "ok": pv["ok"],
    }


def guide_view() -> dict:
    return {
        "title": "入门导读",
        "summary": "先看脉册夹具，再跑波形与综合，最后看终局并读",
        "lines": [
            "本观测面只给可读摘要和表格，不展示原始结构包。",
            "主骨是脉宽发生：周期、占空、死区；不要做成片选移位或起止位成帧。",
            "题面只写现象与合取终点，不点名空桩目录。",
        ],
        "ok": True,
    }
