# PRISM baseline

PRISM (Hoque & Glorius, *Angew. Chem. Int. Ed.* 2026, doi:10.1002/anie.7185622) is a
transformer that generates SMILES from 1H/13C peak lists and a molecular formula. It is
run here on the 32 cases as a non-agent baseline for the elucidate-with-formula task.
Its inputs and outputs are in `../data/prism/` (`inputs/`, `results/`).

## Reproducing

From the harness root:

```bash
baselines/prism/setup.sh                       # PRISM at a fixed commit, weights + data, MD5-checked; env
uv run python baselines/prism/make_input.py    # cases -> ../data/prism/inputs/input.csv
baselines/prism/.venv/bin/python baselines/prism/run.py   # -> ../data/prism/results/local_candidates.csv
uv run python baselines/prism/grade.py ../data/prism/results/local_candidates.csv
uv run python baselines/prism/overlap.py       # training-data overlap -> ../data/prism/results/overlap.json
```

- **Variants:**
  - `run.py --freq-h 400 --freq-c 101`: nominal spectrometer frequencies (`local_freq400.csv`);
  - `run.py --no-formula`: no formula input, as the released script does without a SMILES
    (`local_noformula.csv`);
  - `make_input.py --formula proposed`, then `run.py --input .../input_proposed_formula.csv`:
    the proposed structure's formula instead of the reported one (`local_proposed_formula.csv`).
- **Web demo:** `web_demo.py` posts the cases to prism.uni-muenster.de, and
  `web_demo.py parse` turns the saved pages into `web_candidates.csv`.
- **Not versioned:** `vendor/` (PRISM code, Zenodo files, web pages) and `.venv/`.

## What is run

- **Model:** `spec2mol_best.pt` from Zenodo 10.5281/zenodo.23600371 (MD5
  `85948ce1f8de24b32e2cf59bbf85ffea`). Code: github.com/alhqlearn/PRISM at commit
  `8a00fa9c747d3827d7c78dfc20e9883f4207766c`.
- **Inputs:** the elucidate-with-formula task's inputs without the 2D correlations:
  - 1H shift, multiplicity and integration (J where the curated data give it: 4 peaks);
  - 13C shifts;
  - solvent;
  - the reported formula.

  Spectrometer frequency is left blank (unknown to PRISM). No SMILES is supplied.
- **Model code:** PRISM's tensor builder and beam search are used unchanged, with beam size 10
  and formula-matching candidates moved to the top, as in the paper. Two additions:
  - **The formula is encoded directly.** The checkpoint uses the formula as a model input, but
    the released script takes it only from a ground-truth SMILES.
  - **Shift-region files are placeholders.** Shift regions are off in this checkpoint, but the
    loader requires the files.
- **Grading:** the harness's `agreement()` (exact / connectivity / scaffold), against the
  published and proposed structures.

## Results (connectivity level)

Counts of cases, from `../data/prism/results/*_grades.csv`; the strong tier is as in
`../data/cases/key.json`.

| Candidates | Cases | Proposed, rank 1 | Proposed, top 10 | Published, rank 1 | Published, top 10 |
|---|---|---|---|---|---|
| Local, released checkpoint | 32 | 1 | 2 | 0 | 2 |
| — strong tier | 19 | 0 | 1 | 0 | 0 |
| Local, 400/101 MHz | 32 | 1 | 2 | 0 | 2 |
| Local, no formula input | 32 | 0 | 0 | 0 | 0 |
| Local, proposed structure's formula | 32 | 3 | 5 | 0 | 1 |
| — strong tier | 19 | 2 | 4 | 0 | 0 |
| Web demo (2026-11-08) | 32 | 1 | 3 | 0 | 1 |

- **Reproducible:** local runs are deterministic; repeated runs give byte-identical candidates.
- **Formula:** the top candidate has the reported formula in 31 of 32 cases.
- **Compound 18 (`case21`):** PRISM was run with the formula C15H20O4, calculated from a
  transcription of its published structure that lacked the C-6=C-7 double bond; the
  published structure in the key and the reported formula are C15H18O4. `make_input.py`
  now writes C15H18O4 for this case, so its row differs from `inputs/input.csv`.

## Training-data overlap (`../data/prism/results/overlap.json`)

All 1.2 M spectra of the released data were searched, in the merged corpus and in its train, val and test splits.

- **Published structures:** none of the 32 published structures occur.
- **Source journal:** no rows come from *Natural Product Research*
  (`natural_product_research_rows`).
- **Proposed structures:** three occur, as exact matches from synthesis papers (compounds 4,
  6 and 19). PRISM recovers none of the three with the reported formula. Given the
  proposed formula (`inputs/input_proposed_formula.csv`), it ranks 4 first.
