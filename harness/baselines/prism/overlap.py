"""Do the cases' published or proposed structures, or their journal, occur in PRISM's data?

Searches every row of the released data files (train, val, test and the merged
corpus) by InChIKey connectivity block, after a cheap formula pre-filter, and
counts rows whose source DOI is from Natural Product Research (10.1080/14786419).
Writes ../data/prism/results/overlap.json.

  uv run python baselines/prism/overlap.py
"""
import csv, json, pathlib
from collections import Counter
from multiprocessing import Pool

from rdkit import Chem, RDLogger
from rdkit.Chem import rdMolDescriptors

RDLogger.DisableLog("rdApp.*")
csv.field_size_limit(10**9)
HERE = pathlib.Path(__file__).resolve().parent
CASES = HERE.parents[2] / "data" / "cases"
PRISM_DATA = HERE.parents[2] / "data" / "prism"
DATA = HERE / "vendor" / "zenodo"
SPLITS = ("train", "val", "test", "df_C_H_merged_NMR_unique")
NATURAL_PRODUCT_RESEARCH_PREFIX = "10.1080_14786419"

TARGETS: dict[str, list] = {}
for case in json.load(open(CASES / "key.json")):
    for which in ("published", "proposed"):
        mol = Chem.MolFromSmiles(case[f"{which}_smiles"])
        TARGETS.setdefault(rdMolDescriptors.CalcMolFormula(mol), []).append(
            (case["case_id"], case["compound"], which, Chem.MolToInchiKey(mol)))


def check(item):
    split, smiles, source = item
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    formula = rdMolDescriptors.CalcMolFormula(mol)
    if formula not in TARGETS:
        return None
    inchikey = Chem.MolToInchiKey(mol)
    return [{"split": split, "source": source, "smiles": smiles, "case_id": c, "compound": n,
             "structure": w, "level": "exact" if inchikey == t else "connectivity"}
            for c, n, w, t in TARGETS[formula] if inchikey.split("-")[0] == t.split("-")[0]] or None


def rows():
    for split in SPLITS:
        for row in csv.DictReader(open(DATA / f"{split}.csv")):
            yield split, row["canon_smiles"], row.get("Filename", "")


def main():
    hits = []
    with Pool() as pool:
        for found in pool.imap_unordered(check, rows(), chunksize=2000):
            hits += found or []
    sources = Counter(row.get("Filename", "") for row in csv.DictReader(open(DATA / f"{SPLITS[-1]}.csv")))
    result = {
        "rows_searched": {s: sum(1 for _ in csv.DictReader(open(DATA / f"{s}.csv"))) for s in SPLITS},
        "natural_product_research_rows": sum(n for s, n in sources.items()
                                             if s.startswith(NATURAL_PRODUCT_RESEARCH_PREFIX)),
        "hits": sorted(hits, key=lambda h: (h["compound"], h["split"])),
    }
    (PRISM_DATA / "results" / "overlap.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "hits"}))
    for case in sorted({(h["compound"], h["structure"], h["level"]) for h in hits}):
        print("compound %s: %s structure (%s)" % case)


if __name__ == "__main__":
    main()
