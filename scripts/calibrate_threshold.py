"""Calibre le seuil de diagnostic sur des signaux synthetiques SAINS.

Le seuil (score minimal, en dB, pour nommer un defaut) est fixe de sorte qu'un
bloc sain declenche un faux diagnostic dans ~1 % des cas, toutes methodes et
familles de defaut confondues. Aucune donnee reelle n'intervient : le seuil est
choisi avant de regarder les bancs d'essai, qui servent ensuite de validation.

Usage:
    python scripts/calibrate_threshold.py --n 300
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from vibro.bearings import CATALOG
from vibro.diagnosis import diagnose
from vibro.simulate import healthy_variety

# (roulement, fs, duree du bloc, plage de vitesse d'arbre en Hz)
CONFIGS = [
    ("SKF 6205-2RS", 12_000.0, 1.0, (28.5, 30.0)),
    ("SKF 6205-2RS", 12_000.0, 10.0, (28.5, 30.0)),
    ("Rexnord ZA-2115", 20_000.0, 1.024, (33.0, 33.7)),
    ("SKF 6317", 25_600.0, 1.0, (20.0, 30.0)),
]


def _one(args: tuple[int, int]) -> float:
    config_index, seed = args
    name, fs, duration, (lo, hi) = CONFIGS[config_index]
    rng = np.random.default_rng(10_000 * config_index + seed)
    speed = float(rng.uniform(lo, hi))
    x = healthy_variety(fs, duration, speed, seed=10_000 * config_index + seed)
    # threshold tres haut : on veut le score brut, pas le verdict.
    return diagnose(x, fs, CATALOG[name], speed, threshold_db=1e9)["verdict"]["score_db"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=300, help="signaux par configuration")
    parser.add_argument("--target", type=float, default=0.01, help="taux de faux diagnostic vise")
    parser.add_argument("--out", type=Path, default=Path("results/threshold_calibration.json"))
    args = parser.parse_args()

    jobs = [(c, s) for c in range(len(CONFIGS)) for s in range(args.n)]
    with ProcessPoolExecutor() as pool:
        scores = list(pool.map(_one, jobs, chunksize=8))
    scores = np.array(scores).reshape(len(CONFIGS), args.n)

    per_config = []
    for (name, fs, duration, _), row in zip(CONFIGS, scores, strict=True):
        per_config.append({
            "bearing": name, "fs_hz": fs, "duration_s": duration,
            "p50_db": float(np.percentile(row, 50)), "p99_db": float(np.percentile(row, 99)),
            "max_db": float(row.max()),
        })
        print(f"{name:16s} fs={fs:>7.0f} T={duration:>5.2f}s  mediane {np.median(row):5.2f} dB"
              f"  p99 {np.percentile(row, 99):5.2f} dB  max {row.max():5.2f} dB")

    quantile = float(np.percentile(scores, 100 * (1 - args.target)))
    threshold = float(np.ceil(quantile * 2) / 2)
    print(f"\nquantile {100 * (1 - args.target):.0f} % = {quantile:.2f} dB -> seuil retenu {threshold:.1f} dB")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "n_per_config": args.n, "target_false_alarm": args.target,
        "quantile_db": quantile, "threshold_db": threshold, "configs": per_config,
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
