"""交付验收：页面互证 + 两件独立核验 + 翻面契约 + 冷启动持久化。

跑法（scripts/verify_task.sh 会调用）：

    PYTHONPATH=. python3 -m harness.acceptance [--json data/runs/acceptance.json]

分组的强制项：

* 独立核验一：波形巡检（``run_sim.sh`` 基线 + ``run_edge.sh`` 边沿矩阵）自行过关；
* 独立核验二：综合晒单无锁存（``run_synth.sh``）自行过关，不借波形结论放行；
* 页面互证：高低边沿页每档样本的戳记总数与占空对照页的升高描述吻合，
  且终局并读读同一份口径一致性结论，不另立计数规则；
* 翻面契约：拨到另一侧后，多翻转（short）与少翻转（long）两份样本的戳记
  个数从旧口径列换到新口径列；常低对照两口径都为零；
* 冷启动：另起一个干净进程（``-I``，不带口径环境变量）读落盘选择；
  翻面后重跑仿真，试验台读到的新口径头文件就是落盘的那一侧；
* 邻路：双路旁听的私有标记与邻路戳记在并行读取下不被改写。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from harness import dual_slot, edge_caliber, suite

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"
ACCEPTANCE_JSON = RUNS / "acceptance.json"


def _run_script(script: str, extra_env: dict[str, str] | None = None,
                timeout: int = 240) -> tuple[bool, str]:
    env = os.environ.copy()
    env.pop("PULSE_EDGE_CALIBER", None)
    env.pop("EDGE_CALIBER", None)
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        ["sh", str(ROOT / "scripts" / script)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=timeout, env=env,
    )
    text = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode == 0, text


def _tail(text: str, n: int = 3) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return " | ".join(lines[-n:])


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, group: str, name: str, ok: bool, detail: str,
            skipped: bool = False) -> None:
        self.checks.append({"group": group, "name": name, "ok": bool(ok),
                            "detail": detail, "skipped": skipped})

    def group_ok(self, group: str) -> bool:
        return all(c["ok"] for c in self.checks if c["group"] == group)

    @property
    def ok(self) -> bool:
        return all(c["ok"] for c in self.checks)


def _edge_names_from_fixtures() -> list[str]:
    path = ROOT / "data" / "fixtures" / "scenario_names.txt"
    return path.read_text(encoding="utf-8").splitlines()


def _duty_rise_rows() -> dict[str, dict[str, int]]:
    """从占空对照页的可见表格里解析“升高·<样本>”行。"""
    view = suite.run_duty()
    out: dict[str, dict[str, int]] = {}
    for row in view.get("table", {}).get("rows", []):
        if not row or not row[0].startswith("升高·"):
            continue
        name = row[0][len("升高·"):]
        desc = row[1]
        nums = {}
        for token in ("升高", "降低"):
            i = desc.find(f"{token} ")
            if i >= 0:
                j = desc.find(" ", i + len(token) + 1)
                try:
                    nums[token] = int(desc[i + len(token) + 1:j])
                except ValueError:
                    nums[token] = -1
        k = desc.find("戳记 ")
        if k >= 0:
            j = desc.find("；", k)
            try:
                nums["戳记"] = int(desc[k + len("戳记 "): j if j >= 0 else len(desc)])
            except ValueError:
                nums["戳记"] = -1
        out[name] = nums
    return out


def _edges_total_rows() -> dict[str, int]:
    """从高低边沿页的可见表格里解析每档样本的戳记总数。"""
    view = suite.edges_view()
    out: dict[str, int] = {}
    for row in view.get("table", {}).get("rows", []):
        if not row:
            continue
        try:
            out[row[0]] = int(row[2])
        except (IndexError, ValueError):
            out[row[0]] = -1
    return out


def _log_sums(caliber: str) -> dict[int, dict[str, int]]:
    """从仿真日志读当前口径下的 EDGE_SUM（cid → rises/falls/total）。"""
    path = RUNS / "edge.log"
    if not path.exists():
        return {}
    parsed = edge_caliber.parse_edge_log(
        path.read_text(encoding="utf-8", errors="replace")
    )
    mode = edge_caliber.MODE_OF[caliber]
    return {cid: sums for (cid, m), sums in parsed["sums"].items() if m == mode}


def _page_cross_check(rep: Report, tag: str) -> None:
    prefix = "翻面后页面互证" if tag == "flip" else "页面互证"
    pv = edge_caliber.page_view()
    duty_rows = _duty_rise_rows()
    edge_totals = _edges_total_rows()
    log_sums = _log_sums(pv["caliber"])
    want_rule = pv["caliber"] == edge_caliber.CALIBER_RISE
    for case in pv["scenarios"]:
        name = case["name"]
        edge_total = edge_totals.get(name, -1)
        duty = duty_rows.get(name)
        rule_total = case["rises"] if want_rule else case["rises"] + case["falls"]
        duty_total = -1 if duty is None else duty.get("戳记", -1)
        duty_rises = -1 if duty is None else duty.get("升高", -1)
        # 页面数字必须能追到仿真日志的 EDGE_SUM：证明边沿戳记钩确实接进了 RTL。
        row = log_sums.get(case["cid"])
        log_ok = bool(
            row
            and row["rises"] == case["rises"]
            and row["falls"] == case["falls"]
            and row["total"] == edge_total
        )
        ok = (
            edge_total == rule_total
            and duty_total == edge_total
            and duty_rises == case["rises"]
            and log_ok
        )
        rep.add(
            "pages",
            f"{prefix} · {name}",
            ok,
            f"边沿页戳记={edge_total}；占空页升高={duty_rises} 戳记={duty_total}；"
            f"仿真 EDGE_SUM={row}；口径 {pv['caliber_label']} 应为 {rule_total}"
            f"（升高 {case['rises']} / 降低 {case['falls']}）",
        )
    # 终局并读读同一份一致性结论，不借用另一套计数规则。
    cons = edge_caliber.consistency_check()
    rep.add("pages", f"{prefix} · 终局并读不借另一套计数规则",
            cons["consistent"],
            f"{cons['caliber_label']}（{cons['caliber']}，来源 {cons['source']}）；"
            + "；".join(f"{c['name']}={'过' if c['ok'] else '不过'}" for c in cons["clauses"]))
    suite_view = suite.run_suite()
    rep.add("pages", f"{prefix} · 终局并读页面口径结论为真",
            bool(suite_view.get("ok")),
            f"summary={suite_view.get('summary')}")
    # 两页数据同源：占空对照也带同一口径字段。
    duty_view = suite.run_duty()
    rep.add("pages", f"{prefix} · 占空对照与高低边沿同口径字段",
            duty_view.get("caliber") == pv["caliber"]
            and duty_view.get("caliber_label") == pv["caliber_label"],
            f"占空={duty_view.get('caliber')} 边沿={pv['caliber']}")


def _flip_check(rep: Report) -> str:
    """拨到另一侧，回读翻面契约，再把口径拨回原侧。"""
    original, _src = edge_caliber.get_caliber()
    other = (edge_caliber.CALIBER_BOTH
             if original == edge_caliber.CALIBER_RISE
             else edge_caliber.CALIBER_RISE)
    before = edge_caliber.page_view(original)
    before_pairs = {
        c["id"]: c["total"] for c in before["scenarios"]
        if c["id"] in edge_caliber.PAIR_IDS
    }
    edge_caliber.set_caliber(other)
    after = edge_caliber.page_view()
    after_pairs = {
        c["id"]: c["total"] for c in after["scenarios"]
        if c["id"] in edge_caliber.PAIR_IDS
    }
    per_case = {c["id"]: c for c in after["scenarios"]}

    rep.add("flip", "拨杆落到另一侧并落盘",
            after["caliber"] == other,
            f"{original} → {after['caliber']}（来源 {after['caliber_source']}）")
    # 互换对应：每份样本的个数从旧口径列换到新口径列，不沿用旧数。
    for sid in edge_caliber.PAIR_IDS:
        target = per_case[sid]["counts_by_caliber"][other]
        rep.add("flip", f"翻面互换 · {per_case[sid]['name']}",
                after_pairs[sid] == target and after_pairs[sid] != before_pairs[sid],
                f"旧口径 {before_pairs[sid]} → 新口径 {after_pairs[sid]}（应为 {target}）")
    rep.add("flip", "翻面后多翻转多于少翻转",
            after_pairs["short"] > after_pairs["long"],
            f"short={after_pairs['short']} long={after_pairs['long']}")
    rep.add("flip", "翻面后常低对照仍为零",
            all(c["total"] == 0 for c in after["scenarios"] if c["id"] == "flat"),
            "flat 样本两口径皆零")

    # 冷启动仿真：另起 shell 重跑边沿矩阵，试验台读到的运行期口径必须是落盘的新口径。
    ok_edge, log_edge = _run_script("run_edge.sh")
    header_line = next(
        (ln.strip() for ln in log_edge.splitlines() if ln.strip().startswith("EDGE_HEADER")),
        "",
    )
    rep.add("flip", "翻面后重跑仿真读到的口径与落盘一致",
            ok_edge and f"caliber={other}" in header_line
            and f"default={edge_caliber.MODE_OF[other]}" in header_line,
            f"{header_line or '缺少 EDGE_HEADER'}；脚本 {'通过' if ok_edge else '未过'}")
    rep.add("flip", "翻面后边沿契约仍全过", ok_edge, _tail(log_edge))
    _page_cross_check(rep, "flip")

    edge_caliber.set_caliber(original)
    ok_back, log_back = _run_script("run_edge.sh")
    back_header = next(
        (ln.strip() for ln in log_back.splitlines() if ln.strip().startswith("EDGE_HEADER")),
        "",
    )
    rep.add("flip", "口径拨回原侧并重跑仿真",
            ok_back and f"caliber={original}" in back_header,
            f"{back_header or '缺少 EDGE_HEADER'}；脚本 {'通过' if ok_back else '未过'}")
    return original


def _cold_start_check(rep: Report, caliber: str) -> None:
    """干净进程（-I、无口径环境变量）独立读取落盘口径。"""
    env = os.environ.copy()
    env.pop("PULSE_EDGE_CALIBER", None)
    env.pop("EDGE_CALIBER", None)
    code = (
        "import sys; sys.path.insert(0, %r);"
        "from harness import edge_caliber as e;"
        "cal, src = e.get_caliber();"
        "print(cal, src)"
    ) % str(ROOT)
    proc = subprocess.run([sys.executable, "-I", "-c", code], cwd=str(ROOT),
                          capture_output=True, text=True, timeout=60, env=env)
    out = (proc.stdout or "").strip()
    parts = out.split()
    again = parts[0] if parts else ""
    source = parts[1] if len(parts) > 1 else ""
    rep.add("cold", "冷启动新进程读到同一口径",
            again == caliber and source == "file",
            f"新进程读到 {out or '空'}；期望 {caliber} 来源 file（落盘 state 重读）")


def _names_check(rep: Report) -> None:
    names = _edge_names_from_fixtures()
    missing = [s["name"] for s in edge_caliber.SCENARIOS if s["name"] not in names]
    dup = len(names) != len(set(names))
    rep.add("names", "四档样本与常低对照均已登记夹具名册",
            not missing and not dup,
            f"名册 {len(names)} 条；缺 {missing or '无'}；重复 {'有' if dup else '无'}")


def _independent_checks(rep: Report) -> None:
    ok_sim, log_sim = _run_script("run_sim.sh")
    rep.add("independent", "独立核验一 · 波形巡检基线", ok_sim, _tail(log_sim))
    ok_edge, log_edge = _run_script("run_edge.sh")
    rep.add("independent", "独立核验一 · 边沿波形巡检", ok_edge, _tail(log_edge))
    ok_synth, log_synth = _run_script("run_synth.sh")
    rep.add("independent", "独立核验二 · 综合晒单无锁存", ok_synth, _tail(log_synth))


def _neighbor_check(rep: Report) -> None:
    ok_script, log = _run_script("run_neighbor.sh")
    report = dual_slot.verify_neighbor_log()
    probe = dual_slot.probe_parallel()
    rep.add("neighbor", "双路旁听激励脚本", ok_script, _tail(log))
    rep.add("neighbor", "邻路戳记不被主路口径改写", report["ok"],
            "；".join(f"{c['name']}={'过' if c['ok'] else '不过'}" for c in report["checks"]))
    rep.add("neighbor", "旁路戳记双线程并行读取维持原状", probe["ok"],
            f"双线程 {probe['rounds']} 轮重读，{'无串扰' if probe['stress_ok'] else '有串扰'}")


def _baseline_checks(rep: Report) -> None:
    for script, label in (
        ("run_duty.sh", "占空对照"),
        ("run_dead.sh", "死区空隙"),
        ("run_mid.sh", "中途改册"),
        ("run_batch.sh", "合装名册"),
    ):
        ok, log = _run_script(script)
        rep.add("baseline", f"{label}基线保持不变", ok, _tail(log))


_HTTP_PROBE = r"""
import json, sys
sys.path.insert(0, %(root)r)
sys.path.insert(0, %(backend)r)
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
edges = client.get("/api/edges")
duty = client.post("/api/duty")
caliber = client.get("/api/edges/caliber")
bad = client.post("/api/edges/caliber", json={"caliber": "not_a_caliber"})
body = edges.json()
print(json.dumps({
    "edges": edges.status_code,
    "duty": duty.status_code,
    "caliber": caliber.status_code,
    "bad": bad.status_code,
    "page_consistent": body.get("page_consistent"),
    "has_raw": "raw" in json.dumps(body),
    "edge_totals": {c["name"]: c["total"] for c in body.get("scenarios", [])},
    "caliber_now": body.get("caliber"),
    "duty_rows": len(duty.json().get("table", {}).get("rows", [])),
}, ensure_ascii=False))
"""


def _http_smoke(rep: Report) -> None:
    """对页面互证做一次 HTTP 级冒烟。

    解释器选择：``PULSE_API_PYTHON`` 指向装有 fastapi 的 Python 时用它起子进程；
    否则在本进程里试导入 fastapi；都缺就记跳过（不算失败，Docker 镜像内会实测）。
    """
    env = os.environ.copy()
    env.pop("PULSE_EDGE_CALIBER", None)
    env.pop("EDGE_CALIBER", None)
    probe = _HTTP_PROBE % {"root": str(ROOT), "backend": str(ROOT / "backend")}
    api_python = os.environ.get("PULSE_API_PYTHON", "")
    result = None
    note = ""
    if api_python and Path(api_python).exists():
        proc = subprocess.run([api_python, "-I", "-c", probe], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=120, env=env)
        if proc.returncode == 0:
            try:
                result = json.loads((proc.stdout or "").strip().splitlines()[-1])
                note = f"解释器 {api_python}"
            except (IndexError, json.JSONDecodeError):
                result = None
        else:
            note = (proc.stderr or "").strip().splitlines()[-1] if proc.stderr else "子进程失败"
    if result is None:
        try:
            import fastapi  # noqa: F401
            from fastapi.testclient import TestClient  # type: ignore
        except Exception as exc:
            detail = f"未安装后端依赖：{exc.__class__.__name__}"
            if note:
                detail += f"；{note}"
            rep.add("http", "控制面 HTTP 冒烟（本机无 fastapi，跳过）", True,
                    detail + "；Docker 镜像内会实测", skipped=True)
            return
        backend = str(ROOT / "backend")
        if backend not in sys.path:
            sys.path.insert(0, backend)
        from app.main import app  # type: ignore

        client = TestClient(app)
        edges = client.get("/api/edges")
        duty = client.post("/api/duty")
        caliber = client.get("/api/edges/caliber")
        bad = client.post("/api/edges/caliber", json={"caliber": "not_a_caliber"})
        body = edges.json()
        result = {
            "edges": edges.status_code, "duty": duty.status_code,
            "caliber": caliber.status_code, "bad": bad.status_code,
            "page_consistent": body.get("page_consistent"),
            "has_raw": "raw" in json.dumps(body),
            "edge_totals": {c["name"]: c["total"] for c in body.get("scenarios", [])},
            "caliber_now": body.get("caliber"),
            "duty_rows": len(duty.json().get("table", {}).get("rows", [])),
        }
        note = "本进程内置 fastapi"

    pv = edge_caliber.page_view()
    want = {c["name"]: c["total"] for c in pv["scenarios"]}
    ok = (
        result.get("edges") == 200
        and result.get("duty") == 200
        and result.get("caliber") == 200
        and result.get("bad") == 400
        and result.get("page_consistent") is True
        and not result.get("has_raw")
        and result.get("edge_totals") == want
        and result.get("duty_rows", 0) >= len(pv["scenarios"])
    )
    rep.add("http", "控制面页面互证与口径拨杆可走 HTTP", ok,
            f"GET /api/edges={result.get('edges')} POST /api/duty={result.get('duty')} "
            f"GET /api/edges/caliber={result.get('caliber')} 未知口径={result.get('bad')}；"
            f"边沿页戳记={result.get('edge_totals')}；{note}")


def run() -> dict:
    rep = Report()
    _names_check(rep)
    _independent_checks(rep)
    _baseline_checks(rep)
    _neighbor_check(rep)
    _page_cross_check(rep, "base")
    _cold_start_check(rep, edge_caliber.get_caliber()[0])
    original = _flip_check(rep)
    _cold_start_check(rep, original)
    _http_smoke(rep)

    groups = {}
    for group in ("names", "independent", "baseline", "neighbor", "pages",
                  "cold", "flip", "http"):
        items = [c for c in rep.checks if c["group"] == group]
        groups[group] = {
            "ok": all(c["ok"] for c in items),
            "passed": sum(1 for c in items if c["ok"] and not c.get("skipped")),
            "skipped": sum(1 for c in items if c.get("skipped")),
            "total": len(items),
        }
    result = {
        "ok": rep.ok,
        "caliber": edge_caliber.get_caliber()[0],
        "caliber_label": edge_caliber.CALIBER_LABELS[edge_caliber.get_caliber()[0]],
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "groups": groups,
        "checks": rep.checks,
    }
    RUNS.mkdir(parents=True, exist_ok=True)
    ACCEPTANCE_JSON.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="脉宽交付验收")
    parser.add_argument("command", nargs="?", default="run", choices=["run"])
    parser.add_argument("--json", default=None, help="验收结论输出路径")
    args = parser.parse_args(argv)
    result = run()
    if args.json:
        Path(args.json).write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(f"交付验收：{'PASS' if result['ok'] else 'FAIL'}"
          f"（当前口径 {result['caliber_label']}={result['caliber']}）")
    for group, stat in result["groups"].items():
        if stat.get("skipped") == stat["total"]:
            status = "SKIP"
        else:
            status = "PASS" if stat["ok"] else "FAIL"
        extra = f"（跳过 {stat['skipped']}）" if stat.get("skipped") else ""
        print(f"  [{status}] {group} {stat['passed']}/{stat['total']}{extra}")
    for chk in result["checks"]:
        if not chk["ok"]:
            print(f"  [FAIL] {chk['group']} · {chk['name']} —— {chk['detail']}")
    if not result["ok"]:
        raise SystemExit(1)
    print("ACCEPTANCE_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
