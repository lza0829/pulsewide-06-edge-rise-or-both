"""双路旁听核验。

- ``probe_parallel``：甲/乙两份私有标记文件在双线程并行读取下各自读完整份
  序列，多轮重读无串扰，两路序列非空且互不相同（旁路标记维持原状）。
- ``verify_neighbor_log``：解析 tb_neighbor_dual.v 产出的 NEIGH_BEAT 逐拍记录，
  核对甲路私有指示 a_seen 只跟随 pwm_p（允许一拍寄存器延迟）、乙路 b_seen 只
  跟随 pwm_n，且两路升高戳记 a_rise / b_rise 分别只数本路抬升——邻路通道的
  戳记个数不得被边沿口径改写。
"""

from __future__ import annotations

import argparse
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "data" / "fixtures"
RUNS = ROOT / "data" / "runs"
NEIGHBOR_LOG = RUNS / "neighbor.log"

BEAT_RE = re.compile(
    r"NEIGH_BEAT mode=(\d+) b=(\d+) cnt=(\d+) p=([01]) n=([01]) a=([01]) b=([01]) "
    r"rise=(\d+) arise=(\d+) brise=(\d+)"
)
MODE_SUM_RE = re.compile(r"NEIGH_MODE_SUM mode=(\d+) arise=(\d+) brise=(\d+)")


