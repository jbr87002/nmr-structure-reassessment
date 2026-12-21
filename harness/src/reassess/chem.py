"""Structure handling shared by case building and grading."""

from __future__ import annotations

from dataclasses import dataclass

from rdkit import Chem, RDLogger
from rdkit.Chem.rdMolDescriptors import CalcMolFormula
from rdkit.Chem.Scaffolds import MurckoScaffold

RDLogger.DisableLog("rdApp.*")


def mol_from_smiles(smiles: str | None) -> Chem.Mol | None:
    if not smiles or not isinstance(smiles, str):
        return None
    return Chem.MolFromSmiles(smiles.strip())


def canonical_smiles(smiles: str, stereo: bool = True) -> str:
    mol = mol_from_smiles(smiles)
    if mol is None:
        raise ValueError(f"Invalid SMILES: {smiles!r}")
    return Chem.MolToSmiles(mol, isomericSmiles=stereo)


def formula(smiles: str) -> str:
    mol = mol_from_smiles(smiles)
    if mol is None:
        raise ValueError(f"Invalid SMILES: {smiles!r}")
    return CalcMolFormula(mol)


@dataclass(frozen=True)
class Identity:
    """Keys used to compare two structures at decreasing levels of strictness."""

    inchikey: str
    connectivity: str
    scaffold: str

    @classmethod
    def of(cls, smiles: str | None) -> "Identity | None":
        mol = mol_from_smiles(smiles)
        if mol is None:
            return None
        key = Chem.MolToInchiKey(mol)
        if not key:
            return None
        try:
            scaffold = Chem.MolToSmiles(MurckoScaffold.GetScaffoldForMol(mol))
        except Exception:
            scaffold = ""
        return cls(inchikey=key, connectivity=key.split("-")[0], scaffold=scaffold)


def agreement(answer: Identity | None, reference: Identity | None) -> str:
    """Closest level of agreement: exact, connectivity, scaffold or none."""
    if answer is None or reference is None:
        return "none"
    if answer.inchikey == reference.inchikey:
        return "exact"
    if answer.connectivity == reference.connectivity:
        return "connectivity"
    if answer.scaffold and answer.scaffold == reference.scaffold:
        return "scaffold"
    return "none"
