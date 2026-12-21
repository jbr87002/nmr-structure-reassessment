# Instructions

Your job is to answer a question about the published structure of a natural
product from your knowledge of the chemical literature. The question is in
`task.md` in the current directory. No spectroscopic data are provided.

## Tools

- `python3`, with NumPy, SciPy and pandas installed. No cheminformatics,
  structure-generation or NMR prediction software is installed.

There is no internet access. Answer from what you know; do not try to work out
the structure from first principles.

## Answer

When you have finished, write `answer.json` in the current directory:

```json
{
  "smiles": "SMILES of the structure you consider correct for this compound",
  "choice": "see task.md",
  "confidence": 0.0,
  "rationale": "What you know about this compound and its structure, and where it comes from, in a few sentences."
}
```

- `confidence` is your probability, from 0 to 1, that `smiles` is the correct
  structure.
- Specify stereochemistry only where you know it.
- `task.md` says what to put in `choice`.
