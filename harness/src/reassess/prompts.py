"""Render the task text an agent receives."""

from __future__ import annotations

import random
from typing import Any

from . import ROOT

PROMPT_DIR = ROOT / "prompts"

TEMPLATES = {
    "elucidate": "task_elucidate.md",
    "elucidate_formula": "task_elucidate_formula.md",
    "check_published": "task_check.md",
    "check_proposed": "task_check.md",
    "compare": "task_compare.md",
    # Knowledge check: the citation and the published structure, no NMR data.
    "recall": "task_recall.md",
    # Four candidates: published, proposed and two decoys (decoys.json).
    "compare4": "task_compare4.md",
}
# Conditions of the main experiment; plans include these unless told otherwise.
MAIN_CONDITIONS = ("elucidate", "elucidate_formula", "check_published", "check_proposed", "compare")


def instructions(name: str = "instructions.md") -> str:
    return (PROMPT_DIR / name).read_text()


def _num(value: float) -> str:
    """Shift as transcribed, keeping at least one decimal place (74.0, not 74)."""
    return str(float(value))


def _proton(peak: dict[str, Any]) -> str:
    details = []
    if peak.get("multiplicity"):
        details.append(str(peak["multiplicity"]))
    j = peak.get("j_hz")
    if j:
        values = j if isinstance(j, list) else [j]
        details.append("J = " + ", ".join(_num(float(v)) for v in values) + " Hz")
    if peak.get("integration"):
        details.append(str(peak["integration"]))
    text = _num(peak["shift"])
    return f"{text} ({', '.join(details)})" if details else text


def _pairs(pairs: list[list[float]]) -> str:
    return ", ".join(f"({_num(a)}, {_num(b)})" for a, b in pairs)


def nmr_block(data: dict[str, Any]) -> str:
    """The NMR data as text."""
    lines = [f"Solvent: {data['solvent']}", ""]
    if "h1" in data:
        lines += ["1H NMR (δ in ppm; multiplicity, J, integration):", "; ".join(_proton(p) for p in data["h1"]), ""]
    if "c13" in data:
        lines += ["13C NMR (δ in ppm):", ", ".join(_num(p["shift"]) for p in data["c13"]) or "not given", ""]
    for key, title in [("hsqc", "HSQC (δH, δC)"), ("hmbc", "HMBC (δH, δC)"), ("cosy", "COSY (δH, δH)")]:
        if data.get(key):
            lines += [f"{title}:", _pairs(data[key]), ""]
    notes = [f"1H {_num(p['shift'])}: {p['note']}" for p in data.get("h1", []) if p.get("note")]
    notes += [f"13C {_num(p['shift'])}: {p['note']}" for p in data.get("c13", []) if p.get("note")]
    if notes:
        lines += ["Notes on the data:"] + [f"- {n}" for n in notes] + [""]
    return "\n".join(lines).rstrip() + "\n"


def one_dimensional(data: dict[str, Any]) -> dict[str, Any]:
    """The NMR data without the 2D correlations (HSQC, HMBC, COSY)."""
    return {k: v for k, v in data.items() if k not in ("hsqc", "hmbc", "cosy")}


def carbon_only(data: dict[str, Any]) -> dict[str, Any]:
    """13C data only: no 1H data and no 2D correlations."""
    return {k: v for k, v in one_dimensional(data).items() if k != "h1"}


def proton_only(data: dict[str, Any]) -> dict[str, Any]:
    """1H data only: no 13C data and no 2D correlations."""
    return {k: v for k, v in one_dimensional(data).items() if k != "c13"}


def noisy(data: dict[str, Any], seed: str, carbon_sd: float = 0.4, proton_sd: float = 0.03,
          drop_fraction: float | None = None, drop_2d: float = 0.0) -> dict[str, Any]:
    """The data with transcription-like errors, fixed by the seed: each distinct
    13C shift moved by Gaussian noise (sd 0.4 ppm, to 0.1 ppm) and each distinct
    1H shift by sd 0.03 ppm (to 0.01 ppm), consistently in the 1D and 2D lists,
    and one 13C and one 1H peak dropped from the 1D lists.

    With drop_fraction, that fraction of each 1D list is dropped instead (at
    least two peaks), and with drop_2d, that fraction of each 2D list."""
    rng = random.Random(f"noise:{seed}" if drop_fraction is None else f"noise:{seed}:{carbon_sd}:{proton_sd}")
    carbons = sorted({p["shift"] for p in data["c13"]} | {c for _, c in data.get("hsqc") or []}
                     | {c for _, c in data.get("hmbc") or []})
    protons = sorted({p["shift"] for p in data["h1"]} | {h for h, _ in data.get("hsqc") or []}
                     | {h for h, _ in data.get("hmbc") or []} | {x for pair in data.get("cosy") or [] for x in pair})
    c = {x: round(x + rng.gauss(0, carbon_sd), 1) for x in carbons}
    h = {x: round(x + rng.gauss(0, proton_sd), 2) for x in protons}
    out = dict(data)
    out["c13"] = [{**p, "shift": c[p["shift"]]} for p in data["c13"]]
    out["h1"] = [{**p, "shift": h[p["shift"]]} for p in data["h1"]]
    for key, (fa, fb) in (("hsqc", (h, c)), ("hmbc", (h, c)), ("cosy", (h, h))):
        if data.get(key):
            out[key] = [[fa[a], fb[b]] for a, b in data[key]]
    for nucleus in ("c13", "h1"):
        if drop_fraction is None:
            if len(out[nucleus]) > 3:
                del out[nucleus][rng.randrange(len(out[nucleus]))]
        else:
            n = min(len(out[nucleus]) - 2, max(2, round(drop_fraction * len(out[nucleus]))))
            for i in sorted(rng.sample(range(len(out[nucleus])), max(n, 0)), reverse=True):
                del out[nucleus][i]
    for key in ("hsqc", "hmbc", "cosy"):
        if drop_2d and out.get(key):
            n = round(drop_2d * len(out[key]))
            for i in sorted(rng.sample(range(len(out[key])), n), reverse=True):
                del out[key][i]
    return out


def render_task(condition: str, data: dict[str, Any], *, formula: str | None = None,
                smiles_a: str | None = None, smiles_b: str | None = None, citation: str | None = None,
                template_name: str | None = None, smiles_c: str | None = None,
                smiles_d: str | None = None) -> str:
    template = (PROMPT_DIR / (template_name or TEMPLATES[condition])).read_text()
    fields = {"nmr_block": nmr_block(data).rstrip(), "formula": formula,
              "smiles_a": smiles_a, "smiles_b": smiles_b, "citation": citation,
              "smiles_c": smiles_c, "smiles_d": smiles_d}
    needed = {name for name in fields if "{" + name + "}" in template}
    missing = [name for name in needed if fields[name] is None]
    if missing:
        raise ValueError(f"{condition}: missing {', '.join(sorted(missing))}")
    return template.format(**{name: fields[name] for name in needed}).rstrip() + "\n"
