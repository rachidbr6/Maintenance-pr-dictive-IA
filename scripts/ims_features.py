"""Indicateurs et diagnostic de chaque instantane d'un essai IMS.

Produit une table (un instantane x un roulement par ligne) : indicateurs
temporels, emergences BPFO / BPFI / 2xBSF dans les deux spectres d'enveloppe,
et verdict du diagnostic. C'est la matiere des historiques de la console, de
la detection d'anomalies et du pronostic.

Usage:
    python scripts/ims_features.py --test 2
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from vibro.bearings import CATALOG
from vibro.config import DATA
from vibro.datasets import ims
from vibro.diagnosis import diagnose


def _process(args: tuple[int, int, str]) -> list[dict]:
    test, index, path = args
    x = ims.load_snapshot(path)
    bearing = CATALOG[ims.BEARING]
    fr = ims.RPM / 60
    rows = []
    for bearing_no, channel in ims.TESTS[test].bearing_channel.items():
        d = diagnose(x[:, channel], ims.FS, bearing, fr)
        ind = d["indicators"]
        cpw = d["methods"]["cpw"]["families"]
        kg = d["methods"]["kurtogram"]
        rows.append({
            "test": test,
            "index": index,
            "timestamp": ims.timestamp(path).isoformat(),
            "bearing": bearing_no,
            "rms": ind["rms"],
            "kurtosis": ind["kurtosis"],
            "crest_factor": ind["crest_factor"],
            "peak_to_peak": ind["peak_to_peak"],
            "skewness": ind["skewness"],
            "bpfo_level": cpw["BPFO"]["score_db"],
            "bpfi_level": cpw["BPFI"]["score_db"],
            "bsf_level": cpw["BSF"]["score_db"],
            "kg_bpfo_db": kg["families"]["BPFO"]["score_db"],
            "kg_bpfi_db": kg["families"]["BPFI"]["score_db"],
            "kg_bsf_db": kg["families"]["BSF"]["score_db"],
            "kg_kurtosis": kg["kurtosis"],
            "kg_low_hz": kg["band_hz"][0],
            "kg_high_hz": kg["band_hz"][1],
            "verdict": d["verdict"]["fault"] or "",
            "verdict_score_db": d["verdict"]["score_db"],
        })
    return rows


def compute(test: int, root: Path) -> pd.DataFrame:
    files = ims.snapshot_files(root, test)
    jobs = [(test, i, str(p)) for i, p in enumerate(files)]
    with ProcessPoolExecutor() as pool:
        chunks = list(pool.map(_process, jobs, chunksize=16))
    return pd.DataFrame([row for chunk in chunks for row in chunk])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", type=int, choices=[1, 2, 3], required=True)
    parser.add_argument("--root", type=Path, default=Path(DATA.root) / "ims")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    out = args.out or args.root / f"features_test{args.test}.csv"
    df = compute(args.test, args.root)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"essai {args.test} : {df['index'].nunique()} instantanes x {df['bearing'].nunique()} roulements -> {out}")


if __name__ == "__main__":
    main()
