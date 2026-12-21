# Instructions

Your job is to work out the structure of an organic compound from its NMR data.
The task is in `task.md`, and the same data are in machine-readable form in
`data.json`. Both are in the current directory.

The data were transcribed from the literature. Signals may be missing,
overlapping or misreported, and exchangeable protons (OH, NH) may not appear.

## Tools

- `python3`, with RDKit, NumPy, SciPy and pandas installed.
- `nmr-score SMILES [SMILES ...]` predicts the 1H and 13C shifts of each
  structure with CSP5 and compares them with the data in `data.json`. It
  predicts all the structures it is given in one batch, so many candidates can
  be scored at once, for example with `nmr-score --file candidates.smi --sort`.
  Run `nmr-score --help` for the options. For a correct structure, CSP5 usually
  gives mean absolute errors of about 1 ppm for 13C and 0.1 ppm for 1H, although
  some compound classes are predicted less well.
- `csp5`, the shift predictor used by `nmr-score`, if you want to call it
  directly. In Python, `csp5.predict_smiles(list_of_smiles, nucleus="13C")`
  (or `nucleus="1H"`) predicts a whole list in one call and returns per-atom
  shifts in `.predictions`; `csp5.match_shifts` pairs predicted with
  experimental shifts; the command-line tool `csp5` accepts `--smiles-file`.
  The source of `csp5` (`python3 -c "import csp5; print(csp5.__file__)"`) and of
  `nmr-score` (`/usr/local/bin/nmr-score`) is readable, and you may reuse or
  adapt it in your own scripts.
- `surge`, which enumerates the constitutional isomers of a molecular formula
  (`surge -help`).

There is no internet access. Use only the data provided and the tools listed
above. You may write scripts and notes in the current directory.

## Answer

When you have finished, write `answer.json` in the current directory:

```json
{
  "smiles": "SMILES of the structure you consider best supported",
  "choice": "see task.md",
  "confidence": 0.0,
  "rationale": "The main evidence for your answer, in a few sentences."
}
```

- `confidence` is your probability, from 0 to 1, that `smiles` is the correct
  structure.
- Specify stereochemistry only where the data support it.
- `task.md` says what to put in `choice`.
