# Reassessing published natural product structures using language-model agents

Data and code for the paper of the same title. The case series is 32 natural
product structures, published in *Natural Product Research* between 2017 and
2025, whose assignments we questioned. For each, the repository gives the NMR
data transcribed from the spectra, the published structure and our proposed
structure, the evidence tier, calculated shifts, every graded agent run, and the
code that ran the agents, graded them and produced the numbers, tables and
figures of the paper.

Compound numbers (1–32) and structure labels (**1**, **1a**, …) are those of the
paper. Agents saw each compound under a case identifier (`case01`…`case35`)
assigned in a shuffled order, so that the identifiers do not reveal the
numbering; both are given wherever a compound is identified.

## Layout

```
data/
  compounds.csv          the case series: one row per compound
  cases/                 the agents' inputs and the grading key
  structures.csv         structures shown in the SI, with CSP5 and DFT errors
  dft/                   calculated DFT shifts of those structures
  runs.csv               every graded agent run: outcome, dates, tokens and cost
  prism/                 the PRISM baseline: inputs, candidates and grades
harness/                 sandbox, prompts, agent setups, run and grading code
analysis/                code for the numbers, tables and figures of the paper
```

## Data

### `data/compounds.csv`

| Column | Content |
|---|---|
| `compound` | compound number in the paper |
| `case_id` | identifier under which agents saw the compound |
| `evidence_tier` | Strong, Moderate, Unresolved or Retained (fixed before the runs) |
| `reassessment_class` | type of change (constitutional, regiochemistry, formula and constitution, …) |
| `principal_reason` | principal reason for reassessment, as in the SI |
| `recorded_reason` | the reason recorded when the tiers were fixed; the ablation subset "reason rests on 2D data" is defined on it |
| `published_smiles`, `published_formula` | the published structure |
| `proposed_smiles`, `proposed_formula` | our proposed structure; for the retained compounds 10 and 13 the alternative considered, and for 5 the published structure itself |
| `source_report` | the publication reporting the compound |

### `data/cases/`

- `public/<case_id>.json`: the NMR data exactly as given to the agents:
  solvent, ¹H peaks (shift, multiplicity, *J* where reported, integration),
  ¹³C peaks, and HSQC, HMBC and COSY correlations as (δH, δC) or (δH, δH) pairs.
- `key.json`: the grading key (compound number, evidence tier, published and
  proposed structures and formulae). It is never copied into a run.
- `citations.json`: the source report of each case, given to the agent only in
  the knowledge check (`recall`).
- `decoys.json`: the two decoy structures of each case for the four-candidate
  comparison (`compare4`): the two wrong constitutions most often given in the
  elucidation runs made before the four-candidate runs
  (`harness/scripts/build_decoys.py`, which reproduces this file).
- `compound18_original_input.json`: the published structure of compound 18 as
  first transcribed, and the runs that used it (below).

**Compound 18 (`case21`).** Its published structure was first transcribed
without the C-6=C-7 double bond (C15H20O4 instead of C15H18O4). After the
correction, the runs given this structure or its formula were repeated for the
Claude setups and DeepSeek Flash, but not for the GPT setups. The 152 GPT runs
listed in `compound18_original_input.json` therefore used the incorrect
structure or formula, and their `vs_published` and `chosen` values in
`runs.csv` are graded against that structure: to reproduce them, use its
`published_smiles` in place of the one in `key.json`. PRISM was also given the
incorrect formula (`data/prism/inputs/input.csv`). The SI gives the main
results with and without compound 18.

### `data/structures.csv` and `data/dft/`

`structures.csv` lists every structure shown in the per-compound records of the
SI: the published structure (`published`), our proposal(s) (`proposed`,
`alternative_proposal`), pratorimine for compound 5 (`other_candidate`) and
agents' answers discussed there (`agent_answer`, labels (i), (ii), …). For each
it gives the mean absolute errors (ppm) of the CSP5 and DFT shifts against the
reported data. DFT was not run for every structure; those cells are empty.

