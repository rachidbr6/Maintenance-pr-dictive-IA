"""Validation du diagnostic sur le banc CWRU (64 enregistrements, cote entrainement, 12 kHz).

Chaque enregistrement (~10 s) est diagnostique en entier, puis decoupe en blocs
de 1 s, la duree d'un bloc remonte par la passerelle. Le seuil de diagnostic
est celui calibre sur signaux synthetiques : rien n'est ajuste sur CWRU.

Usage:
    python scripts/download_data.py --cwru
    python scripts/benchmark_cwru.py
"""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from vibro.bearings import CATALOG
from vibro.config import DATA
from vibro.datasets import cwru
from vibro.diagnosis import THRESHOLD_DB, diagnose

CLASSES = ["N", "IR", "B", "OR"]
PREDICTIONS = [None, "BPFI", "BSF", "BPFO"]


def _evaluate(args: tuple[int, str]) -> dict:
    file_id, root = args
    rec = cwru.BY_ID[file_id]
    x, fs, rpm = cwru.load(rec, root)
    bearing = CATALOG[cwru.BEARING]
    fr = rpm / 60

    t0 = time.perf_counter()
    full = diagnose(x, fs, bearing, fr)
    full_ms = (time.perf_counter() - t0) * 1000

    windows = []
    n_win = int(fs)
    for start in range(0, len(x) - n_win + 1, n_win):
        d = diagnose(x[start : start + n_win], fs, bearing, fr)
        windows.append({"fault": d["verdict"]["fault"], "score_db": d["verdict"]["score_db"]})

    return {
        "file_id": rec.file_id, "name": rec.name, "fault": rec.fault, "size_in": rec.size_in,
        "load_hp": rec.load_hp, "position": rec.position, "rpm": rpm,
        "expected": rec.expected_family,
        "predicted": full["verdict"]["fault"], "score_db": full["verdict"]["score_db"],
        "method": full["chosen_method"],
        "family_scores_db": {m: {f: v["score_db"] for f, v in full["methods"][m]["families"].items()}
                             for m in full["methods"]},
        "kurtogram_band_hz": full["methods"]["kurtogram"]["band_hz"],
        "duration_s": len(x) / fs, "full_ms": full_ms,
        "windows": windows,
    }


def _confusion(pairs: list[tuple[str, str | None]]) -> dict:
    matrix = {c: {str(p): 0 for p in PREDICTIONS} for c in CLASSES}
    for true, pred in pairs:
        matrix[true][str(pred)] += 1
    return matrix


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(DATA.root) / "cwru")
    parser.add_argument("--out", type=Path, default=Path("results/cwru_benchmark.json"))
    args = parser.parse_args()

    jobs = [(r.file_id, str(args.root)) for r in cwru.RECORDS]
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(_evaluate, jobs))

    rec_pairs = [(r["fault"], r["predicted"]) for r in rows]
    win_pairs = [(r["fault"], w["fault"]) for r in rows for w in r["windows"]]

    def summary(pairs):
        out = {}
        for c in CLASSES:
            sub = [p for t, p in pairs if t == c]
            expected = cwru.EXPECTED_FAMILY[c]
            out[c] = {
                "n": len(sub),
                "correct": sum(p == expected for p in sub),
                "accuracy": float(np.mean([p == expected for p in sub])) if sub else None,
                "detected": sum(p is not None for p in sub),
            }
        faulty = [(t, p) for t, p in pairs if t != "N"]
        out["faults"] = {
            "n": len(faulty),
            "correct": sum(p == cwru.EXPECTED_FAMILY[t] for t, p in faulty),
            "detected": sum(p is not None for _, p in faulty),
        }
        return out

    result = {
        "dataset": ("CWRU Bearing Data Center, côté entraînement à 12 kHz "
                    "(enregistrements sains rééchantillonnés depuis 48 kHz)"),
        "threshold_db": THRESHOLD_DB,
        "records": summary(rec_pairs),
        "windows_1s": summary(win_pairs),
        "confusion_records": _confusion(rec_pairs),
        "confusion_windows_1s": _confusion(win_pairs),
        "median_ms_full_record": float(np.median([r["full_ms"] for r in rows])),
        "rows": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")

    for scope in ("records", "windows_1s"):
        s = result[scope]
        print(f"\n== {scope}")
        for c in CLASSES:
            print(f"  {c:3s} {s[c]['correct']:4d}/{s[c]['n']:<4d} corrects   (détectés {s[c]['detected']})")
        f = s["faults"]
        print(f"  défauts : {f['correct']}/{f['n']} bien nommés, {f['detected']}/{f['n']} détectés")
    print("\nenregistrements mal classés :")
    for r in rows:
        if r["predicted"] != r["expected"]:
            print(f"  {r['name']:14s} attendu {str(r['expected']):5s} obtenu {str(r['predicted']):5s} "
                  f"({r['score_db']:.1f} dB)")


if __name__ == "__main__":
    main()
