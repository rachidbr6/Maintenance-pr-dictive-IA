"""Télécharge les jeux de données publics et prépare ce dont la console a besoin.

Rien de tout cela n'est versionné : les fichiers arrivent dans le dossier de
données (variable VIBRO_DATA, défaut : ./data).

    python scripts/download_data.py --demo   # signal de démonstration (≈ 1 Mo, généré localement)
    python scripts/download_data.py --cwru   # CWRU : 64 fichiers .mat (≈ 190 Mo)
    python scripts/download_data.py --ims    # NASA IMS, essais 1 et 2 : archive de 1,06 Go,
                                             # ≈ 3 Go extraits, puis calcul des indicateurs
    python scripts/download_data.py --all

Sources et conditions d'utilisation : voir la section « Données » du README.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from vibro.config import DATA
from vibro.datasets import cwru, ims
from vibro.simulate import synth_signal

# Fichier proposé par l'onglet MCP de la console (outil analyze_signal_file).
DEMO = {
    "path": Path("demo") / "bpfo_6205_12k.csv",
    "fault": "bpfo",
    "bearing": "SKF 6205-2RS",
    "rpm": 1797.0,
    "fs": 12_000.0,
    "duration_s": 2.0,
    "seed": 42,
}


def make_demo(root: Path) -> Path:
    """Défaut de bague extérieure simulé sur le roulement CWRU, en m/s²."""
    out = root / DEMO["path"]
    fs = DEMO["fs"]
    signal = synth_signal(fs=fs, duration_s=DEMO["duration_s"], shaft_speed_hz=DEMO["rpm"] / 60,
                          fault=DEMO["fault"], bearing_name=DEMO["bearing"], seed=DEMO["seed"])
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"time": np.arange(len(signal)) / fs, "acceleration": signal}).to_csv(out, index=False)
    return out


def prepare_ims(root: Path, tests: tuple[int, ...], features: bool) -> None:
    ims.download(root, tests=tests)
    if not features:
        return
    script = Path(__file__).with_name("ims_features.py")
    for test in tests:
        target = root / f"features_test{test}.csv"
        if target.exists():
            print(f"essai {test} : indicateurs déjà calculés ({target})")
            continue
        print(f"essai {test} : calcul des indicateurs (quelques minutes)...")
        subprocess.run([sys.executable, str(script), "--test", str(test), "--root", str(root)], check=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(DATA.root), help="dossier de données (défaut : %(default)s)")
    parser.add_argument("--demo", action="store_true", help="générer le signal de démonstration")
    parser.add_argument("--cwru", action="store_true", help="télécharger le banc CWRU")
    parser.add_argument("--ims", action="store_true", help="télécharger les essais de vie NASA IMS 1 et 2")
    parser.add_argument("--all", action="store_true", help="tout ce qui précède")
    parser.add_argument("--no-features", action="store_true", help="IMS : ne pas calculer les indicateurs")
    args = parser.parse_args(argv)

    if not (args.demo or args.cwru or args.ims or args.all):
        parser.error("choisir au moins --demo, --cwru, --ims ou --all")
    if args.demo or args.all:
        print(f"signal de démonstration -> {make_demo(args.root)}")
    if args.cwru or args.all:
        paths = cwru.download(args.root / "cwru")
        print(f"CWRU : {len(paths)} fichiers dans {args.root / 'cwru'}")
    if args.ims or args.all:
        prepare_ims(args.root / "ims", (1, 2), features=not args.no_features)
        print(f"IMS : prêt dans {args.root / 'ims'}")


if __name__ == "__main__":
    main()
