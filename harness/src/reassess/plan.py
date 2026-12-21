"""Enumerate the runs of an experiment into a manifest (a CSV file under plans/)."""

from __future__ import annotations

import csv
import hashlib
import random
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import ROOT
from .cases import load_decoys, load_key
from .prompts import MAIN_CONDITIONS, TEMPLATES
from .setups import load_setups

PLAN_DIR = ROOT / "plans"
CONDITIONS = tuple(TEMPLATES)
DEFAULT_CONDITIONS = MAIN_CONDITIONS


@dataclass(frozen=True)
class Run:
    run_id: str
    setup: str
    condition: str
    case_id: str
    replicate: int
    candidate_a: str  # "published", "proposed" or "" (no candidates)
    candidate_b: str


def compare_order(case_id: str, replicate: int) -> tuple[str, str]:
    """Assignment of the two candidates to labels A and B.

    Depends only on the case and replicate, so every setup sees the same order.
    """
    digest = hashlib.sha256(f"{case_id}:{replicate}".encode()).digest()
    return ("published", "proposed") if digest[0] % 2 == 0 else ("proposed", "published")


def compare4_order(case_id: str, replicate: int) -> str:
    """Order of the four candidates in compare4, by case and replicate, as
    comma-separated labels for A, B, C and D (stored in candidate_a)."""
    labels = ["published", "proposed", "decoy1", "decoy2"]
    random.Random(f"compare4:{case_id}:{replicate}").shuffle(labels)
    return ",".join(labels)


def make_runs(setups: list[str], conditions: list[str], replicates: int,
              cases: list[str] | None = None) -> list[Run]:
    """Runs for every case, or for the listed cases only."""
    key = {case_id: case for case_id, case in load_key().items() if cases is None or case_id in cases}
    known = load_setups()
    for name in setups:
        if name not in known:
            raise ValueError(f"Unknown setup {name!r}; known: {', '.join(known)}")
    for condition in conditions:
        if condition not in CONDITIONS:
            raise ValueError(f"Unknown condition {condition!r}; known: {', '.join(CONDITIONS)}")
    decoys = load_decoys() if "compare4" in conditions else {}
    runs = []
    for setup in setups:
        for condition in conditions:
            for case_id, case in sorted(key.items()):
                if condition in ("compare", "compare4") and case["candidates_identical"]:
                    continue
                if condition == "compare4" and case_id not in decoys:
                    continue  # decoys exist only for the cases of the compare4 ablation
                for replicate in range(1, replicates + 1):
                    a, b = "", ""
                    if condition.startswith("check_published") or condition == "recall":
                        a = "published"
                    elif condition == "check_proposed":
                        a = "proposed"
                    elif condition == "compare":
                        a, b = compare_order(case_id, replicate)
                    elif condition == "compare4":
                        a = compare4_order(case_id, replicate)
                    run_id = f"{setup}.{condition}.{case_id}.r{replicate}"
                    runs.append(Run(run_id, setup, condition, case_id, replicate, a, b))
    return runs


def write_plan(path: Path, runs: list[Run]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[f.name for f in fields(Run)])
        writer.writeheader()
        writer.writerows(asdict(run) for run in runs)


def read_plan(path: Path) -> list[Run]:
    with path.open(newline="") as handle:
        return [Run(**{**row, "replicate": int(row["replicate"])}) for row in csv.DictReader(handle)]
