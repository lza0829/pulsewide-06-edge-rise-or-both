from __future__ import annotations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"


def sim_banner() -> str:
    p = RUNS / "sim.log"
    if not p.exists():
        return "尚未跑波形巡检"
    text = p.read_text(encoding="utf-8", errors="replace")
    if "TB_PASS" in text:
        return "波形巡检已绿"
    return "波形巡检未过"


def edge_banner() -> str:
    p = RUNS / "edge.log"
    if not p.exists():
        return "尚未跑边沿巡检"
    text = p.read_text(encoding="utf-8", errors="replace")
    return "边沿巡检已绿" if "TB_PASS edge matrix" in text else "边沿巡检未过"


def _edge_names() -> set[str]:
    try:
        from harness import edge_caliber
    except Exception:  # 缺依赖时退回空集，不影响既有基线
        return set()
    return {spec["name"] for spec in edge_caliber.SCENARIOS}


def scenario_rows() -> list[list[str]]:
    names = (ROOT / "data" / "fixtures" / "scenario_names.txt").read_text(
        encoding="utf-8"
    ).splitlines()
    base_ok = "已绿" in sim_banner()
    edge_ok = "已绿" in edge_banner()
    edge_names = _edge_names()
    rows: list[list[str]] = []
    for i, n in enumerate(names, 1):
        # 边沿四档 + 常低对照的核验状态取自独立边沿巡检，不与基线波形混用。
        ok = edge_ok if n in edge_names else base_ok
        rows.append([str(i), n, "可核" if ok else "待跑"])
    return rows
