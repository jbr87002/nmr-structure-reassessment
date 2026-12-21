#!/usr/bin/env python3
"""Compare predicted and experimental NMR shifts for candidate structures.

Usage:
    nmr-score SMILES [SMILES ...] [--data data.json] [--json] [--detail]
    nmr-score --file candidates.smi [--sort] [--top N]

All structures are predicted in one batch per nucleus, so scoring many
candidates at once is much faster than scoring them one at a time. 13C shifts
are predicted with the base CSP5 model and 1H shifts with the CSP5 model for
the solvent in data.json (the base model if none is available).

Each predicted atom is assigned to an experimental peak so as to minimise the
total absolute error. When a structure has more atoms than there are peaks,
every peak receives at least one atom and the remaining atoms join their
nearest peak, so equivalent or overlapping atoms can share a signal. Proton
peaks count once per proton of their reported integration (a 3H singlet takes
three protons). Protons on O, N and S are not predicted, so exchangeable peaks
are usually left unassigned. With --symmetry, atoms that are equivalent by
graph symmetry are first averaged into one signal each, and proton peaks count
once regardless of integration.

Reported for each structure:
    13C and 1H MAE over the predicted atoms, the numbers of atoms and peaks,
    and the number of experimental peaks left unassigned
    HSQC MAE (13C and 1H) over predicted C-H bonds assigned to HSQC peaks
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem.rdMolDescriptors import CalcMolFormula
from scipy.optimize import linear_sum_assignment

RDLogger.DisableLog("rdApp.*")

PROTON_SOLVENT_MODELS = {
    "cd3od": "cd3od",
    "dmso-d6": "dmso-d6",
    "c5d5n": "pyridine-d5",
    "pyridine-d5": "pyridine-d5",
    "d2o": "d2o",
}


def assign(cost: np.ndarray) -> list[tuple[int, int]]:
    """Assign every row (predicted atom) to a column (experimental peak).

    With no more rows than columns, each row gets a different column and some
    columns may stay unused. With more rows than columns, every column is used
    at least once and the extra rows go to their cheapest column.
    """
    rows, cols = cost.shape
    if rows == 0 or cols == 0:
        return []
    if rows <= cols:
        r, c = linear_sum_assignment(cost)
        return list(zip(r.tolist(), c.tolist()))
    nearest = cost.argmin(axis=1)
    extra = np.repeat(cost.min(axis=1, keepdims=True), rows - cols, axis=1)
    r, c = linear_sum_assignment(np.hstack([cost, extra]))
    return [(i, j if j < cols else int(nearest[i])) for i, j in zip(r.tolist(), c.tolist())]


def proton_slots(peaks: list[dict]) -> tuple[list[float], list[int]]:
    """One slot per proton of each peak's integration (1 if not reported)."""
    shifts, owner = [], []
    for index, peak in enumerate(peaks):
        try:
            count = max(1, int(round(float(str(peak.get("integration") or "1").upper().rstrip("H")))))
        except ValueError:
            count = 1
        shifts += [peak["shift"]] * count
        owner += [index] * count
    return shifts, owner


def symmetry_classes(mol: Chem.Mol, atoms: list[int]) -> list[list[int]]:
    ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False))
    groups: dict[int, list[int]] = {}
    for index in atoms:
        groups.setdefault(ranks[index], []).append(index)
    return list(groups.values())


def predict_batch(smiles: list[str], nucleus: str, solvent: str | None) -> dict[str, dict[int, float]]:
    """Predict shifts for all structures in one CSP5 call; keyed by SMILES."""
    import csp5

    if not smiles:
        return {}
    kwargs = {"nucleus": nucleus}
    if solvent:
        kwargs["solvent"] = solvent
    result = csp5.predict_smiles(list(smiles), **kwargs)
    out: dict[str, dict[int, float]] = {s: {} for s in smiles}
    for row in result.predictions.itertuples():
        out[smiles[int(row.molecule_id)]][int(row.atom_index)] = float(row.shift_ppm)
    return out


