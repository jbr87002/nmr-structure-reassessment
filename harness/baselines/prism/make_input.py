"""Write the cases in PRISM's training-CSV layout (pre-parsed peak lists).

The inputs are those of the elucidate_formula task without the 2D correlations:
1H shift, multiplicity and integration (with J where the curated data give it),
13C shifts, solvent and the reported (published) formula. Spectrometer
frequencies are left blank, which PRISM encodes as unknown. No SMILES is
written, so nothing about the answer reaches the model.

With --formula proposed, the proposed structure's formula is written instead
(a sensitivity check that gives PRISM part of the answer).
"""
import argparse, csv, json, pathlib

HERE = pathlib.Path(__file__).resolve().parent
CASES = HERE.parents[2] / "data" / "cases"
PRISM_DATA = HERE.parents[2] / "data" / "prism"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--formula", choices=("published", "proposed"), default="published")
    args = parser.parse_args()
    OUT = PRISM_DATA / "inputs" / ("input.csv" if args.formula == "published"
                                   else "input_proposed_formula.csv")
    key = {k["case_id"]: k for k in json.load(open(CASES / "key.json"))}
    rows = []
    for cid in sorted(key):
        data = json.load(open(CASES / "public" / f"{cid}.json"))
        h1 = []
        for p in data["h1"]:
            js = p.get("j_hz") or []
            js = js if isinstance(js, list) else [js]
            h1.append((p.get("multiplicity") or "m", [f"{j}Hz" for j in js],
                       p.get("integration") or "1H", p["shift"], p["shift"]))
        c13 = [(p["shift"], None, None) for p in data["c13"]]
        rows.append({"ID": cid, "formula": key[cid][f"{args.formula}_formula"],
                     "NMR_solvent_1H": data["solvent"], "NMR_solvent_13C": data["solvent"],
                     "NMR_processed_1H": repr(h1), "NMR_processed_13C": repr(c13)})
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {OUT}: {len(rows)} cases")


if __name__ == "__main__":
    main()