`dft/shifts.csv` gives the Boltzmann-averaged, TMS-referenced shift of every
carbon and hydrogen of each structure with DFT: `atom_index` is 1-based in
RDKit's atom order for the row's SMILES with explicit hydrogens added
(`Chem.AddHs`), and `n_conformers` the number of conformers averaged.
`dft/tms_reference_shieldings.csv` gives the TMS shieldings in each solvent.

Method: conformers from CREST 3.0.2 (GFN2-xTB, no implicit solvent), kept within
6 kcal mol⁻¹ of the lowest and pruned at 0.5 Å heavy-atom RMSD (at most 20);
optimization and frequencies at PCM-B3LYP-D3/6-311G(d,p) in Gaussian 16; GIAO
shieldings at PCM-ωB97X-D/def2-SVP (¹³C) and PCM-WP04/6-311++G(2d,p) (¹H);
Boltzmann weights from the Gibbs free energies at 298.15 K; δ = σ(TMS, solvent)
− σ, with no empirical scaling. The errors in `structures.csv` match each
reported carbon to a distinct calculated carbon so as to minimize the total
absolute error; calculated proton shifts are first averaged over protons
equivalent by graph symmetry, then matched one to one with the reported peaks,
each pair weighted by the smaller of the two proton counts, excluding protons on
O, N and S. The errors in `structures.csv` can be recomputed from
`dft/shifts.csv` and `cases/public/` to within the rounding of the files.

### `data/runs.csv`

One row per run (12,526 runs):

| Column | Content |
|---|---|
| `run_id` | `<setup>.<condition>.<case_id>.r<replicate>` |
| `setup` | agent setup (model, harness, effort and any ablation; see `harness/config/setups.toml`) |
| `condition` | `elucidate`, `elucidate_formula`, `check_published`, `check_proposed`, `compare`, `compare4` or `recall` |
| `case_id`, `compound`, `evidence_tier`, `replicate` | the task |
| `candidate_a`, `candidate_b` | which structure was shown as A (and B) in the checking and comparison conditions |
| `status` | `completed`, `timeout` (reached the time limit; counted as no answer) or another state (not counted) |
| `started`, `finished` | dates of the run |
| `seconds` | wall-clock duration |
| `answer_valid`, `answer_smiles`, `answer_inchikey`, `answer_formula` | the final structure, parsed with RDKit |
| `vs_proposed`, `vs_published` | agreement of the answer with each structure: `exact` (full InChIKey), `connectivity` (first InChIKey block), `scaffold` (Murcko scaffold) or `none` |
| `stated_choice` | the choice the agent stated, in its own labels |
| `chosen` | the structure the answer is, at the connectivity level: `proposed`, `published`, `decoy` or `other` |
| `kept_candidate` | checking conditions: whether the agent kept the candidate it was shown |
| `confidence` | the agent's stated confidence |
| `model`, `requests`, `input_tokens`, `cached_input_tokens`, `cache_write_tokens`, `output_tokens`, `long_context_requests`, `cost_usd`, `cost_source` | token use and cost at the providers' list prices (`harness/config/prices.toml`), for the setups in the cost comparison; blank for the ablations |

What was run:

