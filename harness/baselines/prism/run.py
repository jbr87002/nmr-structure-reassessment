"""Run the released PRISM spec2mol checkpoint on the cases.

PRISM's own tensor builder and beam search (spect2mol/test.py) are used
unchanged. Two things the released script does not do are added:
  * The reported formula is written into the formula-encoder input. The
    checkpoint has the formula encoder switched on, but the released script fills
    it only from a ground-truth SMILES, which would give the answer away; with no
    SMILES it leaves the formula at the training mean.
  * Beams are re-ranked so that those matching the formula come first, keeping
    beam order otherwise (as test.py --rerank_by_formula).

Output: one row per candidate (case_id, beam_rank, rerank, score, smiles, formula, formula_match).
Run setup.sh first.
"""
import argparse, csv, hashlib, json, os, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
VENDOR = HERE / "vendor"
CHECKPOINT = VENDOR / "zenodo" / "spec2mol_best.pt"
PROCESSED = VENDOR / "processed"
PRISM_DATA = HERE.parents[2] / "data" / "prism"


def formula_counts(formula):
    counts = {}
    for element, n in re.findall(r"([A-Z][a-z]?)(\d*)", formula):
        counts[element] = counts.get(element, 0) + (int(n) if n else 1)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=pathlib.Path, default=PRISM_DATA / "inputs" / "input.csv")
    parser.add_argument("--out", type=pathlib.Path, default=PRISM_DATA / "results" / "local_candidates.csv")
    parser.add_argument("--beam", type=int, default=10)
    parser.add_argument("--freq-h", type=float, default=0.0, help="1H frequency in MHz (0 = unknown)")
    parser.add_argument("--freq-c", type=float, default=0.0, help="13C frequency in MHz (0 = unknown)")
    parser.add_argument("--no-formula", action="store_true",
                        help="leave the formula input at the training mean, as the released script does")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    args.input, args.out = args.input.resolve(), args.out.resolve()

    sys.path.insert(0, str(VENDOR / "PRISM" / "spect2mol"))
    os.chdir(VENDOR / "PRISM" / "spect2mol")
    import torch
    import test as prism_test
    from inference import load_model

    torch.manual_seed(0)
    model, _, cfg = load_model(str(CHECKPOINT), args.device, str(PROCESSED))
    rows = list(csv.DictReader(args.input.open()))
    mols = [{"h_nmr": r["NMR_processed_1H"], "c_nmr": r["NMR_processed_13C"],
             "solvent_h": r["NMR_solvent_1H"], "solvent_c": r["NMR_solvent_13C"],
             "freq_h": args.freq_h, "freq_c": args.freq_c, "smiles": ""} for r in rows]
    batch = prism_test.build_oob_tensors(mols, str(PROCESSED), cfg)

    if not args.no_formula:
        vocab = PROCESSED / "vocab"
        atoms = json.load(open(vocab / "atom_types.json"))["atom_types"]
        stats = json.load(open(vocab / "norm_stats.json"))
        for i, row in enumerate(rows):
            counts = formula_counts(row["formula"])
            assert set(counts) <= set(atoms), counts
            for j, element in enumerate(atoms):
                batch["mol_formula"][i, j] = (counts.get(element, 0) - stats["formula_mean"][j]) / stats["formula_std"][j]

    batch = {k: (v.to(args.device) if isinstance(v, torch.Tensor) else v) for k, v in batch.items()}
    beams = prism_test.generate_all_beams(model, batch, 550, args.beam, use_amp=False, verbose=False)

    out = []
    for row, case_beams in zip(rows, beams):
        cands = []
        for rank, (score, smiles) in enumerate(case_beams, 1):
            _, formula = prism_test.compute_formula_from_smiles(smiles)
            cands.append({"case_id": row["ID"], "beam_rank": rank, "rerank": 0, "score": f"{score:.4f}",
                          "smiles": smiles, "formula": formula, "formula_match": int(formula == row["formula"])})
        for n, cand in enumerate(sorted(cands, key=lambda c: (1 - c["formula_match"], c["beam_rank"])), 1):
            cand["rerank"] = n
        out += cands
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(out[0]))
        writer.writeheader()
        writer.writerows(out)
    md5 = hashlib.md5(CHECKPOINT.read_bytes()).hexdigest()
    print(f"wrote {args.out}: {len(rows)} cases, beam {args.beam}, checkpoint md5 {md5}")


if __name__ == "__main__":
    main()
