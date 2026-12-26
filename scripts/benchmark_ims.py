"""Validation de la surveillance sur les essais de vie IMS (essais 1 et 2).

Pour chaque roulement : premiere alarme (niveau 1), premier diagnostic confirme
(niveau 2) et famille nommee, stades de degradation, avance sur la fin d'essai ;
pour les roulements restes sains : alarmes et diagnostics a tort.

Inclut l'experience de pronostic qui justifie de ne PAS afficher de duree de
vie en heures : projections exponentielles faites a intervalles reguliers
avant le franchissement du seuil de danger, comparees a la realite.

Usage:
    python scripts/ims_features.py --test 2 && python scripts/ims_features.py --test 1
    python scripts/benchmark_ims.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from vibro import fleet
from vibro.rul import estimate_rul

FINAL_HOURS = 24.0  # fenetre de fin d'essai ou la ruine d'un palier contamine ses voisins


def _hours_before_end(df, ts) -> float | None:
    if ts is None:
        return None
    return float((df["timestamp"].iloc[-1] - ts).total_seconds() / 3600)


def assess(asset_id: str) -> dict:
    asset = fleet.get_asset(asset_id)
    df = fleet.history(asset_id)
    end_h = float(df["hours"].iloc[-1])
    alarm = df[df["alarm"]]
    diag = df[df["diagnosis"] != ""]
    first_alarm = alarm["timestamp"].iloc[0] if len(alarm) else None
    first_diag = diag.iloc[0] if len(diag) else None
    early = df[df["hours"] < end_h - FINAL_HOURS]
    onsets = early["alarm"] & ~early["alarm"].shift(1, fill_value=False)
    stages = {}
    for s in range(1, 5):
        rows = df[df["stage"] >= s]
        stages[str(s)] = _hours_before_end(df, rows["timestamp"].iloc[0]) if len(rows) else None
    return {
        "asset_id": asset_id,
        "name": asset.name,
        "outcome": asset.outcome,
        "snapshots": int(len(df)),
        "duration_h": end_h,
        "first_alarm_h_before_end": _hours_before_end(df, first_alarm),
        "first_diagnosis": first_diag["diagnosis"] if first_diag is not None else None,
        "first_diagnosis_h_before_end": (_hours_before_end(df, first_diag["timestamp"])
                                         if first_diag is not None else None),
        "diagnosis_correct": ((first_diag["diagnosis"] == asset.outcome)
                              if (first_diag is not None and asset.outcome) else None),
        "stage_reached_h_before_end": stages,
        "alarm_onsets_before_final_24h": int(onsets.sum()),
        "time_in_alarm_before_final_24h": float(early["alarm"].mean()) if len(early) else 0.0,
        "diagnoses_before_final_24h": sorted(set(early.loc[early["diagnosis"] != "", "diagnosis"])),
    }


def rul_experiment(asset_id: str = "ims2-p1") -> dict:
    """Projections exponentielles vs realite, avant le franchissement du seuil de danger."""
    df = fleet.history(asset_id)
    base, danger = df.attrs["baseline_rms"], df.attrs["danger_rms"]
    over = df[df["hi"] >= danger]
    if over.empty:
        return {"asset_id": asset_id, "crossing": None}
    cross_h = float(over["hours"].iloc[0])
    alarm_h = float(df[df["alarm"]]["hours"].iloc[0])
    rows = []
    for before in (48, 36, 24, 18, 12, 6):
        now = cross_h - before
        for variant, start in (("depuis l'alarme", alarm_h), ("12 dernières heures", now - 12)):
            sub = df[(df["hours"] >= start) & (df["hours"] <= now)]
            r = estimate_rul(sub["hours"].to_numpy(), sub["hi"].to_numpy(), base, now)
            rows.append({"hours_before_danger": before, "fit": variant, "status": r["status"],
                         "predicted_h": r["rul_h"], "low_h": r["rul_low_h"], "high_h": r["rul_high_h"],
                         "error_h": None if r["rul_h"] is None else float(r["rul_h"] - before)})
    errors = [abs(r["error_h"]) for r in rows if r["error_h"] is not None]
    return {"asset_id": asset_id, "danger_crossing_h": cross_h, "alarm_h": alarm_h, "rows": rows,
            "median_abs_error_h": float(np.median(errors)) if errors else None,
            "share_without_estimate": float(np.mean([r["predicted_h"] is None for r in rows]))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("results/ims_benchmark.json"))
    args = parser.parse_args()

    assets = [assess(a.asset_id) for a in fleet.available_assets()]
    result = {"dataset": "Essais de vie de roulements IMS 1 et 2 (NASA Prognostics Data Repository)",
              "baseline_hours": fleet.BASELINE_HOURS, "assets": assets, "rul_experiment": rul_experiment()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")

    for a in assets:
        alarm_h = a["first_alarm_h_before_end"]
        diag_h = a["first_diagnosis_h_before_end"]
        print(f"{a['asset_id']:8s} issue={str(a['outcome']):5s} alarme {alarm_h and round(alarm_h, 1)} h avant la fin"
              f" | diagnostic {a['first_diagnosis']} {diag_h and round(diag_h, 1)} h avant"
              f" | alarmes hors fin d'essai : {a['alarm_onsets_before_final_24h']},"
              f" diagnostics : {a['diagnoses_before_final_24h']}")
    rul = result["rul_experiment"]
    print(f"\npronostic exponentiel sur {rul['asset_id']} : erreur mediane {rul['median_abs_error_h']:.1f} h,"
          f" {rul['share_without_estimate']:.0%} des instants sans estimation")
    for r in rul["rows"]:
        print(f"  {r['hours_before_danger']:2d} h avant le danger, ajustement {r['fit']:20s} -> {r['predicted_h']}")


if __name__ == "__main__":
    main()