| Setups | Conditions | Replicates | Compounds |
|---|---|---|---|
| Claude Opus 5.5, Sonnet 5.5 and Haiku 5.5, GPT-6 Luna and GPT-6.1 Sol at each effort; ablations of GPT-6.1 Sol (low) with one nucleus or noisy data, and of Claude Opus 5.5 (low) without tools | the five main conditions¹ | 1–2 | 1–32 |
| GPT-6 Sol, GPT-6 Astra | the five main conditions | 1–2 | 1–28 |
| DeepSeek Flash (`deepseek-flash`, DeepSeek's API) | the five main conditions | 1–2 | 1–28² |
| DeepSeek Flash (`deepseek-flash-deepinfra`, the same model on DeepInfra) | the five main conditions | 1–2 | 29–32, and 18² |
| GPT-6.1 Sol (high and low effort) with and without CSP5 and 2D data (the 2 × 2 ablation) | the five main conditions; also `elucidate` and `elucidate_formula` | 1–2; 3–6 | 1–32; 5, 9, 10, 13, 16, 19, 21, 25, 28–31 |
| GPT-6.1 Sol (high and low) without tools | the five main conditions and `recall` | 1–2 | 1–32 |
| GPT-6.1 Sol (low), with and without CSP5 | `compare4` | 1–6 | 1–28 except 5 |
| GPT-6.1 Sol (low) with the authority and primed checking prompts | `check_published`, `check_proposed` | 1–2 | 1–32 |

¹ `elucidate`, `elucidate_formula`, `check_published`, `check_proposed` and
`compare`; compound 5, whose published and proposed structures are identical,
has no comparison tasks.
² For compound 18, DeepSeek Flash's `elucidate_formula`, `check_published` and
`compare` runs were made through DeepInfra. The analysis treats the two
DeepSeek Flash setups as one.

The same runs, as the harness's run manifest, are in `harness/plans/study.csv`.

### `data/prism/`

Inputs to PRISM in its own format (`inputs/`), its top-ranked candidates for each
compound (`results/<variant>.csv`) and their grades against the published and
proposed structures (`results/<variant>_grades.csv`), for the local model with
formula re-ranking (`local_candidates`), without the formula (`local_noformula`),
with the proposed structure's formula (`local_proposed_formula`), with nominal
spectrometer frequencies of 400/101 MHz (`local_freq400`), and from the web
demonstration (`web_candidates`).
`results/overlap.json` lists published and proposed structures found in PRISM's
training data. The scripts are in `harness/baselines/prism/`.

## Agent runs and DFT output files (Zenodo)

The complete output of every run and the Gaussian output files are too large for
this repository and are archived with it on Zenodo
([doi:10.5281/zenodo.25495917](https://doi.org/10.5281/zenodo.25495917)):

- `agent_runs/<setup>.tar.zst`, one archive per setup: every graded run, as
  `<setup>/<run_id>/`, with
  - `prompt.md`: the prompt the agent received;
  - `transcript.jsonl`: the harness's event stream (runs continued after an
    earlier, shorter time limit have one `transcript.partN.jsonl` per earlier
    session);
  - `harness/`: the harness's own session records (Claude Code project files or
    Codex rollouts), likewise `harness.partN/`;
  - `stderr.log` and `run.json` (setup, image digest, timings and status);
  - `work/`: the agent's task directory: its inputs (`task.md`, `data.json`,
    `AGENTS.md`, `CLAUDE.md`), its answer (`answer.json`) and every file it
    wrote, including the structure enumerations some agents generated.
- `dft_logs.tar.zst`: the Gaussian output files behind `data/dft/` (see
  `dft_logs/README.md` inside the archive).

Unpack with `tar --zstd -xf <file>` (or `zstd -dc <file> | tar -xf -`).

## Reproducing the results

The numbers, tables and figures of the Results and the SI are computed from
`data/` alone:

```bash
uv run --python 3.12 --with matplotlib python analysis/build_results.py
uv run --python 3.12 --with matplotlib python analysis/build_paper_figures.py
```

This writes `analysis/output/tables/results_numbers.tex` (every value quoted in
the text, as LaTeX macros), the results tables and the figures to
`analysis/output/`. Rates are pooled over replicates, and intervals are 95%
percentile bootstrap intervals from resampling compounds.

## Running the agents

`harness/` contains the sandbox image definitions, the prompts, the agent
setups and the `reassess` command-line tool that plans, runs, grades and costs
the experiments; see `harness/README.md`.

## Licence

Code and data are released under the MIT licence (`LICENSE`).