def _read_marks(name: str) -> list[str]:
    p = FIX / name / "marks.txt"
    return [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _read_marks_strict(name: str, expected: list[str]) -> list[str]:
    seq = _read_marks(name)
    if seq != expected:
        raise AssertionError(f"{name} 私有序列在并发读取中被破坏: {seq!r} != {expected!r}")
    return seq


def probe_parallel(rounds: int = 8) -> dict:
    """双线程并发读取左右两侧私有标记，并多轮重读施压。

    保留原有 ``a`` / ``b`` / ``note`` 字段，另给出 ``rounds`` / ``stress_ok``。
    """
    canonical_a = _read_marks("slot_a_line")
    canonical_b = _read_marks("slot_b_line")
    errors: list[str] = []

    def round_trip(_round: int) -> tuple[list[str], list[str]]:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(_read_marks_strict, "slot_a_line", canonical_a)
            fb = pool.submit(_read_marks_strict, "slot_b_line", canonical_b)
            return fa.result(), fb.result()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for a, b in [f.result() for f in [pool.submit(round_trip, r) for r in range(rounds)]]:
                if a != canonical_a or b != canonical_b:
                    errors.append("并发轮次序列与原文不一致")
    except Exception as exc:  # 读取串扰/文件被改都会在这里暴露
        errors.append(repr(exc))

    independent = bool(canonical_a) and bool(canonical_b) and canonical_a != canonical_b
    stress_ok = not errors
    ok = independent and stress_ok
    note = (
        "甲乙两路私有标记在双线程并行读取下序列各自独立、多轮重读无串扰"
        if ok
        else "旁路标记未分开，或双线程并行读时序列被串改"
    )
    return {
        "ok": ok,
        "a": canonical_a,
        "b": canonical_b,
        "rounds": rounds,
        "stress_ok": stress_ok,
        "errors": errors,
        "note": note,
    }


def parse_neighbor_log(text: str | None = None) -> list[dict[str, int]]:
    if text is None:
        if not NEIGHBOR_LOG.exists():
            return []
        text = NEIGHBOR_LOG.read_text(encoding="utf-8", errors="replace")
    beats: list[dict[str, int]] = []
    for line in text.splitlines():
        m = BEAT_RE.search(line)
        if m:
            mode, b, cnt, p, n, a, bb, rise, arise, brise = m.groups()
            beats.append({
                "mode": int(mode), "b": int(b), "cnt": int(cnt), "p": int(p),
                "n": int(n), "a": int(a), "b_seen": int(bb), "rise": int(rise),
                "a_rise": int(arise), "b_rise": int(brise),
            })
    return beats


def parse_mode_sums(text: str | None = None) -> dict[int, dict[str, int]]:
    if text is None:
        if not NEIGHBOR_LOG.exists():
            return {}
        text = NEIGHBOR_LOG.read_text(encoding="utf-8", errors="replace")
    out: dict[int, dict[str, int]] = {}
    for line in text.splitlines():
        m = MODE_SUM_RE.search(line)
        if m:
            mode, arise, brise = m.groups()
            out[int(mode)] = {"a_rise": int(arise), "b_rise": int(brise)}
    return out


def _best_shift_match(trace: list[int], target: list[int], max_shift: int = 2) -> tuple[int, float]:
    """trace[k] 与 target[k-shift] 的最佳对齐命中率（shift>=0 表示延迟拍数）。"""
    best = (0, 0.0)
    for shift in range(0, max_shift + 1):
        total = hit = 0
        for k, val in enumerate(trace):
            j = k - shift
            if j < 0:
                continue
            total += 1
            if val == target[j]:
                hit += 1
        rate = hit / total if total else 0.0
        if rate > best[1]:
            best = (shift, rate)
    return best


def verify_neighbor_log(log_path: Path | str | None = None) -> dict:
    path = Path(log_path) if log_path else NEIGHBOR_LOG
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    beats = parse_neighbor_log(text)
    mode_sums = parse_mode_sums(text)
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("邻路试验台 TB_PASS", "TB_PASS neighbor isolate" in text,
        "tb_neighbor_dual.v 自检通过" if "TB_PASS neighbor isolate" in text
        else "缺少 TB_PASS neighbor isolate")
    add("逐拍记录数量=144（两段口径 × 72 拍）", len(beats) == 144,
        f"解析到 {len(beats)} 条 NEIGH_BEAT")

    for mode in (0, 1):
        seg = [x for x in beats if x["mode"] == mode]
        tag = "只计升高" if mode == 0 else "升降都计"
        add(f"口径段 {mode}（{tag}）记录数=72", len(seg) == 72,
            f"解析到 {len(seg)} 条 NEIGH_BEAT")
        if len(seg) < 20:
            continue
        p = [x["p"] for x in seg]
        n = [x["n"] for x in seg]
        a = [x["a"] for x in seg]
        b = [x["b_seen"] for x in seg]

        shift_a_p, rate_a_p = _best_shift_match(a, p)
        shift_a_n, rate_a_n = _best_shift_match(a, n)
        shift_b_n, rate_b_n = _best_shift_match(b, n)
        shift_b_p, rate_b_p = _best_shift_match(b, p)

        add(f"甲路 a_seen 只跟随 pwm_p [{tag}]",
            rate_a_p >= 0.95 and rate_a_p > rate_a_n + 0.2,
            f"最佳对齐 shift={shift_a_p} 命中率 {rate_a_p:.3f}；对 pwm_n 命中率 {rate_a_n:.3f}")
        add(f"乙路 b_seen 只跟随 pwm_n [{tag}]",
            rate_b_n >= 0.95 and rate_b_n > rate_b_p + 0.2,
            f"最佳对齐 shift={shift_b_n} 命中率 {rate_b_n:.3f}；对 pwm_p 命中率 {rate_b_p:.3f}")

        # 戳记在窗口内只会因本路升高而递增；用窗口内增量与 p/n 抬升次数对齐
        # （窗口起点可能正处在一记抬升之后，允许 ±1 的采样边界差）。
        windows_a = seg[-1]["a_rise"] - seg[0]["a_rise"]
        windows_b = seg[-1]["b_rise"] - seg[0]["b_rise"]
        rises_a = sum(1 for k in range(1, len(p)) if p[k] == 1 and p[k - 1] == 0)
        rises_b = sum(1 for k in range(1, len(n)) if n[k] == 1 and n[k - 1] == 0)
        add(f"甲路升高戳记 a_rise 只数 pwm_p 抬升 [{tag}]",
            abs(windows_a - rises_a) <= 1 and seg[-1]["a_rise"] >= 2,
            f"窗口内 a_rise 增量={windows_a} 按 p 序列重数={rises_a}（末值 {seg[-1]['a_rise']}）")
        add(f"乙路升高戳记 b_rise 只数 pwm_n 抬升 [{tag}]",
            abs(windows_b - rises_b) <= 1 and seg[-1]["b_rise"] >= 2,
            f"窗口内 b_rise 增量={windows_b} 按 n 序列重数={rises_b}（末值 {seg[-1]['b_rise']}）")

        both_low = sum(1 for x in seg if x["p"] == 0 and x["n"] == 0)
        add(f"死区同低空隙可核 [{tag}]", both_low > 0, f"pwm_p/pwm_n 同低拍数={both_low}")
        add(f"两路私有序列各自有高有低 [{tag}]",
            {0, 1}.issubset(set(a)) and {0, 1}.issubset(set(b)),
            f"a 电平集合={sorted(set(a))} b 电平集合={sorted(set(b))}")

    # 邻路戳记不得被主路口径改写：两段口径下同一路的末值必须一字不变。
    sum0 = mode_sums.get(0)
    sum1 = mode_sums.get(1)
    add("邻路戳记不受主路口径改写（两段末值相同）",
        bool(sum0 and sum1 and sum0 == sum1),
        f"只计升高末值 {sum0}；升降都计末值 {sum1}")
    # 主路 rise_count 在两段口径下应明显不同，证明拨杆只动主路。
    if len(beats) >= 144:
        m0 = [x for x in beats if x["mode"] == 0]
        m1 = [x for x in beats if x["mode"] == 1]
        add("主路戳记确实随口径改变（邻路不变）",
            m0[-1]["rise"] != m1[-1]["rise"],
            f"只计升高主路末值={m0[-1]['rise']}；升降都计主路末值={m1[-1]['rise']}")

    marks = probe_parallel()
    add("私有标记双线程并行独立", marks["ok"], marks["note"])

    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "checks": checks, "marks": {
        "a": marks["a"], "b": marks["b"], "rounds": marks["rounds"],
    }}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="双路旁听串改核验")
    parser.add_argument("command", nargs="?", default="verify", choices=["verify"])
    parser.add_argument("--log", default=None)
    args = parser.parse_args(argv)
    report = verify_neighbor_log(args.log)
    print(f"双路旁听核验：{'PASS' if report['ok'] else 'FAIL'}")
    for chk in report["checks"]:
        print(f"  [{'PASS' if chk['ok'] else 'FAIL'}] {chk['name']} —— {chk['detail']}")
    if not report["ok"]:
        raise SystemExit(1)
    print("NEIGHBOR_CONTRACT_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