def score(smiles: str, data: dict, c_pred: dict[int, float], h_pred: dict[int, float], h_model: str,
          symmetry: bool = False) -> dict:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return {"smiles": smiles, "error": "invalid SMILES"}
    if not c_pred:
        return {"smiles": smiles, "error": "no 13C prediction"}
    mol_h = Chem.AddHs(mol)
    out: dict = {"smiles": smiles, "formula": CalcMolFormula(mol), "h1_model": h_model}

    def groups(atoms: list[int]) -> list[list[int]]:
        return symmetry_classes(mol_h, atoms) if symmetry else [[i] for i in atoms]

    # 13C
    carbons = [a.GetIdx() for a in mol_h.GetAtoms() if a.GetSymbol() == "C" and a.GetIdx() in c_pred]
    c_groups = groups(carbons)
    c_shift = [float(np.mean([c_pred[i] for i in g])) for g in c_groups]
    c_exp = [p["shift"] for p in data.get("c13", [])]
    c_pairs = assign(np.abs(np.subtract.outer(c_shift, c_exp))) if c_exp else []
    c_err = [abs(c_shift[i] - c_exp[j]) for i, j in c_pairs]
    out["c13"] = {
        "mae": round(float(np.mean(c_err)), 2) if c_err else None,
        "predicted": len(c_shift),
        "peaks": len(c_exp),
        "unassigned_peaks": len(c_exp) - len({j for _, j in c_pairs}),
        "pairs": sorted(((round(c_shift[i], 1), c_exp[j]) for i, j in c_pairs), key=lambda p: -p[1]),
    }

    # 1H, protons on carbon only; peaks expanded by integration
    protons = [a.GetIdx() for a in mol_h.GetAtoms()
               if a.GetSymbol() == "H" and a.GetNeighbors()[0].GetSymbol() == "C" and a.GetIdx() in h_pred]
    h_groups = groups(protons)
    h_shift = [float(np.mean([h_pred[i] for i in g])) for g in h_groups]
    h_peaks = data.get("h1", [])
    if symmetry:  # averaged classes are matched to peaks one to one, ignoring integration
        slots, owner = [p["shift"] for p in h_peaks], list(range(len(h_peaks)))
    else:
        slots, owner = proton_slots(h_peaks)
    h_pairs = assign(np.abs(np.subtract.outer(h_shift, slots))) if slots else []
    h_err = [abs(h_shift[i] - slots[j]) for i, j in h_pairs]
    out["h1"] = {
        "mae": round(float(np.mean(h_err)), 3) if h_err else None,
        "predicted": len(h_shift),
        "peaks": len(h_peaks),
        "unassigned_peaks": len(h_peaks) - len({owner[j] for _, j in h_pairs}),
        "pairs": sorted(((round(h_shift[i], 2), slots[j]) for i, j in h_pairs), key=lambda p: -p[1]),
    }

    # HSQC, one point per C-H bond
    hsqc = data.get("hsqc") or []
    points = []
    for group in groups(protons):
        carbon = mol_h.GetAtomWithIdx(group[0]).GetNeighbors()[0].GetIdx()
        points.append((c_pred[carbon], float(np.mean([h_pred[i] for i in group]))))
    if hsqc and points:
        c_range = max(1.0, float(np.ptp([c for _, c in hsqc])))
        h_range = max(0.1, float(np.ptp([h for h, _ in hsqc])))
        cost = np.array([[abs(pc - ec) / c_range + abs(ph - eh) / h_range for eh, ec in hsqc] for pc, ph in points])
        pairs = assign(cost)
        out["hsqc"] = {
            "c_mae": round(float(np.mean([abs(points[i][0] - hsqc[j][1]) for i, j in pairs])), 2),
            "h_mae": round(float(np.mean([abs(points[i][1] - hsqc[j][0]) for i, j in pairs])), 3),
            "predicted": len(points),
            "peaks": len(hsqc),
            "unassigned_peaks": len(hsqc) - len({j for _, j in pairs}),
        }
    return out


def summary(result: dict) -> str:
    if "error" in result:
        return f"{result['smiles']}\n  error: {result['error']}"
    c, h = result["c13"], result["h1"]
    lines = [
        f"{result['smiles']}  ({result['formula']})",
        f"  13C MAE {c['mae']} ppm  atoms/peaks {c['predicted']}/{c['peaks']}, peaks unassigned {c['unassigned_peaks']}",
        f"  1H  MAE {h['mae']} ppm  protons/peaks {h['predicted']}/{h['peaks']}, peaks unassigned {h['unassigned_peaks']}  [{result['h1_model']}]",
    ]
    if "hsqc" in result:
        q = result["hsqc"]
        lines.append(f"  HSQC MAE 13C {q['c_mae']} ppm, 1H {q['h_mae']} ppm  C-H/peaks {q['predicted']}/{q['peaks']}, "
                     f"peaks unassigned {q['unassigned_peaks']}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("smiles", nargs="*")
    parser.add_argument("--file", type=Path, help="text file with one SMILES per line (anything after the SMILES is ignored)")
    parser.add_argument("--data", type=Path, default=Path("data.json"))
    parser.add_argument("--json", action="store_true", help="print full results as JSON")
    parser.add_argument("--detail", action="store_true", help="also list the paired shifts")
    parser.add_argument("--sort", action="store_true", help="order results by 13C MAE")
    parser.add_argument("--top", type=int, help="show only the first N results (after sorting)")
    parser.add_argument("--symmetry", action="store_true",
                        help="average atoms that are equivalent by graph symmetry before assigning")
    args = parser.parse_args()
    smiles = list(args.smiles)
    if args.file:
        smiles += [line.split()[0] for line in args.file.read_text().splitlines() if line.strip() and not line.startswith("#")]
    if not smiles:
        parser.error("give SMILES on the command line or with --file")
    data = json.loads(args.data.read_text())

    valid = list(dict.fromkeys(s for s in smiles if Chem.MolFromSmiles(s) is not None))
    solvent = PROTON_SOLVENT_MODELS.get(str(data.get("solvent", "")).strip().lower())
    h_model = f"solvent:{solvent}" if solvent else "base"
    try:
        c_all = predict_batch(valid, "13C", None)
        h_all = predict_batch(valid, "1H", solvent)
    except Exception as exc:
        print(f"prediction failed: {exc}", file=sys.stderr)
        return 1

    results = []
    for s in smiles:
        try:
            results.append(score(s, data, c_all.get(s, {}), h_all.get(s, {}), h_model, symmetry=args.symmetry))
        except Exception as exc:  # report and continue with the other structures
            results.append({"smiles": s, "error": str(exc)})
    if args.sort:
        results.sort(key=lambda r: r.get("c13", {}).get("mae") if r.get("c13", {}).get("mae") is not None else 1e9)
    if args.top:
        results = results[: args.top]
    if args.json:
        print(json.dumps(results, indent=2))
        return 0
    for result in results:
        print(summary(result))
        if args.detail and "error" not in result:
            print("  13C pairs (predicted, observed):", result["c13"]["pairs"])
            print("  1H pairs (predicted, observed):", result["h1"]["pairs"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
