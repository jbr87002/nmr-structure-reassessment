# Instructions

Your job is to work out the structure of an organic compound from its NMR data.
The task is in `task.md`, and the same data are in machine-readable form in
`data.json`. Both are in the current directory.

The data were transcribed from the literature. Signals may be missing,
overlapping or misreported, and exchangeable protons (OH, NH) may not appear.

## Tools

- `python3`, with RDKit, NumPy, SciPy and pandas installed.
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
