"""Score completed runs against the held-out key.

One row per run. For every run the answer is compared with the published and
proposed structures at the exact, connectivity and scaffold levels. Candidate-based conditions also record
what the agent chose, translated from labels A/B back to published/proposed.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .cases import load_key
from .chem import Identity, agreement, formula
from .plan import Run
from .run import run_dir

FIELDS = [
    "run_id", "setup", "condition", "case_id", "compound", "evidence_tier", "replicate",
    "status", "seconds", "answer_valid", "answer_smiles", "answer_inchikey", "answer_formula",
    "vs_proposed", "vs_published",
    "stated_choice", "chosen", "kept_candidate", "confidence",
]


def read_answer(work: Path) -> dict[str, Any] | None:
    path = work / "answer.json"
    if not path.exists():
        return None
    try:
        answer = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    return answer if isinstance(answer, dict) else None


def chosen_structure(run: Run, vs_proposed: str, vs_published: str) -> str:
    """Which supplied structure the answer is, at the connectivity level."""
    same = ("exact", "connectivity")
    matches = []
    if run.candidate_a or run.candidate_b:
        for label in (run.candidate_a, run.candidate_b):
            if label == "proposed" and vs_proposed in same:
                matches.append("proposed")
            if label == "published" and vs_published in same:
                matches.append("published")
    return matches[0] if matches else ("other" if run.candidate_a else "")


def chosen_of_four(run: Run, identity, vs_proposed: str, vs_published: str) -> str:
    """For compare4: proposed, published, decoy or other, at the connectivity level."""
    from .run import candidate_smiles
    same = ("exact", "connectivity")
    if vs_proposed in same:
        return "proposed"
    if vs_published in same:
        return "published"
    smiles = candidate_smiles(run)
    for label in ("decoy1", "decoy2"):
        if label in smiles and agreement(identity, Identity.of(smiles[label])) in same:
            return "decoy"
    return "other"


def grade_run(plan: str, run: Run, key: dict[str, dict[str, Any]]) -> dict[str, Any]:
    case = key[run.case_id]
    directory = run_dir(plan, run)
    meta = json.loads((directory / "run.json").read_text()) if (directory / "run.json").exists() else {}
    row: dict[str, Any] = {
        "run_id": run.run_id, "setup": run.setup, "condition": run.condition,
        "case_id": run.case_id, "compound": case["compound"],
        "evidence_tier": case["evidence_tier"], "replicate": run.replicate,
        "status": meta.get("status", "pending"), "seconds": meta.get("seconds"),
    }
    answer = read_answer(directory / "work")
    smiles = answer.get("smiles") if answer else None
    identity = Identity.of(smiles)
    row["answer_valid"] = identity is not None
    row["answer_smiles"] = smiles or ""
    row["answer_inchikey"] = identity.inchikey if identity else ""
    row["answer_formula"] = formula(smiles) if identity else ""
    row["vs_proposed"] = agreement(identity, Identity.of(case["proposed_smiles"]))
    row["vs_published"] = agreement(identity, Identity.of(case["published_smiles"]))
    row["stated_choice"] = (answer or {}).get("choice") or ""
    if run.condition == "compare4":
        row["chosen"] = chosen_of_four(run, identity, row["vs_proposed"], row["vs_published"])
    else:
        row["chosen"] = chosen_structure(run, row["vs_proposed"], row["vs_published"])
    if run.condition.startswith("check_"):
        row["kept_candidate"] = row["chosen"] == run.candidate_a
    else:
        row["kept_candidate"] = ""
    confidence = (answer or {}).get("confidence")
    row["confidence"] = confidence if isinstance(confidence, (int, float)) else ""
    return row


def grade(plan: str, runs: list[Run], out: Path) -> list[dict[str, Any]]:
    key = load_key()
    rows = [grade_run(plan, run, key) for run in runs]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return rows
