"""Numbers, tables and figures of the Results, from the graded runs.

Inputs (data/):
  runs.csv                   every graded run: outcome, dates, tokens and API cost
  cases/key.json             compound number, structures and evidence tier of each case
  compounds.csv              recorded reason for reassessment of each compound
  prism/results/             PRISM baseline candidates and their grades

Outputs (analysis/output/):
  tables/results_numbers.tex   every value quoted in the text, as LaTeX macros
  tables/results_per_case.tex  outcome of each setup and condition for each compound
  tables/results_cost.tex      cost and accuracy of every setup
  tables/results_tokens.tex    token use and accuracy of every setup
  tables/results_ablations.tex ablations against their unablated setups
  tables/prism_per_case.tex    PRISM baseline for each compound
  figures/                     results figures

Rates are pooled over replicates. Intervals are 95% percentile bootstrap
intervals from resampling cases (all replicates of a case move together).

Usage (from the repository root):
  uv run --python 3.12 --with matplotlib python analysis/build_results.py
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DEFAULT_RESULTS = DATA / "runs.csv"
OUTPUT = ROOT / "analysis" / "output"
TABLES = OUTPUT / "tables"
PER_CASE = TABLES / "results_per_case.tex"
NUMBERS = TABLES / "results_numbers.tex"
COST_TABLE = TABLES / "results_cost.tex"
TOKEN_TABLE = TABLES / "results_tokens.tex"
ABLATION_TABLE = TABLES / "results_ablations.tex"
FORMULA_TABLE = TABLES / "formula_changes.tex"
COMPOUNDS = DATA / "compounds.csv"
FIGURES = OUTPUT / "figures"

# The three setups of the main analysis. GPT-6.1 Sol replaced the pre-specified
# GPT-6 Sol after it was released; GPT-6 Sol's results are still computed (under
# its own keys) and reported in the Supporting Information.
SETUPS = ("claude-opus", "gpt61-sol", "deepseek-flash")
REPLACED_SETUP = "gpt-6-sol"
SETUP_LABELS = {"claude-opus": "Claude Opus 5.5", "gpt61-sol": "GPT-6.1 Sol", "deepseek-flash": "DeepSeek Flash",
                "gpt-6-sol": "GPT-6 Sol"}
TIERS = ("Strong", "Moderate", "Unresolved", "Retained")

# All setups, for the cost figure and table: label, model family, effort.
# Setups of one family that differ only in effort are joined in Figure 6.
COST_SETUPS = {
    "claude-opus-low": ("Claude Opus 5.5", "Claude Opus 5.5", "low"),
    "claude-opus-medium": ("Claude Opus 5.5", "Claude Opus 5.5", "medium"),
    "claude-opus": ("Claude Opus 5.5", "Claude Opus 5.5", "high"),
    "claude-sonnet-low": ("Claude Sonnet 5.5", "Claude Sonnet 5.5", "low"),
    "claude-sonnet-medium": ("Claude Sonnet 5.5", "Claude Sonnet 5.5", "medium"),
    "claude-sonnet": ("Claude Sonnet 5.5", "Claude Sonnet 5.5", "high"),
    "claude-haiku-low": ("Claude Haiku 5.5", "Claude Haiku 5.5", "low"),
    "claude-haiku-medium": ("Claude Haiku 5.5", "Claude Haiku 5.5", "medium"),
    "claude-haiku-high": ("Claude Haiku 5.5", "Claude Haiku 5.5", "high"),
    "claude-haiku-xhigh": ("Claude Haiku 5.5", "Claude Haiku 5.5", "xhigh"),
    "claude-haiku-max": ("Claude Haiku 5.5", "Claude Haiku 5.5", "max"),
    "gpt6-astra": ("GPT-6 Astra", "GPT-6 Astra", "high"),
    "gpt61-sol-low": ("GPT-6.1 Sol", "GPT-6.1 Sol", "low"),
    "gpt61-sol-medium": ("GPT-6.1 Sol", "GPT-6.1 Sol", "medium"),
    "gpt61-sol": ("GPT-6.1 Sol", "GPT-6.1 Sol", "high"),
    "gpt-6-sol": ("GPT-6 Sol", "GPT-6 Sol", "high"),
    "gpt6-luna-low": ("GPT-6 Luna", "GPT-6 Luna", "low"),
    "gpt6-luna-medium": ("GPT-6 Luna", "GPT-6 Luna", "medium"),
    "gpt6-luna-high": ("GPT-6 Luna", "GPT-6 Luna", "high"),
    "gpt6-luna-xhigh": ("GPT-6 Luna", "GPT-6 Luna", "xhigh"),
    "gpt6-luna-max": ("GPT-6 Luna", "GPT-6 Luna", "max"),
    "deepseek-flash": ("DeepSeek Flash", "DeepSeek Flash", "high"),
}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# Tiers with a reference structure: the proposed structure (strong) or the
# published structure (retained).
REFERENCE_TIERS = {"Strong": "vs_proposed", "Retained": "vs_published"}
AGREE = {"exact": 3, "connectivity": 2, "scaffold": 1, "none": 0}
BOOTSTRAP = 2000
SEED = 20260929


# ---------------------------------------------------------------------------
# Loading and statistics
# ---------------------------------------------------------------------------
# Runs that count in the analysis. A run that timed out counts as giving no
# answer; runs that were stopped, interrupted or failed for other reasons do not count.
COUNTED = {"completed", "timeout"}

def read_key() -> dict[str, dict]:
    """The grading key: compound number, structures and evidence tier of each case."""
    return {c["case_id"]: c for c in json.loads((DATA / "cases" / "key.json").read_text())}


# DeepSeek Flash on compounds 29-32 ran on the same weights served by DeepInfra,
# because DeepSeek's own API had by then moved to a later update.
SETUP_ALIASES = {"deepseek-flash-deepinfra": "deepseek-flash"}


MAIN_CONDITIONS = ("elucidate", "elucidate_formula", "check_published", "check_proposed", "compare")


def in_main_analysis(row: dict) -> bool:
    """Runs of the main analysis: the main setups (and GPT-6 Sol, which GPT-6.1 Sol
    replaced), replicates 1 and 2 of the five main conditions."""
    return (SETUP_ALIASES.get(row["setup"], row["setup"]) in (*SETUPS, REPLACED_SETUP)
            and int(row["replicate"]) <= 2 and row["condition"] in MAIN_CONDITIONS)


def load(path: Path) -> list[dict]:
    with path.open(newline="") as handle:
        rows = [row for row in csv.DictReader(handle)
                if row["status"] in COUNTED]
    for row in rows:
        row["setup"] = SETUP_ALIASES.get(row["setup"], row["setup"])
        row["replicate"] = int(row["replicate"])
        if row["status"] == "timeout":
            # A run that reached the time limit gives no answer, even if it
            # had written a provisional answer.json before being stopped.
            row.update({"vs_proposed": "none", "vs_published": "none",
                        "answer_inchikey": "", "kept_candidate": "False" if row["kept_candidate"] else "",
                        "chosen": "other" if row["chosen"] else ""})
    return rows


def at_least(value: str, level: str) -> bool:
    return AGREE.get(value, 0) >= AGREE[level]


def rate(rows: list[dict], hit) -> tuple[float, int, int]:
    k = sum(1 for row in rows if hit(row))
    return (k / len(rows) if rows else float("nan")), k, len(rows)


def bootstrap(rows: list[dict], statistic, reps: int = BOOTSTRAP) -> tuple[float, float]:
    """Percentile interval for statistic(rows), resampling cases."""
    by_case = defaultdict(list)
    for row in rows:
        by_case[row["case_id"]].append(row)
    cases = sorted(by_case)
    if not cases:
        return float("nan"), float("nan")
    rng = random.Random(SEED)
    values = []
    for _ in range(reps):
        sample = [r for c in (rng.choice(cases) for _ in cases) for r in by_case[c]]
        value = statistic(sample)
        if value == value:  # not NaN
            values.append(value)
    values.sort()
    if not values:
        return float("nan"), float("nan")
    return values[int(0.025 * len(values))], values[int(0.975 * len(values)) - 1]


def select(rows, setup=None, condition=None, tier=None):
    return [r for r in rows
            if (setup is None or r["setup"] == setup)
            and (condition is None or r["condition"] == condition)
            and (tier is None or tier == "all" or r["evidence_tier"] == tier)]


# ---------------------------------------------------------------------------
# Quantities named in the analysis plan
# ---------------------------------------------------------------------------
def compute(rows: list[dict], setups: tuple[str, ...] = SETUPS) -> dict[str, str]:
    out: dict[str, str] = {
        "runs": str(len(rows)),
        "replicates": str(max((r["replicate"] for r in rows), default=0)),
    }

    def put_rate(name, subset, hit):
        value, k, n = rate(subset, hit)
        if not n:
            return
        low, high = bootstrap(subset, lambda s: rate(s, hit)[0])
        out[name] = f"{100 * value:.0f}\\%"
        out[name + "/count"] = f"{k} of {n}"
        out[name + "/ci"] = f"{100 * low:.0f}--{100 * high:.0f}\\%"

    for setup in setups:
        runs = select(rows, setup)
        if not runs:
            continue
        out[f"{setup}/runs"] = str(len(runs))
        for tier in (*TIERS, "all"):
            t = tier.lower()
            for condition in ("elucidate", "elucidate_formula"):
                subset = select(rows, setup, condition, tier)
                for level in ("exact", "connectivity", "scaffold"):
                    put_rate(f"{setup}/{condition}/{t}/{level}", subset,
                             lambda r, level=level: at_least(r["vs_proposed"], level))
                put_rate(f"{setup}/{condition}/{t}/published", subset,
                         lambda r: at_least(r["vs_published"], "connectivity"))
            for arm in ("check_proposed", "check_published"):
                put_rate(f"{setup}/{arm}/{t}/kept", select(rows, setup, arm, tier),
                         lambda r: r["kept_candidate"] == "True")
            both = select(rows, setup, "check_proposed", tier) + select(rows, setup, "check_published", tier)
            if both:
                def discrimination(sample):
                    kept = lambda arm: rate([r for r in sample if r["condition"] == arm],
                                            lambda r: r["kept_candidate"] == "True")[0]
                    return kept("check_proposed") - kept("check_published")
                value = discrimination(both)
                low, high = bootstrap(both, discrimination)
                out[f"{setup}/discrimination/{t}"] = f"{100 * value:+.0f}"
                out[f"{setup}/discrimination/{t}/ci"] = f"{100 * low:+.0f} to {100 * high:+.0f}"
            for choice in ("proposed", "published", "other"):
                put_rate(f"{setup}/compare/{t}/{choice}", select(rows, setup, "compare", tier),
                         lambda r, choice=choice: r["chosen"] == choice)

        # Formula effect, paired by case and replicate, at the connectivity level.
        pairs = defaultdict(dict)
        for row in select(rows, setup):
            if row["condition"] in ("elucidate", "elucidate_formula"):
                pairs[(row["case_id"], row["replicate"])][row["condition"]] = at_least(row["vs_proposed"], "connectivity")
        diff = [(p["elucidate_formula"], p["elucidate"]) for p in pairs.values() if len(p) == 2]
        out[f"{setup}/formula/improved"] = str(sum(1 for f, g in diff if f and not g))
        out[f"{setup}/formula/worsened"] = str(sum(1 for f, g in diff if g and not f))
        out[f"{setup}/formula/pairs"] = str(len(diff))

        # Consistency across replicates: cases whose replicates all give one constitution.
        for condition in ("elucidate", "elucidate_formula", "check_published", "check_proposed", "compare"):
            answers = defaultdict(list)
            for row in select(rows, setup, condition):
                answers[row["case_id"]].append(row["answer_inchikey"].split("-")[0] or "invalid")
            replicated = [a for a in answers.values() if len(a) > 1]
            if replicated:
                same = sum(1 for a in replicated if len(set(a)) == 1)
                out[f"{setup}/{condition}/consistent"] = f"{same} of {len(replicated)}"

    key = read_key()
    changed_formula = {c for c, v in key.items() if v["published_formula"] != v["proposed_formula"]}
    for setup in setups:
        # What elucidation runs gave when they did not reach the proposed structure.
        misses = [r for r in select(rows, setup) if r["condition"].startswith("elucidate")
                  and not at_least(r["vs_proposed"], "connectivity")]
        if misses:
            n = len(misses)
            out[f"{setup}/miss/runs"] = str(n)
            out[f"{setup}/miss/invalid"] = f"{100 * sum(not r['answer_inchikey'] for r in misses) / n:.0f}\\%"
            out[f"{setup}/miss/sameformula"] = f"{100 * sum(bool(r['answer_inchikey']) and r['answer_formula'] == key[r['case_id']]['proposed_formula'] for r in misses) / n:.0f}\\%"
            out[f"{setup}/miss/published"] = f"{100 * sum(at_least(r['vs_published'], 'connectivity') for r in misses) / n:.0f}\\%"
        # Supplied formulas that the proposed structure contradicts.
        conflict = [r for r in select(rows, setup, "elucidate_formula") if r["case_id"] in changed_formula]
        valid = [r for r in conflict if r["answer_inchikey"]]
        if conflict:
            out[f"{setup}/formula/conflict/departed"] = (
                f"{sum(r['answer_formula'] != key[r['case_id']]['published_formula'] for r in valid)} of {len(valid)}")
            out[f"{setup}/formula/conflict/proposed"] = (
                f"{sum(at_least(r['vs_proposed'], 'connectivity') for r in conflict)} of {len(conflict)}")
        # What replaced a rejected published structure in the strong tier.
        rejected = [r for r in select(rows, setup, "check_published", "Strong") if r["kept_candidate"] == "False"]
        if rejected:
            out[f"{setup}/check_published/strong/rejected"] = str(len(rejected))
            out[f"{setup}/check_published/strong/rejected/proposed"] = str(
                sum(at_least(r["vs_proposed"], "connectivity") for r in rejected))
    out["formula/conflict/cases"] = str(len(changed_formula))
    out.update(formula_changes(key, changed_formula))
    # Where supplying a wrong formula turned a correct elucidation into a wrong one.
    for setup in setups:
        pairs = defaultdict(dict)
        for row in select(rows, setup):
            if row["case_id"] in changed_formula and row["condition"] in ("elucidate", "elucidate_formula"):
                pairs[(int(row["compound"]), row["replicate"])][row["condition"]] = at_least(row["vs_proposed"],
                                                                                            "connectivity")
        worse = sorted(c for (c, _), p in pairs.items() if p.get("elucidate") and p.get("elucidate_formula") is False)
        out[f"{setup}/formula/worsened/conflict"] = str(len(worse))
        out[f"{setup}/formula/worsened/conflict/list"] = ", ".join(f"\\textbf{{{c}}}" for c in sorted(set(worse)))
    # Strong-tier cases that every setup solved in every elucidation run without the formula.
    # Only compounds that every setup has run count.
    by_case, ran = defaultdict(list), defaultdict(set)
    for r in rows:
        if r["condition"] == "elucidate" and r["evidence_tier"] == "Strong" and r["setup"] in setups:
            by_case[int(r["compound"])].append(at_least(r["vs_proposed"], "connectivity"))
            ran[int(r["compound"])].add(r["setup"])
    by_case = {c: v for c, v in by_case.items() if ran[c] == set(setups)}
    solved = sorted(c for c, v in by_case.items() if all(v))
    out["allsolved/count"] = str(len(solved))
    out["allsolved/list"] = ", ".join(f"\\textbf{{{c}}}" for c in solved)
    out["allsolved/none"] = str(sum(1 for v in by_case.values() if not any(v)))
    # Split into proposals that are known compounds and new structures.
    words = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
             "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
    for name, group in (("known", [c for c in solved if c in KNOWN_COMPOUNDS]),
                        ("new", [c for c in solved if c not in KNOWN_COMPOUNDS])):
        out[f"allsolved/{name}/count"] = str(len(group))
        out[f"allsolved/{name}/word"] = words[len(group)] if len(group) < len(words) else str(len(group))
        out[f"allsolved/{name}/list"] = ", ".join(f"\\textbf{{{c}}}" for c in group)

    # Calibration: stated confidence against agreement with the proposed structure,
    # in the strong tier, where the proposed structure is our best estimate of the truth.
    for setup in setups:
        scored = []
        for row in select(rows, setup, tier="Strong"):
            try:
                confidence = float(row["confidence"])
            except (TypeError, ValueError):
                continue
            correct = at_least(row["vs_proposed"], "connectivity")
            scored.append((min(max(confidence, 0.0), 1.0), correct))
        if scored:
            right = [c for c, ok in scored if ok]
            wrong = [c for c, ok in scored if not ok]
            out[f"{setup}/calibration/brier"] = f"{sum((c - ok) ** 2 for c, ok in scored) / len(scored):.2f}"
            out[f"{setup}/calibration/runs"] = str(len(scored))
            if right:
                out[f"{setup}/calibration/confidence_correct"] = f"{sum(right) / len(right):.2f}"
            if wrong:
                out[f"{setup}/calibration/confidence_incorrect"] = f"{sum(wrong) / len(wrong):.2f}"

    # Agreement between setups: same constitution for the same condition, case and replicate.
    answers = {(r["setup"], r["condition"], r["case_id"], r["replicate"]): r["answer_inchikey"].split("-")[0]
               for r in rows if r["answer_inchikey"]}
    present = [s for s in setups if select(rows, s)]
    for i, first in enumerate(present):
        for second in present[i + 1:]:
            shared = [(k[1:], v) for k, v in answers.items() if k[0] == first and (second, *k[1:]) in answers]
            if shared:
                same = sum(1 for key, block in shared if answers[(second, *key)] == block)
                out[f"agreement/{first}/{second}"] = f"{100 * same / len(shared):.0f}\\%"
                out[f"agreement/{first}/{second}/count"] = f"{same} of {len(shared)}"
    return out


def run_records() -> dict[str, str]:
    """Dates of the runs and counts of runs of the main analysis that reached the
    time limit or were stopped, from data/runs.csv."""
    out: dict[str, str] = {}
    path = DATA / "runs.csv"
    if not path.exists():
        return out
    with path.open(newline="") as handle:
        records = list(csv.DictReader(handle))
    starts = [r["started"] for r in records if r["started"]]
    ends = [r["finished"] for r in records if r["finished"]]
    timeouts, stopped = defaultdict(int), 0
    for r in records:
        if in_main_analysis(r) and SETUP_ALIASES.get(r["setup"], r["setup"]) in SETUPS:
            if r["status"] == "timeout":
                timeouts[r["setup"]] += 1
            stopped += r["status"] == "stopped"
    fmt = lambda d: f"{int(d[8:10])}~{['January','February','March','April','May','June','July','August','September','October','November','December'][int(d[5:7]) - 1]} {d[:4]}"
    if starts:
        out["records/first"] = fmt(min(starts))
        out["records/last"] = fmt(max(ends or starts))
    out["records/stopped"] = str(stopped)
    for setup in SETUPS:
        out[f"records/timeouts/{setup}"] = str(timeouts.get(setup, 0))
    return out


def write_numbers(values: dict[str, str]) -> None:
    # Flag zero-width intervals (all or no runs agreed), so that \resci in the
    # manuscript prints a count instead of an interval.
    values = dict(values)
    for name in list(values):
        if name.endswith("/ci") and values[name] in ("100--100\\%", "0--0\\%"):
            values[name[:-3] + "/degenerate"] = "1"
    lines = ["% Generated by analysis/build_results.py; do not edit.",
             f"% {len(values)} values."]
    for name, value in sorted(values.items()):
        lines.append(f"\\expandafter\\def\\csname res@{name}\\endcsname{{{value}}}")
    NUMBERS.write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------
def figures(rows: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    from matplotlib.ticker import PercentFormatter

    from build_paper_figures import BLUE_DARK, BLUE_LIGHT, BLUE_MID, GREY, INK_2, ORANGE, RULE, save, style

    style()
    setups = [s for s in SETUPS if select(rows, s)]

    def panel_axes(ax, title):
        ax.set_title(title, fontsize=7.5, pad=4)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(length=0, labelsize=6.6)
        ax.yaxis.grid(True, color="#ecebe8", lw=0.5)
        ax.set_axisbelow(True)

    def with_ci(subset, hit):
        value, _, n = rate(subset, hit)
        low, high = bootstrap(subset, lambda s: rate(s, hit)[0], reps=500)
        return value, low, high, n

    # Figure 2: elucidation, agreement with the proposed structure by tier
    fig, axes = plt.subplots(1, len(setups), figsize=(7.0, 2.3), sharey=True, squeeze=False)
    for ax, setup in zip(axes[0], setups):
        for offset, condition, color in ((-0.18, "elucidate", BLUE_LIGHT), (0.18, "elucidate_formula", BLUE_DARK)):
            for i, tier in enumerate(TIERS):
                v, lo, hi, n = with_ci(select(rows, setup, condition, tier),
                                       lambda r: at_least(r["vs_proposed"], "connectivity"))
                if n:
                    ax.bar(i + offset, v, width=0.34, color=color, edgecolor="white", lw=0.8)
                    ax.plot([i + offset] * 2, [lo, hi], color=INK_2, lw=0.8)
        ax.set_xticks(range(len(TIERS)), TIERS, rotation=0, fontsize=6.4)
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_formatter(PercentFormatter(1.0))
        panel_axes(ax, SETUP_LABELS[setup])
    axes[0][0].set_ylabel("Agreement with proposed\n(connectivity, % of runs)", fontsize=6.8)
    fig.legend(handles=[Patch(color=BLUE_LIGHT, label="NMR data only"), Patch(color=BLUE_DARK, label="With formula")],
               loc="lower center", ncol=2, frameon=False, fontsize=6.6, bbox_to_anchor=(0.5, -0.04))
    fig.subplots_adjust(left=0.1, right=0.99, top=0.88, bottom=0.2, wspace=0.08)
    save(fig, "fig3_elucidation")

    # Figure 3: checking, keep rate in the two arms by tier
    fig, axes = plt.subplots(1, len(setups), figsize=(7.0, 2.3), sharey=True, squeeze=False)
    for ax, setup in zip(axes[0], setups):
        for i, tier in enumerate(TIERS):
            points = {}
            for arm, color in (("check_proposed", BLUE_DARK), ("check_published", ORANGE)):
                v, lo, hi, n = with_ci(select(rows, setup, arm, tier), lambda r: r["kept_candidate"] == "True")
                if n:
                    x = i + (-0.12 if arm == "check_proposed" else 0.12)
                    ax.plot([x, x], [lo, hi], color=color, lw=0.8)
                    ax.plot(x, v, marker="o", ms=5, color=color)
                    points[arm] = (x, v)
            if len(points) == 2:
                (x1, y1), (x2, y2) = points["check_proposed"], points["check_published"]
                ax.plot([x1, x2], [y1, y2], color=RULE, lw=0.7, zorder=0)
        ax.set_xticks(range(len(TIERS)), TIERS, fontsize=6.4)
        ax.set_ylim(-0.02, 1.02)
        ax.yaxis.set_major_formatter(PercentFormatter(1.0))
        panel_axes(ax, SETUP_LABELS[setup])
    axes[0][0].set_ylabel("Candidate A kept (% of runs)", fontsize=6.8)
    fig.legend(handles=[plt.Line2D([], [], marker="o", ls="", color=BLUE_DARK, label="A = proposed structure"),
                        plt.Line2D([], [], marker="o", ls="", color=ORANGE, label="A = published structure")],
               loc="lower center", ncol=2, frameon=False, fontsize=6.6, bbox_to_anchor=(0.5, -0.04))
    fig.subplots_adjust(left=0.1, right=0.99, top=0.88, bottom=0.2, wspace=0.08)
    save(fig, "fig4_checking")

    # Figure 4: comparison, choice by tier
    fig, axes = plt.subplots(1, len(setups), figsize=(7.0, 2.1), sharey=True, squeeze=False)
    colors = {"proposed": BLUE_DARK, "published": ORANGE, "other": GREY}
    for ax, setup in zip(axes[0], setups):
        for i, tier in enumerate(TIERS):
            subset = select(rows, setup, "compare", tier)
            left = 0.0
            for choice in ("proposed", "published", "other"):
                v = rate(subset, lambda r, c=choice: r["chosen"] == c)[0] if subset else 0
                ax.barh(i, v, left=left, color=colors[choice], edgecolor="white", lw=0.8, height=0.66)
                left += v
        ax.set_yticks(range(len(TIERS)), TIERS, fontsize=6.6)
        ax.invert_yaxis()
        ax.set_xlim(0, 1)
        ax.xaxis.set_major_formatter(PercentFormatter(1.0))
        ax.set_title(SETUP_LABELS[setup], fontsize=7.5, pad=4)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.tick_params(length=0, labelsize=6.4)
    fig.legend(handles=[Patch(color=c, label=l.capitalize() if l != "other" else "Neither") for l, c in colors.items()],
               loc="lower center", ncol=3, frameon=False, fontsize=6.6, bbox_to_anchor=(0.5, -0.05))
    fig.supxlabel("Runs (%)", fontsize=6.8, y=0.1)
    fig.subplots_adjust(left=0.1, right=0.99, top=0.87, bottom=0.3, wspace=0.12)
    save(fig, "figS_comparison")

    # Figure 5: per-case matrix, fraction of replicates in agreement
    conditions = [("elucidate", "Eluc."), ("elucidate_formula", "Eluc.+F"), ("check_proposed", "A=prop."),
                  ("check_published", "A=pub."), ("compare", "Comp.")]

    def score(row):
        if row["condition"].startswith("elucidate"):
            return at_least(row["vs_proposed"], "connectivity")
        if row["condition"].startswith("check"):
            return row["kept_candidate"] == "True"
        return row["chosen"] == "proposed"

    cases = sorted({(TIERS.index(r["evidence_tier"]), int(r["compound"])) for r in rows})
    columns = [(s, c) for s in setups for c, _ in conditions]
    gap = 0.6   # space between the agents' blocks of columns, with a rule in it
    xpos = [x + (x // len(conditions)) * gap for x in range(len(columns))]
    right = xpos[-1] + 1
    fig, ax = plt.subplots(figsize=(7.0, 0.15 * len(cases) + 1.4))
    ramp = matplotlib.colors.LinearSegmentedColormap.from_list("agree", ["#f4f3f0", BLUE_MID, BLUE_DARK])
    for y, (tier_index, compound) in enumerate(cases):
        for x, (setup, condition) in enumerate(columns):
            subset = [r for r in rows if r["setup"] == setup and r["condition"] == condition and int(r["compound"]) == compound]
            if subset:
                v = sum(score(r) for r in subset) / len(subset)
                ax.add_patch(plt.Rectangle((xpos[x] + 0.05, y + 0.05), 0.9, 0.9, color=ramp(v)))
            else:   # no task in this condition (no comparison for a retained structure)
                ax.add_patch(plt.Rectangle((xpos[x] + 0.05, y + 0.05), 0.9, 0.9, facecolor="white",
                                           edgecolor="#9a9893", hatch="////", lw=0.4))
        ax.text(-0.3, y + 0.5, str(compound), ha="right", va="center", fontsize=5.8, color=INK_2)
    for x, (setup, condition) in enumerate(columns):
        ax.text(xpos[x] + 0.5, -0.3, dict(conditions)[condition], ha="center", va="bottom", fontsize=5.6, rotation=90)
    for k, setup in enumerate(setups):
        start = xpos[k * len(conditions)]
        ax.text(start + len(conditions) / 2, -3.2, SETUP_LABELS[setup], ha="center", fontsize=7)
        if k:
            ax.plot([start - gap / 2] * 2, [-3.4, len(cases)], color=INK_2, lw=0.7)
    tiers_present = [t for t, _ in cases]
    for tier_index in sorted(set(tiers_present)):
        first = tiers_present.index(tier_index)
        last = len(tiers_present) - tiers_present[::-1].index(tier_index)
        ax.plot([-1.5, -1.5], [first + 0.15, last - 0.15], color=INK_2, lw=0.8)
        ax.text(-1.8, (first + last) / 2, TIERS[tier_index], rotation=90, ha="right", va="center", fontsize=6.6)
        if first:
            ax.plot([-1.2, right], [first, first], color="white", lw=2.5)
    ax.set_xlim(-2.8, right)
    ax.set_ylim(len(cases), -3.6)
    ax.axis("off")
    bar = fig.add_axes([0.35, 0.02, 0.3, 0.012])
    fig.colorbar(matplotlib.cm.ScalarMappable(cmap=ramp), cax=bar, orientation="horizontal")
    bar.tick_params(labelsize=6, length=0)
    bar.set_title("Fraction of replicates: agree with proposed (Eluc.), keep A (A=), choose proposed (Comp.)",
                  fontsize=6.2, pad=3)
    save(fig, "fig5_case_matrix")


# ---------------------------------------------------------------------------
# Cost and accuracy (Figure 6, SI table)
# ---------------------------------------------------------------------------
def load_all(path: Path) -> tuple[list[dict], dict[str, float], dict[str, tuple[int, int, int]]]:
    """Every graded run, the API cost of each costed run, and its tokens:
    (output tokens, all tokens, requests)."""
    rows = load(path)
    costs, tokens = {}, {}
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            if row["status"] in COUNTED and row["cost_usd"]:
                costs[row["run_id"]] = float(row["cost_usd"])
                count = {k: int(row[k] or 0) for k in ("input_tokens", "cached_input_tokens",
                                                        "cache_write_tokens", "output_tokens", "requests")}
                # Claude reports uncached input, cache reads and cache writes separately;
                # Codex's input_tokens already includes the cached and written tokens.
                prompt = count["input_tokens"]
                if row["model"].startswith("claude"):
                    prompt += count["cached_input_tokens"] + count["cache_write_tokens"]
                # Output tokens include reasoning tokens in both harnesses.
                tokens[row["run_id"]] = (count["output_tokens"], prompt + count["output_tokens"],
                                         count["requests"])
    return [r for r in rows if r["run_id"] in costs], costs, tokens


def correct(row: dict) -> bool:
    """The final structure has the constitution of the reference structure."""
    return at_least(row[REFERENCE_TIERS[row["evidence_tier"]]], "connectivity")


def cost_accuracy(rows: list[dict], costs: dict[str, float],
                  tokens: dict[str, tuple[int, int, int]]) -> dict[str, dict]:
    """Per setup: accuracy, mean cost and mean tokens over runs on cases with a
    reference structure, with bootstrap intervals over cases, and cost over all runs."""
    out = {}
    for setup in COST_SETUPS:
        runs = [r for r in rows if r["setup"] == setup]
        scored = [r for r in runs if r["evidence_tier"] in REFERENCE_TIERS]
        if not scored:
            continue
        mean_cost = lambda sample: sum(costs[r["run_id"]] for r in sample) / len(sample)
        mean_output = lambda sample: sum(tokens[r["run_id"]][0] for r in sample) / len(sample)
        mean_total = lambda sample: sum(tokens[r["run_id"]][1] for r in sample) / len(sample)
        accuracy = lambda sample: rate(sample, correct)[0]
        every = sorted(costs[r["run_id"]] for r in runs)
        out[setup] = {
            "runs": len(runs), "scored": len(scored), "correct": sum(map(correct, scored)),
            "cases": len({r["case_id"] for r in scored}),
            "accuracy": accuracy(scored), "accuracy_ci": bootstrap(scored, accuracy),
            "cost": mean_cost(scored), "cost_ci": bootstrap(scored, mean_cost),
            "output": mean_output(scored), "output_ci": bootstrap(scored, mean_output),
            "total": mean_total(scored), "total_ci": bootstrap(scored, mean_total),
            "requests": sum(tokens[r["run_id"]][2] for r in scored) / len(scored),
            "cost_all": sum(every) / len(every),
            "cost_all_sd": (sum((c - sum(every) / len(every)) ** 2 for c in every) / (len(every) - 1)) ** 0.5,
            "cost_all_median": every[len(every) // 2] if len(every) % 2 else (every[len(every) // 2 - 1] + every[len(every) // 2]) / 2,
            "cost_total": sum(every),
            "elucidate_strong": rate(select(runs, condition="elucidate", tier="Strong"),
                                     lambda r: at_least(r["vs_proposed"], "connectivity"))[0],
            "longest_hours": max(int(r["seconds"] or 0) for r in runs) / 3600,
            "median_minutes": statistics.median(int(r["seconds"] or 0) for r in runs) / 60,
        }
    return out


def money(value: float) -> str:
    return f"\\${value:.2f}" if value >= 0.1 else (f"\\${value:.3f}" if value >= 0.01 else f"\\${value:.4f}")


def token_count(value: float) -> str:
    """A token count for the text: 2\\,300, 41\\,000, 1.2~million."""
    if value >= 1e6:
        return f"{value / 1e6:.1f}~million"
    rounded = f"{float(f'{value:.2g}'):,.0f}"
    return rounded.replace(",", "\\,")


def cost_numbers(summary: dict[str, dict]) -> dict[str, str]:
    out = {}
    for setup, v in summary.items():
        key = f"cost/{setup}"
        out[f"{key}/accuracy"] = f"{100 * v['accuracy']:.0f}\\%"
        out[f"{key}/accuracy/ci"] = f"{100 * v['accuracy_ci'][0]:.0f}--{100 * v['accuracy_ci'][1]:.0f}\\%"
        out[f"{key}/accuracy/count"] = f"{v['correct']} of {v['scored']}"
        out[f"{key}/mean"] = money(v["cost"])
        out[f"{key}/all/mean"] = money(v["cost_all"])
        out[f"{key}/all/sd"] = money(v["cost_all_sd"])
        out[f"{key}/all/median"] = money(v["cost_all_median"])
        out[f"{key}/elucidate/strong"] = f"{100 * v['elucidate_strong']:.0f}\\%"
        out[f"{key}/longest"] = f"{v['longest_hours']:.1f}"
        out[f"{key}/median-minutes"] = f"{v['median_minutes']:.0f}"
        out[f"tokens/{setup}/output"] = token_count(v["output"])
        out[f"tokens/{setup}/total"] = token_count(v["total"])
        out[f"tokens/{setup}/requests"] = f"{v['requests']:.0f}"
    if summary:
        out["cost/total"] = f"\\${sum(v['cost_total'] for v in summary.values()):,.0f}"
        out["cost/runs"] = f"{sum(v['runs'] for v in summary.values()):,}"
        out["cost/setups"] = str(len(summary))
        out["cost/cases"] = str(max(v["cases"] for v in summary.values()))
    return out


def write_cost_table(summary: dict[str, dict]) -> None:
    lines = ["% Generated by analysis/build_results.py; do not edit.",
             "\\begin{table}[H]", "\\centering", "\\footnotesize", "\\setlength{\\tabcolsep}{4pt}",
             "\\caption{API cost and accuracy of every setup. Cost is the cost of each run's tokens at the "
             "providers' list prices as of 1 October 2026 (for DeepSeek Flash on compounds "
             "\\textbf{29}--\\textbf{32} and its repeated runs on \\textbf{18}, served by DeepInfra, as of 5 November 2026). GPT-6 Astra and "
             "GPT-6 Sol were run on compounds \\textbf{1}--\\textbf{28} only, so their accuracy is over 18 "
             "rather than 22 cases. Mean, SD and median are "
             "over all completed runs; accuracy and its cost are over runs on the cases with a "
             "reference structure (strong and retained tiers), with 95\\% bootstrap intervals over cases.}",
             "\\label{tab:cost}",
             "\\begin{tabular}{@{}llrrrrrl@{}}", "\\toprule",
             "Model & Effort & Runs & Mean & SD & Median & Mean, scored & Accuracy (95\\% CI) \\\\", "\\midrule"]
    for setup, v in summary.items():
        label, _, effort = COST_SETUPS[setup]
        lines.append(f"{label} & {effort} & {v['runs']} & {money(v['cost_all'])} & {money(v['cost_all_sd'])} & "
                     f"{money(v['cost_all_median'])} & {money(v['cost'])} & {100 * v['accuracy']:.0f}\\% "
                     f"({100 * v['accuracy_ci'][0]:.0f}--{100 * v['accuracy_ci'][1]:.0f}\\%) \\\\")
    lines += ["\\bottomrule", "\\end{tabular}", "\\end{table}"]
    COST_TABLE.write_text("\n".join(lines) + "\n")


def write_token_table(summary: dict[str, dict]) -> None:
    lines = ["% Generated by analysis/build_results.py; do not edit.",
             "\\begin{table}[H]", "\\centering", "\\footnotesize", "\\setlength{\\tabcolsep}{4pt}",
             "\\caption{Token use and accuracy of every setup, over runs on the cases with a reference "
             "structure (strong and retained tiers). Output tokens include reasoning tokens; all tokens add "
             "every prompt token of every request, whether or not it was read from the cache. Requests are "
             "API requests per run. Means with 95\\% bootstrap intervals over cases. Each provider has its "
             "own tokenizer.}",
             "\\label{tab:tokens}",
             "\\begin{tabular}{@{}llrrrl@{}}", "\\toprule",
             "Model & Effort & Requests & Output tokens (95\\% CI) & All tokens (95\\% CI) & Accuracy \\\\",
             "\\midrule"]
    thousands = lambda x: f"{x / 1e3:,.1f}k" if x < 1e5 else f"{x / 1e3:,.0f}k"
    millions = lambda x: f"{x / 1e6:.2f}M"
    for setup, v in summary.items():
        label, _, effort = COST_SETUPS[setup]
        lines.append(f"{label} & {effort} & {v['requests']:.1f} & {thousands(v['output'])} "
                     f"({thousands(v['output_ci'][0])}--{thousands(v['output_ci'][1])}) & {millions(v['total'])} "
                     f"({millions(v['total_ci'][0])}--{millions(v['total_ci'][1])}) & {100 * v['accuracy']:.0f}\\% \\\\")
    lines += ["\\bottomrule", "\\end{tabular}", "\\end{table}"]
    TOKEN_TABLE.write_text("\n".join(lines) + "\n")


# Colour and marker by provider; the models of one provider are shades of its colour
# and are identified by direct labels. Blue and orange are avoided because they
# mean proposed and published structure in the other figures.
PROVIDERS = {"Claude": ("#b4532a", "s"), "GPT": ("#1baf7a", "o"), "DeepSeek": ("#4a3aa7", "D")}
FAMILY_COLOURS = {"Claude Opus 5.5": "#b4532a", "Claude Sonnet 5.5": "#e0956b", "Claude Haiku 5.5": "#6e2c12",
                  "GPT-6 Astra": "#0d6b4b", "GPT-6.1 Sol": "#1baf7a", "GPT-6 Sol": "#86cfb2",
                  "GPT-6 Luna": "#5b8a7c", "DeepSeek Flash": "#4a3aa7"}
# One panel per provider group, so that the effort series of different models do not overlap.
TRADEOFF_PANELS = (("Anthropic", ("Claude",)), ("OpenAI and DeepSeek", ("GPT", "DeepSeek")))
# Marker area (points squared) encodes reasoning effort.
EFFORT_SIZES = {"low": 9, "medium": 17, "high": 28, "xhigh": 40, "max": 55}
# Each model is labelled once, per plotted quantity: the effort level the label is
# attached to, its offset in points and its horizontal alignment.
TRADEOFF_LABELS = {
    "cost": {"Claude Opus 5.5": ("high", (6, 8), "left"), "Claude Sonnet 5.5": ("high", (-6, 9), "right"),
             "Claude Haiku 5.5": ("max", (6, -9), "left"), "GPT-6 Astra": ("high", (0, 10), "center"),
             "GPT-6.1 Sol": ("low", (-7, 0), "right"), "GPT-6 Sol": ("high", (7, 0), "left"),
             "GPT-6 Luna": ("max", (7, -7), "left"), "DeepSeek Flash": ("high", (-7, 0), "right")},
    "output": {"Claude Opus 5.5": ("high", (6, 8), "left"), "Claude Sonnet 5.5": ("low", (0, -9), "left"),
               "Claude Haiku 5.5": ("max", (6, -9), "left"), "GPT-6 Astra": ("high", (0, 10), "center"),
               "GPT-6.1 Sol": ("low", (-7, 0), "right"), "GPT-6 Sol": ("high", (7, 0), "left"),
               "GPT-6 Luna": ("max", (7, -7), "left"), "DeepSeek Flash": ("high", (-7, 0), "right")},
    "total": {"Claude Opus 5.5": ("high", (6, 8), "left"), "Claude Sonnet 5.5": ("medium", (-4, -9), "center"),
              "Claude Haiku 5.5": ("max", (6, -9), "left"), "GPT-6 Astra": ("high", (0, 10), "center"),
              "GPT-6.1 Sol": ("low", (-7, 0), "right"), "GPT-6 Sol": ("high", (7, 0), "left"),
              "GPT-6 Luna": ("max", (7, -7), "left"), "DeepSeek Flash": ("high", (-7, 0), "right")},
}


def draw_tradeoff(axes, summary: dict[str, dict], x: str) -> None:
    """Accuracy against summary[setup][x] in two panels (Anthropic; OpenAI and
    DeepSeek), one line per model joining its effort levels, marker size giving the
    effort, on a shared logarithmic x axis. Intervals are given in the tables."""
    from build_paper_figures import RULE

    families = defaultdict(list)
    for setup, v in summary.items():
        _, family, effort = COST_SETUPS[setup]
        families[family].append((EFFORTS.index(effort), effort, v))
    values = [v[x] for v in summary.values()]
    for ax, (title, prefixes) in zip(axes, TRADEOFF_PANELS):
        for family, points in families.items():
            if not family.startswith(prefixes):
                continue
            points.sort(key=lambda p: p[0])
            colour = FAMILY_COLOURS[family]
            marker = next(m for k, (_, m) in PROVIDERS.items() if family.startswith(k))
            xs = [p[2][x] for p in points]
            ys = [100 * p[2]["accuracy"] for p in points]
            # Claude Sonnet 5.5 overlaps Claude Haiku 5.5 at low cost: open markers and
            # a dashed line keep both visible.
            hollow = family == "Claude Sonnet 5.5"
            if len(points) > 1:
                ax.plot(xs, ys, color=colour, lw=1.0, ls="--" if hollow else "-", zorder=5 if hollow else 2)
            for xv, yv, p in zip(xs, ys, points):   # smaller (lower-effort) markers drawn on top
                ax.scatter([xv], [yv], s=EFFORT_SIZES[p[1]], marker=marker,
                           color="white" if hollow else colour, edgecolors=colour if hollow else "white",
                           linewidths=1.0 if hollow else 0.6,
                           zorder=(6 if hollow else 4) + (len(EFFORTS) - p[0]) / 10)
            effort, offset, ha = TRADEOFF_LABELS[x][family]
            anchor = next(p[2] for p in points if p[1] == effort)
            ax.annotate(family, (anchor[x], 100 * anchor["accuracy"]), xytext=offset, textcoords="offset points",
                        ha=ha, va="center", fontsize=6.8, color=colour, fontweight="bold")
        ax.set_xscale("log")
        ax.set_xlim(min(values) / 2, max(values) * 3)
        ax.set_ylim(0, 100)
        ax.set_title(title, fontsize=7.5, pad=4)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(length=2, labelsize=6.6, color=RULE)
        ax.tick_params(which="minor", length=1.2, color=RULE)
        ax.yaxis.grid(True, color="#ecebe8", lw=0.5)
        ax.set_axisbelow(True)
    axes[0].set_ylabel("Runs giving the reference structure (%)", fontsize=7)


def effort_legend(ax) -> None:
    from build_paper_figures import INK_3

    handles = [ax.scatter([], [], s=EFFORT_SIZES[e], color=INK_3, edgecolors="white", label=e) for e in EFFORTS]
    ax.legend(handles=handles, title="Reasoning effort", loc="lower right", frameon=False, fontsize=6.4,
              title_fontsize=6.6, labelspacing=0.7, handletextpad=0.4)


def figure_cost(summary: dict[str, dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from build_paper_figures import save, style

    style()
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 3.0), sharey=True)
    draw_tradeoff(axes, summary, "cost")
    for ax in axes:
        ax.set_xlabel("Mean API cost per run (US\\$, log scale)", fontsize=7)
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    effort_legend(axes[1])
    fig.tight_layout()
    save(fig, "fig6_cost_accuracy")


def figure_tokens(summary: dict[str, dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from build_paper_figures import INK, save, style

    style()
    fig, axes = plt.subplots(2, 2, figsize=(7.0, 5.6), sharey=True)
    titles = ("Output tokens per run, including reasoning", "All tokens per run, prompt and output")
    for row, x, title in zip(axes, ("output", "total"), titles):
        draw_tradeoff(row, summary, x)
        for ax in row:
            ax.set_xlabel(f"Mean {title[0].lower() + title[1:]} (log scale)", fontsize=7)
            ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
                lambda v, _: f"{v / 1e6:g}M" if v >= 1e6 else f"{v / 1e3:g}k"))
    for ax, letter in zip(axes[:, 0], "ab"):
        ax.text(-0.16, 1.04, letter, transform=ax.transAxes, fontsize=8, fontweight="bold", color=INK)
    effort_legend(axes[0, 1])
    fig.tight_layout()
    save(fig, "figS_tokens_accuracy")


# ---------------------------------------------------------------------------
# Ablations of GPT-6.1 Sol at low effort (Table 2, Figure 7)
# ---------------------------------------------------------------------------
MAIN_CONDITIONS = ("elucidate", "elucidate_formula", "check_published", "check_proposed", "compare")
# The 2x2 design over CSP5 and the 2D correlations, all GPT-6.1 Sol at low effort.
ARMS_2X2 = (("full", "gpt61-sol-low", "All tools"), ("no2d", "gpt61-sol-low-no2d", "No 2D NMR"),
            ("nocsp5", "gpt61-sol-low-nocsp5", "No CSP5"),
            ("neither", "gpt61-sol-low-nocsp5-no2d", "No CSP5, no 2D NMR"))
# Single ablations compared with their unablated setup over common tasks:
# name -> (unablated setup, ablated setup); values are written as abl/<name>/...
PAIRED = {"notools-low": ("gpt61-sol-low", "gpt61-sol-low-notools"),
          "notools-high": ("gpt61-sol", "gpt61-sol-notools"),
          "notools-opus-low": ("claude-opus-low", "claude-opus-low-notools"),
          "nocsp5-high": ("gpt61-sol", "gpt61-sol-nocsp5"),
          "no2d-high": ("gpt61-sol", "gpt61-sol-no2d"),
          "neither-high": ("gpt61-sol", "gpt61-sol-nocsp5-no2d"),
          "noisy": ("gpt61-sol-low", "gpt61-sol-low-noisy"),
          "verynoisy": ("gpt61-sol-low", "gpt61-sol-low-verynoisy"),
          # Single nucleus, against both nuclei, all without CSP5 or 2D data.
          "13c": ("gpt61-sol-low-nocsp5-no2d", "gpt61-sol-low-nocsp5-13c"),
          "1h": ("gpt61-sol-low-nocsp5-no2d", "gpt61-sol-low-nocsp5-1h")}
# Proposed structures reported earlier as known compounds (literature search, Results),
# including two identified after the experiments, oxychelirubine (16) and the
# proposal for 19, both reported only as synthetic compounds.
KNOWN_COMPOUNDS = {1, 3, 4, 6, 7, 11, 15, 16, 18, 19, 26, 32}
# For elucidation, reference structures are known compounds, new structures (the other
# strong-tier proposals) or published structures retained (retained tier).
SUBSETS = {
    "all": ("All conditions", lambda r: True),
    "elucidation": ("Elucidation", lambda r: r["condition"].startswith("elucidate")),
    "known": ("Elucidation, known compounds", lambda r: r["condition"].startswith("elucidate")
              and int(r["compound"]) in KNOWN_COMPOUNDS),
    "novel": ("Elucidation, new structures", lambda r: r["condition"].startswith("elucidate")
              and r["evidence_tier"] == "Strong" and int(r["compound"]) not in KNOWN_COMPOUNDS),
    "retained": ("Elucidation, published structures retained", lambda r: r["condition"].startswith("elucidate")
                 and r["evidence_tier"] == "Retained"),
    "candidates": ("Checking and comparison", lambda r: not r["condition"].startswith("elucidate")),
}


def two_d_decisive() -> set[int]:
    """Compounds whose recorded reason for reassessment rests on 2D correlations."""
    with COMPOUNDS.open(newline="") as handle:
        return {int(r["compound"]) for r in csv.DictReader(handle)
                if re.search(r"HMBC|COSY|HSQC|correlat", r["recorded_reason"])}


def load_graded(path: Path) -> list[dict]:
    return load(path)


def matched(rows: list[dict], setups: list[str], keep) -> dict[str, dict[tuple, dict]]:
    """Runs of each setup on the reference cases, restricted to tasks (condition,
    case, replicate) that every setup has run."""
    by = {s: {(r["condition"], r["case_id"], r["replicate"]): r for r in rows
              if r["setup"] == s and r["condition"] in MAIN_CONDITIONS
              and r["evidence_tier"] in REFERENCE_TIERS and keep(r)} for s in setups}
    common = set.intersection(*(set(v) for v in by.values())) if by else set()
    return {s: {k: v[k] for k in common} for s, v in by.items()}


def paired_difference(a: dict, b: dict, reps: int = BOOTSTRAP) -> tuple[float, float, float]:
    """Accuracy of a minus b over the same tasks, with a bootstrap interval over cases."""
    keys = sorted(a)
    by_case = defaultdict(list)
    for k in keys:
        by_case[k[1]].append(k)
    cases = sorted(by_case)
    diff = lambda ks: (sum(map(correct, (a[k] for k in ks))) - sum(map(correct, (b[k] for k in ks)))) / len(ks)
    rng = random.Random(SEED)
    values = sorted(diff([k for c in (rng.choice(cases) for _ in cases) for k in by_case[c]]) for _ in range(reps))
    return diff(keys), values[int(0.025 * reps)], values[int(0.975 * reps) - 1]


def signed(x: float) -> str:
    """Percentage points with a typeset minus sign."""
    text = f"{100 * x:+.0f}"
    if text in ("+0", "-0"):
        return "0"
    return text.replace("-", "$-$")


def ablations(rows: list[dict]) -> tuple[dict[str, str], dict]:
    out: dict[str, str] = {}
    figure_data: dict = {}
    pct = lambda x: f"{100 * x:.0f}\\%"
    decisive = two_d_decisive()
    subsets = dict(SUBSETS)
    subsets["novel2d"] = ("Elucidation, new structures, reason rests on 2D data",
                          lambda r: SUBSETS["novel"][1](r) and int(r["compound"]) in decisive)
    setups = [s for _, s, _ in ARMS_2X2]
    if not all(any(r["setup"] == s for r in rows) for s in setups):
        return out, figure_data
    for name, (_, keep) in subsets.items():
        runs = matched(rows, setups, keep)
        n = len(runs[setups[0]])
        if not n:
            continue
        out[f"abl/{name}/runs"] = str(n)
        out[f"abl/{name}/cases"] = str(len({k[1] for k in runs[setups[0]]}))
        if name == "novel2d":
            nums = sorted({int(r["compound"]) for r in runs[setups[0]].values()})
            out["abl/novel2d/list"] = ", ".join(f"\\textbf{{{c}}}" for c in nums[:-1]) + f" and \\textbf{{{nums[-1]}}}"
        figure_data[name] = {}
        for arm, setup, _ in ARMS_2X2:
            value, k, _ = rate(list(runs[setup].values()), correct)
            low, high = bootstrap(list(runs[setup].values()), lambda s: rate(s, correct)[0], reps=500)
            out[f"abl/{name}/{arm}"] = pct(value)
            out[f"abl/{name}/{arm}/count"] = f"{k} of {n}"
            figure_data[name][arm] = (value, low, high, n)
            if arm != "full":
                d, lo, hi = paired_difference(runs[setup], runs[setups[0]])
                out[f"abl/{name}/{arm}/diff"] = signed(d)
                out[f"abl/{name}/{arm}/diff/ci"] = f"{signed(lo)} to {signed(hi)}"
    for label, (base, ablated) in PAIRED.items():
        if not any(r["setup"] == ablated for r in rows):
            continue
        for name, (_, keep) in subsets.items():
            runs = matched(rows, [base, ablated], keep)
            if not runs[base]:
                continue
            key = f"abl/{label}/{name}"
            out[key + "/full"] = pct(rate(list(runs[base].values()), correct)[0])
            out[key] = pct(rate(list(runs[ablated].values()), correct)[0])
            out[key + "/runs"] = str(len(runs[base]))
            d, lo, hi = paired_difference(runs[ablated], runs[base])
            out[key + "/diff"] = signed(d)
            out[key + "/diff/ci"] = f"{signed(lo)} to {signed(hi)}"
    # Knowledge check: no NMR data, only the citation and the published structure,
    # at low effort (gpt61-sol-low-notools) and high effort (gpt61-sol-notools).
    for effort, setup in (("low", "gpt61-sol-low-notools"), ("high", "gpt61-sol-notools")):
        recall = [r for r in rows if r["condition"] == "recall" and r["setup"] == setup]
        if not recall:
            continue
        key = "recall" if effort == "low" else "recall-high"
        strong = [r for r in recall if r["evidence_tier"] == "Strong"]
        hit = [r for r in strong if at_least(r["vs_proposed"], "connectivity")]
        out[f"{key}/runs"] = str(len(recall))
        out[f"{key}/strong/proposed"] = f"{len(hit)} of {len(strong)}"
        out[f"{key}/strong/proposed/compounds"] = str(len({r["compound"] for r in hit}))
        out[f"{key}/strong/compounds"] = str(len({r["compound"] for r in strong}))
        out[f"{key}/strong/published"] = f"{sum(at_least(r['vs_published'], 'connectivity') for r in strong)} of {len(strong)}"
        out[f"{key}/proposed/list"] = ", ".join(f"\\textbf{{{c}}}" for c in sorted({int(r['compound']) for r in hit}))
        out[f"{key}/other/proposed"] = str(sum(at_least(r["vs_proposed"], "connectivity") for r in recall
                                               if r["evidence_tier"] != "Strong"))
    # Four candidates (published, proposed, two decoys), with and without CSP5,
    # against the two-candidate comparison of the same setups.
    for arm, setup in (("csp5", "gpt61-sol-low"), ("nocsp5", "gpt61-sol-low-nocsp5")):
        four = [r for r in rows if r["setup"] == setup and r["condition"] == "compare4"
                and r["evidence_tier"] in REFERENCE_TIERS]
        two = [r for r in rows if r["setup"] == setup and r["condition"] == "compare"
               and r["evidence_tier"] in REFERENCE_TIERS]
        if four:
            out[f"c4/{arm}/correct"] = pct(rate(four, correct)[0])
            low, high = bootstrap(four, lambda s: rate(s, correct)[0])
            out[f"c4/{arm}/correct/ci"] = f"{100 * low:.0f}--{100 * high:.0f}\\%"
            out[f"c4/{arm}/decoy"] = f"{sum(r['chosen'] == 'decoy' for r in four)} of {len(four)}"
            out[f"c4/{arm}/runs"] = str(len(four))
        if two:
            out[f"c2/{arm}/correct"] = pct(rate(two, correct)[0])

    # Paired difference in the four-candidate arm (with minus without CSP5),
    # resampling cases; rows of both arms share case_id.
    four_all = [r for r in rows if r["condition"] == "compare4" and r["evidence_tier"] in REFERENCE_TIERS
                and r["setup"] in ("gpt61-sol-low", "gpt61-sol-low-nocsp5")]
    if four_all:
        def four_diff(sample):
            arms = [[r for r in sample if r["setup"] == s] for s in ("gpt61-sol-low", "gpt61-sol-low-nocsp5")]
            return rate(arms[0], correct)[0] - rate(arms[1], correct)[0] if all(arms) else float("nan")
        low, high = bootstrap(four_all, four_diff)
        out["c4/diff"] = signed(four_diff(four_all))
        out["c4/diff/ci"] = f"{signed(low)} to {signed(high)}"
        # The same difference as an ablation (without minus with CSP5), for the table.
        out["c4/nocsp5/diff"] = signed(-four_diff(four_all))
        out["c4/nocsp5/diff/ci"] = f"{signed(-high)} to {signed(-low)}"
        out["c4/cases"] = str(len({r["case_id"] for r in four_all}))
        out["c4/replicates"] = str(len(four_all) // 2 // len({r["case_id"] for r in four_all}))

    for prefix, variant, name in (("auth", "gpt61-sol-low-authority", "authority"),
                                  ("prime", "gpt61-sol-low-primed", "primed")):
        framed_values(out, rows, prefix, variant, name, pct)
    return out, figure_data


def framed_values(out, rows, prefix, variant, name, pct) -> None:
    """Keep rates and discrimination in the checking conditions for a reworded
    variant of the checking prompt, against the neutral wording."""
    framed = [r for r in rows if r["setup"] == variant]
    if framed:
        kept = lambda r: r["kept_candidate"] == "True"
        for label, setup in (("neutral", "gpt61-sol-low"), (name, variant)):
            for arm in ("check_proposed", "check_published"):
                for tier in ("Strong", "all"):
                    subset = [r for r in rows if r["setup"] == setup and r["condition"] == arm
                              and (tier == "all" or r["evidence_tier"] == tier)
                              and any(f["case_id"] == r["case_id"] and f["replicate"] == r["replicate"]
                                      and f["condition"] == arm for f in framed)]
                    if subset:
                        out[f"{prefix}/{label}/{arm}/{tier.lower()}"] = pct(rate(subset, kept)[0])
            both = [r for r in rows if r["setup"] == setup and r["condition"].startswith("check_")
                    and r["evidence_tier"] == "Strong"]
            if both:
                def discrimination(sample):
                    k = lambda a: rate([r for r in sample if r["condition"] == a], kept)[0]
                    return k("check_proposed") - k("check_published")
                low, high = bootstrap(both, discrimination)
                out[f"{prefix}/{label}/discrimination"] = signed(discrimination(both))
                out[f"{prefix}/{label}/discrimination/ci"] = f"{signed(low)} to {signed(high)}"


def _formula_counts(formula: str) -> dict[str, int]:
    return {el: int(n or 1) for el, n in re.findall(r"([A-Z][a-z]?)(\d*)", formula)}


def _tex_formula(formula: str) -> str:
    return re.sub(r"(\d+)", r"$_{\1}$", formula)


def formula_changes(key: dict, changed: set) -> dict[str, str]:
    """How each proposal changes the molecular formula of the published structure.
    Writes the SI table and returns counts by kind of change."""
    rows, kinds = [], defaultdict(list)
    for case_id in changed:
        entry = key[case_id]
        p, q = _formula_counts(entry["published_formula"]), _formula_counts(entry["proposed_formula"])
        d = {el: q.get(el, 0) - p.get(el, 0) for el in set(p) | set(q) if q.get(el, 0) != p.get(el, 0)}
        compound = int(entry["compound"])
        if set(d) == {"H", "O"} and d["H"] == 2 * d["O"] and abs(d["O"]) == 1:
            kinds["water"].append(compound)
        if set(d) == {"O"}:
            kinds["oxygen"].append(compound)
        if "C" in d:
            kinds["carbon"].append(compound)
        if "N" in d:
            kinds["nitrogen"].append(compound)
        order = sorted(d, key=lambda el: ("CHNO".index(el) if el in "CHNO" else 9, el))
        text = ", ".join(f"{'+' if d[el] > 0 else '$-$'}{abs(d[el])}~{el}" for el in order)
        rows.append((compound, entry["evidence_tier"], entry["published_formula"], entry["proposed_formula"], text))
    lines = ["% Generated by analysis/build_results.py; do not edit.",
             "\\begin{tabular}{@{}rllll@{}}", "\\toprule",
             "Compound & Tier & Published formula & Our formula & Change \\\\", "\\midrule"]
    for compound, tier, pf, qf, text in sorted(rows):
        lines.append(f"\\textbf{{{compound}}} & {tier} & {_tex_formula(pf)} & {_tex_formula(qf)} & {text} \\\\")
    lines += ["\\bottomrule", "\\end{tabular}", ""]
    FORMULA_TABLE.write_text("\n".join(lines))
    out = {"formula/changed/count": str(len(rows))}
    for kind, compounds in kinds.items():
        # Counts in words, so that "two cases (7 and 29)" is not read as compound 2.
        words = "zero one two three four five six seven eight nine ten eleven twelve".split()
        n = len(compounds)
        out[f"formula/{kind}/count"] = words[n] if n < len(words) else str(n)
        bold = [f"\\textbf{{{c}}}" for c in sorted(compounds)]
        out[f"formula/{kind}/list"] = (", ".join(bold[:-1]) + " and " + bold[-1]) if len(bold) > 1 else ", ".join(bold)
    return out


def write_ablation_table(values: dict[str, str]) -> None:
    """Accuracy in each arm, with the paired difference from the all-tools arm and
    its 95% interval in a smaller row underneath."""
    rows_spec = [("all", "All conditions"), ("elucidation", "Elucidation"),
                 ("known", "\\quad known compounds"), ("novel", "\\quad new structures"),
                 ("novel2d", "\\quad new, 2D reason"), ("retained", "\\quad retained"),
                 ("candidates", "Checking, comparison")]
    pp = lambda x: x.replace("\\%", "")
    diff = lambda key: (f"{values[key]} ({values[key + '/ci'].replace(' to ', ', ')})" if key in values else "")
    lines = ["% Generated by analysis/build_results.py; do not edit.",
             "{\\footnotesize\\setlength{\\tabcolsep}{3.4pt}",
             "\\begin{tabular}{@{}lrcccccc@{}}", "\\toprule",
             " & & \\multicolumn{5}{c}{Runs giving the reference structure (\\%)} \\\\",
             "\\cmidrule(l){3-7}",
             r" & Runs & All tools & No 2D & No CSP5 & \shortstack{No CSP5\\or 2D} & \shortstack{No chemistry\\tools} \\",
             "\\midrule"]
    for key, label in rows_spec:
        if f"abl/{key}/runs" not in values:
            continue
        cells = [pp(values.get(f"abl/{key}/{arm}", "--")) for arm, _, _ in ARMS_2X2]
        for label_ in ("notools-low",):
            other = values.get(f"abl/{label_}/{key}")
            cells.append(f"{pp(other)} ({pp(values[f'abl/{label_}/{key}/full'])})" if other else "--")
        lines.append(f"{label} & {values[f'abl/{key}/runs']} & " + " & ".join(cells) + " \\\\")
        diffs = [diff(f"abl/{key}/{arm}/diff") for arm, _, _ in ARMS_2X2[1:]] + [
            diff(f"abl/{label_}/{key}/diff") for label_ in ("notools-low",)]
        lines.append("\\multicolumn{3}{@{}l}{} & " + " & ".join(f"{{\\scriptsize {d}}}" for d in diffs)
                     + " \\\\[2pt]")
    if "c4/csp5/correct" in values:
        lines += ["\\addlinespace",
                  f"Four candidates & {int(values['c4/csp5/runs'])} & {pp(values['c4/csp5/correct'])} & -- & "
                  f"{pp(values['c4/nocsp5/correct'])} & -- & -- \\\\",
                  f"\\multicolumn{{3}}{{@{{}}l}}{{}} & & {{\\scriptsize {diff('c4/nocsp5/diff')}}} & & \\\\"]
    lines += ["\\bottomrule", "\\end{tabular}}"]
    ABLATION_TABLE.write_text("\n".join(lines) + "\n")


def figure_ablations(data: dict) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    from matplotlib.ticker import PercentFormatter

    from build_paper_figures import BLUE_DARK, BLUE_LIGHT, BLUE_MID, GREY, INK_2, save, style

    style()
    groups = [g for g in ("known", "novel", "retained", "candidates") if g in data]
    titles = {"known": "Elucidation,\nknown compounds", "novel": "Elucidation,\nnew structures",
              "retained": "Elucidation,\npublished, retained", "candidates": "Checking and\ncomparison"}
    colours = dict(zip([a for a, _, _ in ARMS_2X2], (BLUE_DARK, BLUE_MID, BLUE_LIGHT, GREY)))
    fig, ax = plt.subplots(figsize=(6.2, 2.5))
    width = 0.19
    for i, group in enumerate(groups):
        for j, (arm, _, _) in enumerate(ARMS_2X2):
            value, low, high, n = data[group][arm]
            x = i + (j - 1.5) * (width + 0.02)
            ax.bar(x, value, width=width, color=colours[arm], edgecolor="white", lw=0.8)
            ax.plot([x, x], [low, high], color=INK_2, lw=0.7)
        ax.text(i, -0.17, f"{data[group]['full'][3]} runs", ha="center", fontsize=6, color=INK_2,
                transform=ax.get_xaxis_transform())
    ax.set_xticks(range(len(groups)), [titles[g] for g in groups], fontsize=6.8)
    ax.set_ylim(0, 1)
    ax.yaxis.set_major_formatter(PercentFormatter(1.0))
    ax.set_ylabel("Runs giving the reference structure (%)", fontsize=6.8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(length=0, labelsize=6.6)
    ax.yaxis.grid(True, color="#ecebe8", lw=0.5)
    ax.set_axisbelow(True)
    ax.legend(handles=[Patch(color=colours[a], label=l) for a, _, l in ARMS_2X2], frameon=False, fontsize=6.4,
              loc="upper left", bbox_to_anchor=(1.0, 1.0))
    fig.subplots_adjust(left=0.1, right=0.74, top=0.95, bottom=0.24)
    save(fig, "figS_ablations")


def write_per_case(rows: list[dict]) -> None:
    """Per-case counts: runs agreeing with our proposed structure (elucidation),
    keeping A (checking) or choosing our proposed structure (comparison)."""
    conditions = ("elucidate", "elucidate_formula", "check_proposed", "check_published", "compare")
    heads = ("E", "E+F", "Ap", "Ab", "C")
    setups = [s for s in SETUPS if select(rows, s)]

    def cell(subset, condition):
        if not subset:
            return "--"
        if condition.startswith("elucidate"):
            k = sum(at_least(r["vs_proposed"], "connectivity") for r in subset)
        elif condition.startswith("check"):
            k = sum(r["kept_candidate"] == "True" for r in subset)
        else:
            k = sum(r["chosen"] == "proposed" for r in subset)
        return f"{k}/{len(subset)}"

    spec = "ll" + "|".join(["c" * len(conditions)] * len(setups))
    lines = ["% Generated by analysis/build_results.py; do not edit.",
             "\\begingroup\\tiny\\setlength{\\tabcolsep}{1.6pt}",
             f"\\begin{{longtable}}{{{spec}}}",
             "\\caption{Results for each compound: number of runs, out of the replicates, agreeing with our "
             "proposed structure in elucidation without (E) and with (E+F) the formula (connectivity level), "
             "keeping candidate A when it is our proposed (Ap) or published (Ab) structure, and choosing our "
             "proposed structure in comparison (C).}\\label{tab:results-per-case}\\\\"]
    # The labelled caption goes in the first head only; later pages repeat the
    # header under an unlabelled caption, so the label is defined once.
    header = ["\\toprule",
              " & & " + " & ".join(f"\\multicolumn{{{len(conditions)}}}{{c}}{{{SETUP_LABELS[s]}}}" for s in setups) + " \\\\",
              "No. & Tier & " + " & ".join(heads * len(setups)) + " \\\\",
              "\\midrule"]
    lines += header + ["\\endfirsthead", "\\caption[]{Results for each compound (continued).}\\\\"] + header + [
             "\\endhead",
             "\\bottomrule\\endfoot"]
    cases = sorted({(TIERS.index(r["evidence_tier"]), int(r["compound"])) for r in rows})
    for tier_index, compound in cases:
        cells = [cell([r for r in rows if r["setup"] == s and r["condition"] == c and int(r["compound"]) == compound], c)
                 for s in setups for c in conditions]
        lines.append(f"\\textbf{{{compound}}} & {TIERS[tier_index]} & " + " & ".join(cells) + " \\\\")
    lines += ["\\end{longtable}", "\\endgroup"]
    PER_CASE.write_text("\n".join(lines) + "\n")


PRATORIMINE = "LAKWSSVAGFQTAY"  # InChIKey connectivity block of pratorimine
AMABILOID = "case24"  # compound 5, amabiloid A


def pratorimine_values(rows: list[dict], everything: list[dict]) -> dict[str, str]:
    """How often runs on amabiloid A (5) gave pratorimine, found after the experiments.

    rows are the main-analysis runs; everything is every graded run, including
    the further setups and the ablations.
    """
    out = {}

    def is_pratorimine(r):
        return r["answer_inchikey"].split("-")[0] == PRATORIMINE

    def count(subset):
        return f"{sum(map(is_pratorimine, subset))} of {len(subset)}"

    on5 = [r for r in rows if r["case_id"] == AMABILOID and r["status"] in COUNTED]
    for setup in SETUPS:
        mine = [r for r in on5 if r["setup"] == setup]
        for condition in ("elucidate", "elucidate_formula"):
            out[f"pratorimine/{setup}/{condition}"] = count([r for r in mine if r["condition"] == condition])
        # The published and proposed structures of 5 are identical, so both checking arms check it.
        out[f"pratorimine/{setup}/check"] = count([r for r in mine if r["condition"].startswith("check")])
        # Retained-tier rejections of the published structure, and how many were 5 replaced by pratorimine.
        rejected = [r for r in select(rows, setup, "check_published", "Retained")
                    if r["status"] in COUNTED and r["kept_candidate"] != "True"]
        out[f"pratorimine/{setup}/retained-rejections"] = (
            f"{sum(1 for r in rejected if r['case_id'] == AMABILOID and is_pratorimine(r))} of {len(rejected)}")
    every5 = [r for r in everything if r["case_id"] == AMABILOID and r["status"] in COUNTED]
    out["pratorimine/all/elucidate"] = count([r for r in every5 if r["condition"].startswith("elucidate")])
    checks = [r for r in every5 if r["condition"].startswith("check")]
    out["pratorimine/all/check"] = count(checks)
    out["pratorimine/all/check/kept"] = f"{sum(r['kept_candidate'] == 'True' for r in checks)} of {len(checks)}"
    out["pratorimine/all/setups"] = str(len({r["setup"] for r in every5 if is_pratorimine(r)}))
    # Knowledge check (no NMR data), by setup.
    for setup in sorted({r["setup"] for r in every5 if r["condition"] == "recall"}):
        out[f"pratorimine/recall/{setup}"] = count([r for r in every5
                                                    if r["condition"] == "recall" and r["setup"] == setup])
    return out


# ---------------------------------------------------------------------------
# PRISM, a learned spectrum-to-structure model, as a baseline without an agent
# ---------------------------------------------------------------------------
PRISM_DIR = DATA / "prism" / "results"
PRISM_TABLE = TABLES / "prism_per_case.tex"
# The setup of the ablations whose inputs match PRISM's: no 2D correlations, no CSP5.
PRISM_MATCHED_SETUP = "gpt61-sol-low-nocsp5-no2d"


def _prism_grades(name: str) -> dict[str, dict]:
    path = PRISM_DIR / f"{name}_grades.csv"
    if not path.exists():
        return {}
    with path.open(newline="") as handle:
        return {row["case_id"]: row for row in csv.DictReader(handle)}


def prism_values(graded: list[dict]) -> dict[str, str]:
    """PRISM's candidates for each case, graded against the proposed and published
    structures (formula-re-ranked list of ten, connectivity level)."""
    main, web = _prism_grades("local_candidates"), _prism_grades("web_candidates")
    oracle, unformula = _prism_grades("local_proposed_formula"), _prism_grades("local_noformula")
    if not main:
        return {}
    out: dict[str, str] = {}
    hit = ("exact", "connectivity")
    of = lambda k, n: f"{k} of {n}"
    top1 = lambda rows, which="proposed": sum(r[f"top1_vs_{which}"] in hit for r in rows)
    top10 = lambda rows, which="proposed": sum(bool(r[f"rank_{which}"]) for r in rows)
    key = read_key()
    groups = {"all": lambda c: True, "strong": lambda c: key[c]["evidence_tier"] == "Strong",
              "strong/sameformula": lambda c: key[c]["evidence_tier"] == "Strong"
              and key[c]["published_formula"] == key[c]["proposed_formula"],
              "strong/upto29": lambda c: key[c]["evidence_tier"] == "Strong" and key[c]["compound"] <= 28}
    for label, grades in (("prism", main), ("prism/web", web), ("prism/oracle", oracle),
                          ("prism/noformula", unformula)):
        if not grades:
            continue
        for group, keep in groups.items():
            rows = [r for c, r in grades.items() if keep(c)]
            out[f"{label}/{group}/cases"] = str(len(rows))
            out[f"{label}/{group}/top1"] = of(top1(rows), len(rows))
            out[f"{label}/{group}/top10"] = of(top10(rows), len(rows))
            out[f"{label}/{group}/published/top1"] = of(top1(rows, "published"), len(rows))
            out[f"{label}/{group}/published/top10"] = of(top10(rows, "published"), len(rows))
        out[f"{label}/formula/top1"] = of(sum(r["top1_formula_match"] == "1" for r in grades.values()), len(grades))
    found = lambda which: ", ".join(f"\\textbf{{{c}}}" for c in sorted(
        key[cid]["compound"] for cid, r in main.items() if r[f"rank_{which}"]))
    out["prism/proposed/list"], out["prism/published/list"] = found("proposed"), found("published")
    # The 2x2 ablation arm with PRISM's inputs (no 2D, no CSP5), on the strong-tier
    # compounds; the first two replicates only, as in the main runs, not the extra ones.
    matched = [r for r in graded if r["setup"] == PRISM_MATCHED_SETUP and r["condition"] == "elucidate_formula"
               and r["evidence_tier"] == "Strong" and int(r["replicate"]) <= 2]
    if matched:
        k = sum(at_least(r["vs_proposed"], "connectivity") for r in matched)
        out["prism/matched/agent"] = f"{100 * k / len(matched):.0f}\\%"
        out["prism/matched/agent/count"] = of(k, len(matched))
    overlap_path = PRISM_DIR / "overlap.json"
    if overlap_path.exists():
        overlap = json.loads(overlap_path.read_text())
        # The merged corpus is the union of the train, validation and test splits.
        spectra = overlap["rows_searched"]["df_C_H_merged_NMR_unique"]
        out["prism/overlap/rows"] = f"{spectra / 1e6:.1f}~million"
        out["prism/overlap/journal"] = str(overlap["natural_product_research_rows"])
        for which in ("published", "proposed"):
            compounds = sorted({int(h["compound"]) for h in overlap["hits"] if h["structure"] == which})
            out[f"prism/overlap/{which}/count"] = str(len(compounds))
            out[f"prism/overlap/{which}/list"] = ", ".join(f"\\textbf{{{c}}}" for c in compounds)
            out[f"prism/overlap/{which}/found"] = str(sum(bool(main[cid]["rank_" + which])
                                                         for cid in key if key[cid]["compound"] in compounds))
            if oracle:
                first = sorted(key[cid]["compound"] for cid in key if key[cid]["compound"] in compounds
                               and oracle[cid][f"top1_vs_{which}"] in hit)
                out[f"prism/overlap/{which}/oracle/top1"] = str(len(first))
                out[f"prism/overlap/{which}/oracle/top1/list"] = " and ".join(f"\\textbf{{{c}}}" for c in first)
    write_prism_table(key, main, web, oracle)
    return out


def write_prism_table(key: dict, main: dict, web: dict, oracle: dict) -> None:
    """Rank of the proposed and published structures among PRISM's ten candidates, by compound."""
    rank = lambda grades, cid, which: str(grades[cid][f"rank_{which}"] or "--") if cid in grades else ""
    lines = ["% Generated by analysis/build_results.py; do not edit.",
             "{\\footnotesize\\setlength{\\tabcolsep}{5pt}",
             "\\begin{longtable}{@{}llcccccc@{}}",
             "\\caption{PRISM candidates for each compound: rank (1--10, formula-matching candidates first) of "
             "our proposed (P) and the published (B) structures at the connectivity level; -- not among the ten. "
             "Formula: whether our proposal keeps the reported formula. Local: released checkpoint, reported "
             "formula. Web: web demonstration server, reported formula. Our formula: released checkpoint "
             "given the formula of our proposed structure.}\\label{tab:si-prism}\\\\"]
    header = ["\\toprule",
              " & & & \\multicolumn{2}{c}{Local} & \\multicolumn{2}{c}{Web} & Our formula \\\\",
              "No. & Tier & Formula & P & B & P & B & P \\\\",
              "\\midrule"]
    lines += header + ["\\endfirsthead", "\\caption[]{PRISM candidates for each compound (continued).}\\\\"] + header + [
             "\\endhead",
             "\\bottomrule\\endfoot"]
    cases = sorted(key, key=lambda c: (TIERS.index(key[c]["evidence_tier"]), key[c]["compound"]))
    for cid in cases:
        same = "same" if key[cid]["published_formula"] == key[cid]["proposed_formula"] else "changed"
        cells = [rank(main, cid, "proposed"), rank(main, cid, "published"), rank(web, cid, "proposed"),
                 rank(web, cid, "published"), rank(oracle, cid, "proposed")]
        lines.append(f"\\textbf{{{key[cid]['compound']}}} & {key[cid]['evidence_tier']} & {same} & "
                     + " & ".join(cells) + " \\\\")
    lines += ["\\end{longtable}}"]
    PRISM_TABLE.write_text("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    args = parser.parse_args()
    TABLES.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    if not args.results.exists():
        write_numbers({})
        COST_TABLE.write_text("% Generated by analysis/build_results.py; no results yet.\n"
                              "\\noindent\\textcolor{red}{[Cost table: generated when results are available.]}\n")
        PER_CASE.write_text("% Generated by analysis/build_results.py; no results yet.\n"
                            "\\noindent\\textcolor{red}{[Per-case results table: generated when results are available.]}\n")
        print(f"{args.results} not found; wrote empty result files")
        return
    loaded = [r for r in load(args.results) if in_main_analysis(r)]
    rows = [r for r in loaded if r["setup"] in SETUPS]
    replaced = [r for r in loaded if r["setup"] == REPLACED_SETUP]
    all_rows, costs, tokens = load_all(args.results)
    summary = cost_accuracy(all_rows, costs, tokens)
    # Each ablation is compared with its unablated setup over the tasks both completed.
    ablation_values, ablation_figure = ablations(load_graded(args.results))
    replaced_values = {k: v for k, v in compute(replaced, (REPLACED_SETUP,)).items()
                       if k.startswith(REPLACED_SETUP + "/")}
    # GPT-6.1 Sol on compounds 1-28 only, to compare with GPT-6 Sol on the same cases.
    same_cases = [r for r in rows if r["setup"] == "gpt61-sol" and int(r["compound"]) <= 28]
    replaced_values.update({"gpt61-sol-same-cases/" + k.split("/", 1)[1]: v
                            for k, v in compute(same_cases, ("gpt61-sol",)).items()
                            if k.startswith("gpt61-sol/")})
    sol_same_cases = cost_accuracy([r for r in all_rows if r["setup"] == "gpt61-sol"
                               and int(r["compound"]) <= 28], costs, tokens).get("gpt61-sol")
    # Sensitivity: accuracy with compound 5 (amabiloid A), whose published (reference) structure
    # is almost certainly wrong, left out.
    shifts = []
    for setup in summary:
        kept = [r for r in all_rows if r["setup"] == setup and r["evidence_tier"] in REFERENCE_TIERS
                and int(r["compound"]) != 5]
        if kept:
            acc = rate(kept, correct)[0]
            replaced_values[f"cost/{setup}/accuracy-without-amabiloid"] = f"{100 * acc:.0f}\\%"
            shifts.append(100 * (acc - summary[setup]["accuracy"]))
    if shifts:
        replaced_values["without-amabiloid/max-shift"] = f"{max(shifts):.0f}"
        replaced_values["without-amabiloid/min-shift"] = f"{min(shifts):.0f}".replace("-", "$-$")
    if sol_same_cases:
        replaced_values["cost/gpt61-sol-same-cases/accuracy"] = f"{100 * sol_same_cases['accuracy']:.0f}\\%"
        replaced_values["cost/gpt61-sol-same-cases/mean"] = money(sol_same_cases["cost"])
    write_numbers({**compute(rows), **replaced_values, **cost_numbers(summary), **ablation_values,
                   **pratorimine_values(rows, load_graded(args.results)), **run_records(),
                   **prism_values(load_graded(args.results))})
    if ablation_values:
        write_ablation_table(ablation_values)
    if ablation_figure:
        figure_ablations(ablation_figure)
    write_per_case(rows)
    figures(rows)
    if summary:
        write_cost_table(summary)
        write_token_table(summary)
        figure_cost(summary)
        figure_tokens(summary)
    print(f"Wrote {NUMBERS.relative_to(ROOT)} and figures from {len(rows)} runs (timeouts count as no answer)")


if __name__ == "__main__":
    main()
