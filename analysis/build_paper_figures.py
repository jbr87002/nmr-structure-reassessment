"""Figure style shared by the results figures, and the study-design figure (Figure 1).

The results figures are drawn by build_results.py from the graded runs. This
script draws Figure 1, which depends only on the design.

Usage (from the repository root):
  uv run --python 3.12 --with matplotlib python analysis/build_paper_figures.py
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "analysis" / "output" / "figures"

# Blue = proposed structure, orange = published structure, grey = neither.
BLUE_DARK = "#1c5cab"
BLUE_MID = "#5598e7"
BLUE_LIGHT = "#9ec5f4"
ORANGE = "#eb6834"
GREY = "#d6d5d0"
INK = "#1f1f1e"
INK_2 = "#52514e"
INK_3 = "#8a8984"
RULE = "#c9c8c3"
PANEL = "#f4f3f0"


def style() -> None:
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "DejaVu Sans"],
        "font.size": 7.5,
        "axes.edgecolor": RULE,
        "axes.labelcolor": INK_2,
        "xtick.color": INK_2,
        "ytick.color": INK_2,
        "text.color": INK,
        "pdf.fonttype": 42,
    })


def save(fig: plt.Figure, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.pdf", bbox_inches="tight", pad_inches=0.02)
    fig.savefig(OUT / f"{name}.png", bbox_inches="tight", pad_inches=0.02, dpi=200)
    plt.close(fig)


def figure_design() -> None:
    fig = plt.figure(figsize=(7.0, 2.4))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 37)
    ax.axis("off")

    # (a) the three steps, as plain text joined by arrows
    ax.text(0.5, 36.2, "a", fontsize=10, fontweight="bold", va="top")
    steps = [("Case series", "32 questioned structures from\nNat. Prod. Res., NMR data\ntranscribed from the spectra"),
             ("Reassessment", "A proposed structure and an\nevidence tier for each,\nfixed before the runs"),
             ("Experiments", "Three main agents and 19 further\nsetups, five conditions,\ntwo replicates")]
    for k, (title, body) in enumerate(steps):
        y = 32.5 - k * 11.5
        ax.text(2.0, y, title, fontsize=7.5, fontweight="bold", va="top")
        ax.text(2.0, y - 2.6, body, fontsize=6.6, va="top", color=INK_2, linespacing=1.3)
        if k < 2:
            ax.annotate("", xy=(4.5, y - 10.6), xytext=(4.5, y - 9.0),
                        arrowprops=dict(arrowstyle="-|>", color=INK_2, lw=0.7, mutation_scale=7))

    # (b) the five conditions, as a ruled table
    ax.text(27.5, 36.2, "b", fontsize=10, fontweight="bold", va="top")
    left, right = 29.0, 98.0
    columns = ("NMR data", "Formula", "Candidate A", "Candidate B")
    x0, dx = 60.0, 11.0
    rows = [
        ("Elucidate", ("yes", "", "", "")),
        ("Elucidate with formula", ("yes", "yes", "", "")),
        ("Check, A = published", ("yes", "", "published", "")),
        ("Check, A = proposed", ("yes", "", "proposed", "")),
        ("Compare", ("yes", "", "one, at random", "the other")),
    ]
    top, head, dy = 33.5, 30.6, 3.9
    ax.plot([left, right], [top, top], color=INK, lw=0.8)
    ax.text(left, head, "Condition", fontsize=6.8, va="center", color=INK_2)
    for j, label in enumerate(columns):
        ax.text(x0 + j * dx, head, label, ha="center", va="center", fontsize=6.8, color=INK_2)
    ax.plot([left, right], [head - 1.9, head - 1.9], color=INK, lw=0.5)
    for i, (label, cells) in enumerate(rows):
        y = head - 1.9 - 2.3 - i * dy
        ax.text(left, y, label, va="center", fontsize=7)
        for j, cell in enumerate(cells):
            if cell == "yes":
                ax.text(x0 + j * dx, y, "\u2713", ha="center", va="center", fontsize=8.5,
                        fontfamily="DejaVu Sans")
            elif cell:
                color = {"published": ORANGE, "proposed": BLUE_DARK}.get(cell, INK)
                ax.text(x0 + j * dx, y, cell, ha="center", va="center", fontsize=6.8, color=color)
            else:
                ax.text(x0 + j * dx, y, "\u2013", ha="center", va="center", fontsize=7, color=INK_3)
    bottom = head - 1.9 - 2.3 - 4 * dy - 2.0
    ax.plot([left, right], [bottom, bottom], color=INK, lw=0.8)
    save(fig, "fig1_study_design")


if __name__ == "__main__":
    style()
    figure_design()
    print(f"Wrote {OUT / 'fig1_study_design.pdf'}")
