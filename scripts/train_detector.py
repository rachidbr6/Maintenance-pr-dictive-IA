"""Entraîne le détecteur d'anomalies d'un équipement, pour le collecteur MQTT.

Le collecteur (`python -m vibro.ingestion.collector models/K201.joblib`) score
chaque fenêtre de features reçue. Il lui faut un modèle appris sur la machine
en bon état, une machine = un modèle :

- en exploitation, un export CSV des features des premières semaines, validées
  saines par le service maintenance (`--from-csv`) ;
- pour la démonstration, des fenêtres saines simulées (comportement par défaut),
  suivies d'un contrôle sur des fenêtres saines et défectueuses jamais vues.

    python scripts/train_detector.py --asset K201 --speed 24.8 --bearing "SKF 6317"
    python scripts/train_detector.py --asset K201 --from-csv export_k201.csv
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from vibro.anomaly import AnomalyDetector
from vibro.bearings import CATALOG
from vibro.config import ACQUISITION
from vibro.signal import FEATURE_NAMES, extract_features
from vibro.simulate import synth_signal


def simulated_windows(n: int, *, bearing: str, speed_hz: float, fault: str | None = None,
                      fs: float = ACQUISITION.sampling_rate_hz, seed: int = 0) -> pd.DataFrame:
    """Features de n fenêtres simulées (une seconde chacune par défaut)."""
    rows = []
    for i in range(n):
        x = synth_signal(fs=fs, duration_s=ACQUISITION.window_seconds, shaft_speed_hz=speed_hz,
                         fault=fault, bearing_name=bearing, seed=seed + i)
        rows.append(extract_features(x, fs, CATALOG[bearing], speed_hz))
    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--asset", default="K201", help="identifiant de l'équipement")
    parser.add_argument("--bearing", default="SKF 6317", choices=sorted(CATALOG))
    parser.add_argument("--speed", type=float, default=24.8, help="vitesse d'arbre en Hz")
    parser.add_argument("--windows", type=int, default=200, help="fenêtres saines simulées")
    parser.add_argument("--from-csv", type=Path, default=None, help="baseline réelle (une ligne par fenêtre)")
    parser.add_argument("--out", type=Path, default=None, help="défaut : models/<asset>.joblib")
    args = parser.parse_args(argv)

    if args.from_csv:
        baseline = pd.read_csv(args.from_csv)
        source = f"{len(baseline)} fenêtres de {args.from_csv}"
    else:
        baseline = simulated_windows(args.windows, bearing=args.bearing, speed_hz=args.speed)
        source = f"{len(baseline)} fenêtres saines simulées"

    detector = AnomalyDetector(features=list(FEATURE_NAMES)).fit(baseline)
    out = args.out or Path("models") / f"{args.asset}.joblib"
    detector.save(out)
    print(f"{args.asset} : modèle appris sur {source}, seuil {detector.threshold:.4f} -> {out}")

    if not args.from_csv:
        healthy = detector.score(simulated_windows(20, bearing=args.bearing, speed_hz=args.speed, seed=10_000))
        faulty = detector.score(simulated_windows(20, bearing=args.bearing, speed_hz=args.speed, fault="bpfo",
                                                  seed=20_000))
        print(f"contrôle : {int(healthy['is_anomaly'].sum())}/20 fenêtres saines signalées, "
              f"{int(faulty['is_anomaly'].sum())}/20 fenêtres BPFO signalées")


if __name__ == "__main__":
    main()
