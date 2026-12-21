"""The case files, read from ``../data/cases`` relative to the harness root.

- ``public/<case_id>.json``: the NMR data an agent may see.
- ``key.json``: everything used for grading (compound numbers, published and
  proposed structures, evidence tiers). The key is never copied into a run.
- ``citations.json``: the source paper of each case, shown only in the
  knowledge check (``recall``).
- ``decoys.json``: decoy structures for the four-candidate comparison
  (``compare4``; see ``scripts/build_decoys.py``).
"""

from __future__ import annotations

import json
from typing import Any

from . import ROOT

CASES_DIR = ROOT.parent / "data" / "cases"
PUBLIC_DIR = CASES_DIR / "public"
KEY_PATH = CASES_DIR / "key.json"
CITATIONS_PATH = CASES_DIR / "citations.json"
DECOYS_PATH = CASES_DIR / "decoys.json"

# Case identifier of each compound (compound numbers as in the paper). The
# identifiers are assigned in a fixed pseudo-random order so that they do not
# reveal the compound numbering.
CASE_IDS = {
    1: "case16",
    2: "case06",
    3: "case18",
    4: "case03",
    5: "case24",
    6: "case07",
    7: "case22",
    8: "case14",
    9: "case27",
    10: "case04",
    11: "case20",
    12: "case30",
    13: "case23",
    14: "case25",
    15: "case19",
    16: "case29",
    17: "case05",
    18: "case21",
    19: "case09",
    20: "case26",
    21: "case08",
    22: "case28",
    23: "case01",
    24: "case10",
    25: "case13",
    26: "case15",
    27: "case17",
    28: "case12",
    29: "case35",
    30: "case34",
    31: "case32",
    32: "case33",
}


def load_key() -> dict[str, dict[str, Any]]:
    return {item["case_id"]: item for item in json.loads(KEY_PATH.read_text())}


def load_public(case_id: str) -> dict[str, Any]:
    return json.loads((PUBLIC_DIR / f"{case_id}.json").read_text())


def load_citations() -> dict[str, str]:
    return json.loads(CITATIONS_PATH.read_text())


def load_decoys() -> dict[str, list[dict]]:
    return json.loads(DECOYS_PATH.read_text())
