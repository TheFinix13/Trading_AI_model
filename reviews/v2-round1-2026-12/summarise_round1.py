"""Apply the round-1 pass bar and kill rule (card sections 5 and 6) to the outputs.

Reads report_*.json, trades_*.csv and controls_*.json; writes outputs/SUMMARY.md.
No new trials are run here.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"

FAMILIES = ["S1", "S2"]
MIN_TRADES = 150
PASS_POINT = 0.10
KILL_UPPER = 0.05


def load(tag):
    return json.loads((OUT / f"report_{tag}.json").read_text())


def per_symbol(tag):
    rows = list(csv.DictReader(open(OUT / f"trades_{tag}.csv")))
    out = {}
    for r in rows:
        out.setdefault(r["symbol"], []).append(float(r["net_R"]))
    return {s: (len(v), sum(v) / len(v)) for s, v in sorted(out.items())}


def main() -> None:
    lines = ["# v2 round 1: summary against the pre-registered bar (2 Dec 2026)", ""]
    lines.append("| Family | n | gross mean R | net mean R | 95% CI | 2x-cost net | years +/total | gate | verdict |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    verdicts = {}
    for fid in FAMILIES:
        b = load(f"{fid}_base")
        s = load(f"{fid}_stress2x")
        n, m = b["n_trades"], b["net_mean_R"]
        lo, hi = b["net_ci"]
        stress_m = s["net_mean_R"]
        killed = (m <= 0 and hi < KILL_UPPER) or stress_m <= 0
        underpowered = n < MIN_TRADES
        passed = (n >= MIN_TRADES and m >= PASS_POINT and lo > 0 and stress_m > 0
                  and b["years_positive"] >= 6)
        v = "KILLED" if killed else ("not shown (underpowered)" if underpowered
                                     else ("passes 1-4, check nulls" if passed else "not shown"))
        verdicts[fid] = v
        lines.append(f"| {fid} | {n} | {b['gross_mean_R']:+.3f} | {m:+.3f} | "
                     f"({lo:+.3f}, {hi:+.3f}) | {stress_m:+.3f} | "
                     f"{b['years_positive']}/{b['years_total']} | "
                     f"{'pass' if b['gate']['passed'] else 'FAIL'} | {v} |")
    lines.append("")

    lines.append("## Per instrument (base arm, net mean R)")
    lines.append("")
    lines.append("| Family | " + " | ".join(per_symbol("S1_base")) + " |")
    lines.append("| --- | --- | --- | --- |")
    for fid in FAMILIES:
        ps = per_symbol(f"{fid}_base")
        lines.append(f"| {fid} | " + " | ".join(f"{v:+.4f} (n={n})" for n, v in ps.values()) + " |")
    lines.append("")

    lines.append("## Cost split per trade (base arm, R units)")
    lines.append("")
    lines.append("| Family | spread | slippage | swap | total |")
    lines.append("| --- | --- | --- | --- | --- |")
    for fid in FAMILIES:
        c = load(f"{fid}_base")["cost_R_per_trade"]
        lines.append(f"| {fid} | {c['spread']:.4f} | {c['slippage']:.4f} | "
                     f"{c['swap']:.4f} | {c['total']:.4f} |")
    lines.append("")

    lines.append("## Null controls (base arm)")
    lines.append("")
    for fid in FAMILIES:
        p = OUT / f"controls_{fid}.json"
        if not p.exists():
            lines.append(f"- {fid}: controls not run")
            continue
        c = json.loads(p.read_text())
        lines.append(f"- **{fid}** (real net {float(c['real_mean_R']):+.3f}, {c['n_trades']} trades):")
        for x in c["controls"]:
            lines.append(f"  - {x['control']}: null mean {float(x['mean_R']):+.3f} "
                         f"(2.5-97.5%: {float(x['lo']):+.3f} to {float(x['hi']):+.3f}), "
                         f"share of nulls at or above real {float(x['p_ge']):.2f}")
    lines.append("")

    s1, s2 = load("S1_base"), load("S2_base")
    lines.append("## Criterion 8: S2 against S1")
    lines.append("")
    lines.append(f"S1: {s1['n_trades']} trades, net mean R {s1['net_mean_R']:+.4f}. "
                 f"S2 (regime-vetoed): {s2['n_trades']} trades, net mean R {s2['net_mean_R']:+.4f}. "
                 f"The overlay {'improves' if s2['net_mean_R'] > s1['net_mean_R'] else 'does not improve'} "
                 "the same entries.")
    lines.append("")

    lines.append("## Verdicts under the card")
    lines.append("")
    for fid, v in verdicts.items():
        lines.append(f"- {fid}: {v}")
    (OUT / "SUMMARY.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
