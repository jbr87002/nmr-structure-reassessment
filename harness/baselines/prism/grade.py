"""Grade PRISM candidates against the held-out key with the harness's agreement levels.

For each case the formula-re-ranked list is compared with the published and the
proposed structure (exact / connectivity / scaffold / none). Writes one row per
case beside the candidates file (<name>_grades.csv) and prints a summary.

  uv run python baselines/prism/grade.py ../data/prism/results/local_candidates.csv
"""
import csv, json, pathlib, sys
from collections import defaultdict

from reassess.chem import Identity, agreement

HERE = pathlib.Path(__file__).resolve().parent
CASES = HERE.parents[2] / "data" / "cases"
HIT = ("exact", "connectivity")
FIELDS = ["case_id", "compound", "evidence_tier", "n_candidates", "top1_smiles", "top1_formula_match",
          "top1_vs_proposed", "top1_vs_published", "rank_proposed", "rank_published"]


def grade(path: pathlib.Path) -> list[dict]:
    key = {k["case_id"]: k for k in json.load(open(CASES / "key.json"))}
    by_case = defaultdict(list)
    for row in csv.DictReader(path.open()):
        by_case[row["case_id"]].append(row)
    rows = []
    for cid in sorted(key):
        cands = sorted(by_case[cid], key=lambda c: int(c["rerank"]))
        case = key[cid]
        row = {"case_id": cid, "compound": case["compound"], "evidence_tier": case["evidence_tier"],
               "n_candidates": len(cands), "top1_smiles": cands[0]["smiles"] if cands else "",
               "top1_formula_match": cands[0]["formula_match"] if cands else ""}
        for name in ("proposed", "published"):
            reference = Identity.of(case[f"{name}_smiles"])
            levels = [agreement(Identity.of(c["smiles"]), reference) for c in cands]
            row[f"top1_vs_{name}"] = levels[0] if levels else "none"
            row[f"rank_{name}"] = next((n + 1 for n, level in enumerate(levels) if level in HIT), "")
        rows.append(row)
    return rows


def main():
    path = pathlib.Path(sys.argv[1]).resolve()
    rows = grade(path)
    out = path.with_name(path.stem + "_grades.csv")
    with out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    for label, subset in (("all", rows), ("strong", [r for r in rows if r["evidence_tier"] == "Strong"]),
                          ("retained", [r for r in rows if r["evidence_tier"] == "Retained"])):
        top1 = sum(r["top1_vs_proposed"] in HIT for r in subset)
        top10 = sum(bool(r["rank_proposed"]) for r in subset)
        pub1 = sum(r["top1_vs_published"] in HIT for r in subset)
        pub10 = sum(bool(r["rank_published"]) for r in subset)
        print(f"{label:8s} n={len(subset):2d}  proposed: top1 {top1}, top10 {top10}  "
              f"published: top1 {pub1}, top10 {pub10}")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
