"""Choose two decoy structures per case for the four-candidate comparison.

A decoy is a wrong answer that agents actually gave when elucidating the case:
a valid structure whose constitution matches neither the published nor the
proposed structure. For each case the two most frequent such constitutions
(over the graded elucidation runs of all setups in the results directory) are
taken, because frequent answers are by construction plausible to the agents.
Ties are broken by the number of setups that gave the constitution, then by
SMILES.

The decoys used in the study (data/cases/decoys.json) were chosen from the
elucidation runs made before the four-candidate comparison, listed in
scripts/decoy_runs.txt in the order they were read (the default). This gives the same decoy structures; the
run and setup counts stored with them can differ slightly, because some of those
runs were later repeated. --all uses every elucidation run in data/runs.csv.

Usage: uv run python scripts/build_decoys.py [--all] [--out FILE]
"""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from reassess.chem import canonical_smiles

ROOT = Path(__file__).resolve().parents[1]
SAME = ("exact", "connectivity")

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--runs", type=Path, default=ROOT.parent / "data" / "runs.csv", help="graded runs")
parser.add_argument("--out", type=Path, default=ROOT / "runs" / "decoys.json")
parser.add_argument("--all", action="store_true", help="use every elucidation run, not only decoy_runs.txt")
args = parser.parse_args()

counts = defaultdict(lambda: defaultdict(lambda: {"runs": 0, "setups": set(), "smiles": None}))
with args.runs.open(newline="") as handle:
    runs = {row["run_id"]: row for row in csv.DictReader(handle)}
# The first SMILES seen for a constitution is the one stored, so the order matters.
order = list(runs) if args.all else (ROOT / "scripts" / "decoy_runs.txt").read_text().split()
for row in (runs[run_id] for run_id in order):
    if not row["condition"].startswith("elucidate") or row["answer_valid"] != "True":
        continue
    if row["vs_published"] in SAME or row["vs_proposed"] in SAME:
        continue  # not wrong: one of the candidates
    entry = counts[row["case_id"]][row["answer_inchikey"].split("-")[0]]
    entry["runs"] += 1
    entry["setups"].add(row["setup"])
    entry["smiles"] = entry["smiles"] or canonical_smiles(row["answer_smiles"])

decoys = {}
for case_id, options in sorted(counts.items()):
    ranked = sorted(options.values(), key=lambda e: (-e["runs"], -len(e["setups"]), e["smiles"]))
    decoys[case_id] = [{"smiles": e["smiles"], "runs": e["runs"], "setups": len(e["setups"])} for e in ranked[:2]]
args.out.parent.mkdir(parents=True, exist_ok=True)
args.out.write_text(json.dumps(decoys, indent=2) + "\n")
print(f"{len(decoys)} cases written to {args.out}; with fewer than two decoys: "
      f"{[c for c, d in decoys.items() if len(d) < 2]}")
