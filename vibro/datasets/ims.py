"""Banc d'essai IMS (NSF I/UCR Center for Intelligent Maintenance Systems, Univ. Cincinnati).

Essais de vie jusqu'a la ruine : quatre roulements Rexnord ZA-2115 sur un arbre
a 2000 tr/min, charge radiale de 6000 lb. Toutes les 10 minutes, un instantane
d'environ 1 s (20 480 points a 20 kHz) par accelerometre.

- Essai 1 : 2156 instantanes, 8 voies (x et y par roulement). En fin d'essai,
  defaut de bague interieure sur le roulement 3 et d'element roulant sur le 4.
- Essai 2 : 984 instantanes, 4 voies. Defaut de bague exterieure sur le roulement 1.
- Essai 3 : 4448 instantanes annonces, 4 voies. Defaut de bague exterieure sur le 3.

Source : NASA Prognostics Data Repository (J. Lee, H. Qiu, G. Yu, J. Lin,
Rexnord Technical Services, IMS, Univ. Cincinnati, 2007, "Bearing Data Set").
Les donnees ne sont pas redistribuees ici : `download()` recupere l'archive.
"""

from __future__ import annotations

import shutil
import subprocess
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

URL = "https://data.nasa.gov/docs/legacy/IMS.zip"
FS = 20_000.0
RPM = 2000.0
BEARING = "Rexnord ZA-2115"


@dataclass(frozen=True)
class ImsTest:
    number: int
    folder: str
    channels: int
    # voie utilisee pour chaque roulement (essai 1 : axe x)
    bearing_channel: dict[int, int]
    failures: dict[int, str] = field(default_factory=dict)


TESTS = {
    1: ImsTest(1, "1st_test", 8, {1: 0, 2: 2, 3: 4, 4: 6}, {3: "BPFI", 4: "BSF"}),
    2: ImsTest(2, "2nd_test", 4, {1: 0, 2: 1, 3: 2, 4: 3}, {1: "BPFO"}),
    3: ImsTest(3, "3rd_test", 4, {1: 0, 2: 1, 3: 2, 4: 3}, {3: "BPFO"}),
}


def timestamp(path: str | Path) -> datetime:
    """Horodatage d'un instantane, lu dans son nom (AAAA.MM.JJ.hh.mm.ss)."""
    return datetime.strptime(Path(path).name, "%Y.%m.%d.%H.%M.%S")


def snapshot_files(root: str | Path, test: int) -> list[Path]:
    """Instantanes d'un essai, tries chronologiquement."""
    folder = Path(root) / TESTS[test].folder
    if not folder.exists():
        # certaines archives imbriquent un dossier supplementaire (ex. 4th_test/txt)
        candidates = [p for p in Path(root).rglob(TESTS[test].folder) if p.is_dir()]
        if not candidates:
            raise FileNotFoundError(
                f"essai {test} introuvable sous {root} : lancer `python scripts/download_data.py --ims`"
            )
        folder = candidates[0]
    files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")]
    return sorted(files, key=timestamp)


def load_snapshot(path: str | Path) -> np.ndarray:
    """Matrice (20480, voies) d'un instantane ASCII."""
    return np.loadtxt(path, dtype=float)


def _extract_rar(archive: Path, dest: Path) -> None:
    """Les essais sont des .rar : bsdtar (Windows 10+, libarchive) ou unrar / 7z."""
    for cmd in (["tar", "-xf", str(archive), "-C", str(dest)],
                ["bsdtar", "-xf", str(archive), "-C", str(dest)],
                ["unrar", "x", "-o+", str(archive), str(dest)],
                ["7z", "x", "-y", f"-o{dest}", str(archive)]):
        if shutil.which(cmd[0]) is None:
            continue
        if subprocess.run(cmd, capture_output=True).returncode == 0:
            return
    raise RuntimeError(f"impossible d'extraire {archive.name} : installer bsdtar, unrar ou 7-Zip")


def download(root: str | Path, tests: tuple[int, ...] = (1, 2), keep_archives: bool = False) -> Path:
    """Telecharge l'archive NASA (1,06 Go) et extrait les essais demandes dans `root`."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    archive = root / "IMS.zip"
    if not archive.exists():
        print(f"telechargement {URL} (1,06 Go)...")
        req = urllib.request.Request(URL, headers={"User-Agent": "vibro-benchmark"})
        with urllib.request.urlopen(req, timeout=600) as resp, open(archive, "wb") as fh:
            shutil.copyfileobj(resp, fh, length=1 << 20)
    with zipfile.ZipFile(archive) as zf:
        for test in tests:
            if (root / TESTS[test].folder).exists():
                continue
            member = f"IMS/{TESTS[test].folder}.rar"
            print(f"extraction de l'essai {test}...")
            zf.extract(member, root)
            _extract_rar(root / member, root)
            if not keep_archives:
                (root / member).unlink()
    return root
