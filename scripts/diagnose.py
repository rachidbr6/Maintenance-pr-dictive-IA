"""Diagnostic vibratoire d'un enregistrement CSV, en ligne de commande.

Même moteur que la console et le serveur MCP (`vibro.diagnosis`) : indicateurs
temporels, zone ISO 20816-3 si l'unité est connue, deux spectres d'enveloppe
(bande choisie par kurtogramme, blanchiment cepstral), verdict par famille de
défaut et rapport d'intervention en Markdown.

Usage :
    python scripts/diagnose.py data/demo/bpfo_6205_12k.csv --fs 12000 --rpm 1797 \
        --bearing "SKF 6205-2RS" --units m/s2
    python scripts/diagnose.py mesure.csv --fs 25600 --speed 24.8 --json > diagnostic.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from vibro.bearings import CATALOG
from vibro.config import ACQUISITION
from vibro.diagnosis import diagnose, report_markdown


def load_signal(path: Path, column: str) -> np.ndarray:
    df = pd.read_csv(path)
    if column not in df.columns:
        raise SystemExit(f"colonne « {column} » absente de {path} (colonnes : {', '.join(df.columns)})")
    signal = df[column].to_numpy(dtype=float)
    if not np.isfinite(signal).all():
        raise SystemExit(f"{path} contient des valeurs manquantes ou non numériques")
    return signal


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("signal", type=Path, help="CSV contenant une colonne d'accélération")
    parser.add_argument("--column", default="acceleration", help="nom de la colonne (défaut : acceleration)")
    parser.add_argument("--fs", type=float, default=ACQUISITION.sampling_rate_hz,
                        help="fréquence d'échantillonnage en Hz (défaut : %(default).0f)")
    speed = parser.add_mutually_exclusive_group(required=True)
    speed.add_argument("--rpm", type=float, help="vitesse d'arbre en tr/min")
    speed.add_argument("--speed", type=float, help="vitesse d'arbre en Hz")
    parser.add_argument("--bearing", default="SKF 6317", choices=sorted(CATALOG))
    parser.add_argument("--units", choices=["m/s2", "g"], default=None,
                        help="unité de l'accélération ; sans elle, pas de zone ISO 20816-3")
    parser.add_argument("--asset", default=None, help="nom de l'équipement dans le rapport")
    parser.add_argument("--json", action="store_true", help="sortie JSON complète au lieu du rapport")
    parser.add_argument("--out", type=Path, default=None, help="écrire la sortie dans un fichier")
    args = parser.parse_args(argv)

    shaft_hz = args.speed if args.speed is not None else args.rpm / 60.0
    if shaft_hz <= 0 or args.fs <= 0:
        parser.error("la vitesse et la fréquence d'échantillonnage doivent être positives")

    signal = load_signal(args.signal, args.column)
    result = diagnose(signal, args.fs, CATALOG[args.bearing], shaft_hz, units=args.units)
    if args.json:
        text = json.dumps(result, ensure_ascii=False, indent=2)
    else:
        text = report_markdown(result, asset=args.asset or args.signal.stem)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"{result['verdict']['summary']} -> {args.out}")
    else:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        print(text)


if __name__ == "__main__":
    main()
