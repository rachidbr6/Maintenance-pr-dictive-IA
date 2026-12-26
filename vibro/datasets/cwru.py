"""Banc d'essai CWRU (Case Western Reserve University Bearing Data Center).

Moteur de 2 ch, roulement cote entrainement SKF 6205-2RS, defauts ponctuels
usines par electro-erosion (0,007 a 0,028 pouce) sur la bague interieure, une
bille ou la bague exterieure, charge de 0 a 3 ch. Donnees a 12 kHz pour les
defauts, 48 kHz pour l'etat de reference (re-echantillonne ici a 12 kHz).

Source : https://engineering.case.edu/bearingdatacenter
Les fichiers ne sont pas redistribues dans ce depot : `download()` les recupere.
"""

from __future__ import annotations

import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from vibro.signal import resample

BASE_URL = "https://engineering.case.edu/sites/default/files/{file_id}.mat"
FS = 12_000.0
BEARING = "SKF 6205-2RS"
NOMINAL_RPM = {0: 1797, 1: 1772, 2: 1750, 3: 1730}
EXPECTED_FAMILY = {"N": None, "IR": "BPFI", "B": "BSF", "OR": "BPFO"}
FAULT_LABELS = {"N": "État de référence", "IR": "Bague intérieure", "B": "Bille", "OR": "Bague extérieure"}


@dataclass(frozen=True)
class CwruRecord:
    file_id: int
    name: str
    fault: str            # N, IR, B, OR
    size_in: float | None  # diametre du defaut (pouce)
    load_hp: int
    position: str | None   # position du defaut de bague exterieure (@6, @3, @12)
    fs_raw: float

    @property
    def expected_family(self) -> str | None:
        return EXPECTED_FAMILY[self.fault]


def _build_catalog() -> list[CwruRecord]:
    records = [CwruRecord(97 + load, f"Normal_{load}", "N", None, load, None, 48_000.0) for load in range(4)]
    table = {
        # (defaut, taille, position): identifiants pour charge 0..3
        ("IR", 0.007, None): (105, 106, 107, 108),
        ("B", 0.007, None): (118, 119, 120, 121),
        ("OR", 0.007, "@6"): (130, 131, 132, 133),
        ("OR", 0.007, "@3"): (144, 145, 146, 147),
        ("OR", 0.007, "@12"): (156, 158, 159, 160),
        ("IR", 0.014, None): (169, 170, 171, 172),
        ("B", 0.014, None): (185, 186, 187, 188),
        ("OR", 0.014, "@6"): (197, 198, 199, 200),
        ("IR", 0.021, None): (209, 210, 211, 212),
        ("B", 0.021, None): (222, 223, 224, 225),
        ("OR", 0.021, "@6"): (234, 235, 236, 237),
        ("OR", 0.021, "@3"): (246, 247, 248, 249),
        ("OR", 0.021, "@12"): (258, 259, 260, 261),
        ("IR", 0.028, None): (3001, 3002, 3003, 3004),
        ("B", 0.028, None): (3005, 3006, 3007, 3008),
    }
    for (fault, size, pos), ids in table.items():
        for load, file_id in enumerate(ids):
            name = f"{fault}{int(round(size * 1000)):03d}{pos or ''}_{load}"
            records.append(CwruRecord(file_id, name, fault, size, load, pos, FS))
    return records


RECORDS = _build_catalog()
BY_ID = {r.file_id: r for r in RECORDS}


def download(root: str | Path, records: list[CwruRecord] = RECORDS, verbose: bool = True) -> list[Path]:
    """Telecharge les fichiers .mat manquants dans `root`."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    paths = []
    for rec in records:
        path = root / f"{rec.file_id}.mat"
        if not path.exists() or path.stat().st_size == 0:
            if verbose:
                print(f"téléchargement {rec.name} ({rec.file_id}.mat)")
            url = BASE_URL.format(file_id=rec.file_id)
            req = urllib.request.Request(url, headers={"User-Agent": "vibro-benchmark"})
            with urllib.request.urlopen(req, timeout=120) as resp, open(path, "wb") as fh:
                fh.write(resp.read())
        paths.append(path)
    return paths


def load(record: CwruRecord, root: str | Path) -> tuple[np.ndarray, float, float]:
    """Charge le signal de l'accelerometre cote entrainement.

    Returns:
        (signal a 12 kHz, fs, vitesse d'arbre en tr/min)
    """
    from scipy.io import loadmat

    mat = loadmat(Path(root) / f"{record.file_id}.mat")
    key = next(k for k in mat if k.endswith("_DE_time"))
    signal = np.asarray(mat[key], dtype=float).ravel()
    rpm_keys = [k for k in mat if k.endswith("RPM")]
    # Les fichiers 0,028 pouce n'embarquent pas la vitesse : valeur nominale du tableau CWRU.
    rpm = float(np.ravel(mat[rpm_keys[0]])[0]) if rpm_keys else float(NOMINAL_RPM[record.load_hp])
    if record.fs_raw != FS:
        signal = resample(signal, record.fs_raw, FS)
    return signal, FS, rpm
