"""Parc surveille : les roulements des essais IMS, rejoues comme des machines en service.

Chaque roulement est un equipement avec son historique d'indicateurs (un
instantane toutes les 10 minutes). Pour chacun :
  - un Isolation Forest entraine sur ses 24 premieres heures (baseline) ;
  - une alarme confirmee quand 3 des 4 derniers instantanes sont anormaux ;
  - un diagnostic confirme quand la meme famille de defaut ressort 3 fois sur 4 ;
  - un stade de degradation (0 a 4) et la fenetre d'intervention associee.

Pourquoi un stade et pas une duree de vie en heures : sur les essais de vie IMS,
les projections exponentielles se sont trompees de plusieurs dizaines d'heures
(le defaut se "lisse" puis repart, voir scripts/benchmark_ims.py). Un LLM qui
relaierait ces chiffres induirait un technicien en erreur.

L'argument `at` (horodatage ISO) rejoue l'etat du parc a un instant donne :
on ne voit que le passe, comme en exploitation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from vibro.anomaly import AnomalyDetector, persistent_alarm
from vibro.bearings import CATALOG, FAULT_FAMILIES, fault_frequencies
from vibro.config import DATA
from vibro.datasets import ims
from vibro.diagnosis import diagnose, report_markdown
from vibro.rul import DANGER_FACTOR, smooth
from vibro.signal import FEATURE_NAMES, band_envelope, cepstral_prewhitening

BASELINE_HOURS = 24.0
GROWING_FACTOR = 2.0  # stade 3 : niveau vibratoire >= 2 x la reference (+6 dB)

STAGES = {
    0: ("Normal", "Surveillance normale."),
    1: ("Anomalie", "Comportement inhabituel sans défaut identifié : surveillance rapprochée, vérifier les "
                    "conditions de marche (redémarrage, charge, montage)."),
    2: ("Défaut naissant", "Défaut identifié, niveau global encore bas : planifier le remplacement au "
                           "prochain arrêt programmé."),
    3: ("Défaut évolutif", "Niveau global doublé : intervenir sous quelques jours, mesure quotidienne."),
    4: ("Danger", "Niveau global ×4 : arrêt à envisager, risque de ruine du roulement."),
}


@dataclass(frozen=True)
class Asset:
    asset_id: str
    name: str
    test: int
    bearing_no: int
    outcome: str | None  # defaut constate en fin d'essai (connu a posteriori)

    @property
    def channel(self) -> int:
        return ims.TESTS[self.test].bearing_channel[self.bearing_no]


ASSETS = {
    f"ims{t}-p{b}": Asset(f"ims{t}-p{b}", f"Essai {t}, palier {b}", t, b, ims.TESTS[t].failures.get(b))
    for t in (2, 1)
    for b in (1, 2, 3, 4)
}


def data_root() -> Path:
    return Path(DATA.root) / "ims"


@lru_cache(maxsize=4)
def _features(test: int) -> pd.DataFrame:
    path = data_root() / f"features_test{test}.csv"
    if not path.exists():
        raise FileNotFoundError(f"{path} absent : lancer `python scripts/download_data.py --ims`")
    df = pd.read_csv(path, parse_dates=["timestamp"])
    df["verdict"] = df["verdict"].fillna("")
    return df


def available_assets() -> list[Asset]:
    out = []
    for asset in ASSETS.values():
        if (data_root() / f"features_test{asset.test}.csv").exists():
            out.append(asset)
    return out


def get_asset(asset_id: str) -> Asset:
    try:
        return ASSETS[asset_id]
    except KeyError:
        raise KeyError(f"équipement inconnu : {asset_id} (connus : {', '.join(ASSETS)})") from None


def _confirmed(labels: pd.Series, k: int = 3, n: int = 4) -> pd.Series:
    """Famille de defaut confirmee (k occurrences sur les n derniers instantanes), sinon ''."""
    out = []
    recent: list[str] = []
    for lab in labels:
        recent = (recent + [lab])[-n:]
        counts = {f: recent.count(f) for f in set(recent) if f}
        best = max(counts, key=counts.get) if counts else ""
        out.append(best if best and counts[best] >= k else "")
    return pd.Series(out, index=labels.index)


@lru_cache(maxsize=16)
def history(asset_id: str) -> pd.DataFrame:
    """Historique complet d'un equipement, score d'anomalie et alarmes compris."""
    asset = get_asset(asset_id)
    df = _features(asset.test)
    df = df[df["bearing"] == asset.bearing_no].sort_values("index").reset_index(drop=True)
    t0 = df["timestamp"].iloc[0]
    df["hours"] = (df["timestamp"] - t0).dt.total_seconds() / 3600

    baseline = df[df["hours"] < BASELINE_HOURS]
    detector = AnomalyDetector(features=list(FEATURE_NAMES)).fit(baseline)
    df = detector.score(df)
    df["threshold"] = detector.threshold
    df["alarm"] = persistent_alarm(df["is_anomaly"].to_numpy())
    df["diagnosis"] = _confirmed(df["verdict"])
    df["hi"] = smooth(df["rms"])
    base = float(baseline["rms"].median())
    df.attrs["baseline_rms"] = base
    df.attrs["growing_rms"] = GROWING_FACTOR * base
    df.attrs["danger_rms"] = DANGER_FACTOR * base
    df.attrs["threshold"] = detector.threshold
    seen_alarm = df["alarm"].cummax()
    seen_diag = (df["diagnosis"] != "").cummax()
    stage = np.where(seen_alarm | seen_diag, 1, 0)
    stage = np.where(seen_diag, 2, stage)
    stage = np.where(seen_diag & (df["hi"] >= GROWING_FACTOR * base), 3, stage)
    stage = np.where(df["hi"] >= DANGER_FACTOR * base, 4, stage)
    df["stage"] = np.maximum.accumulate(stage)  # un stade atteint n'est pas oublie
    return df


def _cut(df: pd.DataFrame, at: str | datetime | None) -> pd.DataFrame:
    if at is None:
        return df
    t = pd.Timestamp(at)
    cut = df[df["timestamp"] <= t]
    if cut.empty:
        raise ValueError(f"aucune mesure avant {t} (début : {df['timestamp'].iloc[0]})")
    return cut


def status(asset_id: str, at: str | datetime | None = None) -> dict:
    """Etat d'un equipement a l'instant `at` (dernier instantane disponible)."""
    asset = get_asset(asset_id)
    full = history(asset_id)
    df = _cut(full, at)
    last = df.iloc[-1]
    alarm_rows = df[df["alarm"]]
    first_alarm = alarm_rows.iloc[0] if len(alarm_rows) else None
    diag_rows = df[df["diagnosis"] != ""]
    diagnosis = diag_rows.iloc[-1]["diagnosis"] if len(diag_rows) else ""
    stage = int(last["stage"])
    level = "danger" if stage == 4 else "alerte" if stage >= 1 else "normal"
    return {
        "asset_id": asset.asset_id,
        "name": asset.name,
        "bearing": ims.BEARING,
        "rpm": ims.RPM,
        "at": last["timestamp"].isoformat(),
        "hours_in_service": float(last["hours"]),
        "level": level,
        "indicators": {k: float(last[k]) for k in ("rms", "kurtosis", "crest_factor", "peak_to_peak",
                                                    "bpfo_level", "bpfi_level", "bsf_level")},
        "anomaly_score": float(last["anomaly_score"]),
        "anomaly_threshold": float(full.attrs["threshold"]),
        "baseline_rms": full.attrs["baseline_rms"],
        "danger_rms": full.attrs["danger_rms"],
        "first_alarm": first_alarm["timestamp"].isoformat() if first_alarm is not None else None,
        "diagnosis": diagnosis or None,
        "diagnosis_label": FAULT_FAMILIES[diagnosis][2] if diagnosis else None,
        "degradation": degradation(asset_id, at),
    }


def trend(asset_id: str, columns: list[str] | None = None, at: str | datetime | None = None,
          max_points: int | None = None) -> pd.DataFrame:
    """Serie temporelle des indicateurs jusqu'a `at` (eventuellement sous-echantillonnee)."""
    df = _cut(history(asset_id), at)
    cols = ["timestamp", "hours", *(columns or ["rms", "kurtosis", "bpfo_level", "bpfi_level", "bsf_level",
                                                "anomaly_score", "is_anomaly", "alarm", "verdict",
                                                "verdict_score_db", "diagnosis", "hi", "stage"])]
    df = df[cols]
    if max_points and len(df) > max_points:
        idx = np.unique(np.linspace(0, len(df) - 1, max_points).round().astype(int))
        df = df.iloc[idx]
    return df


def snapshot_path(asset_id: str, at: str | datetime | None = None) -> tuple[Path, pd.Series]:
    asset = get_asset(asset_id)
    row = _cut(history(asset_id), at).iloc[-1]
    name = row["timestamp"].strftime("%Y.%m.%d.%H.%M.%S")
    candidates = [data_root() / ims.TESTS[asset.test].folder / name,
                  data_root() / "raw" / ims.TESTS[asset.test].folder / name]
    for path in candidates:
        if path.exists():
            return path, row
    raise FileNotFoundError(
        f"signal brut {name} absent : lancer `python scripts/download_data.py --ims` pour le diagnostic fin"
    )


def raw_signal(asset_id: str, at: str | datetime | None = None) -> tuple[np.ndarray, pd.Series]:
    path, row = snapshot_path(asset_id, at)
    return ims.load_snapshot(path)[:, get_asset(asset_id).channel], row


def diagnose_asset(asset_id: str, at: str | datetime | None = None, include_spectra: bool = False) -> dict:
    """Diagnostic de niveau 2 sur le bloc brut du dernier instantane avant `at`."""
    x, row = raw_signal(asset_id, at)
    result = diagnose(x, ims.FS, CATALOG[ims.BEARING], ims.RPM / 60, include_spectra=include_spectra)
    result["asset_id"] = asset_id
    result["snapshot"] = row["timestamp"].isoformat()
    if include_spectra:
        result["waveform"] = waveform_zoom(x, ims.FS, result["methods"]["kurtogram"]["band_hz"])
    return result


def waveform_zoom(x: np.ndarray, fs: float, kurtogram_band: list[float], seconds: float = 0.1) -> dict:
    """Debut du bloc tel que chaque methode le demodule : signal filtre et enveloppe, normalises.

    Assez court (100 ms) pour distinguer chaque choc ; c'est la preuve temporelle qui
    accompagne le peigne de frequences du spectre d'enveloppe.
    """
    n = min(len(x), int(round(seconds * fs)))
    views = {}
    for method, (source, band) in {"kurtogram": (x, tuple(kurtogram_band)),
                                   "cpw": (cepstral_prewhitening(x), None)}.items():
        filtered, env = band_envelope(source, fs, band)
        scale = float(env[:n].max()) or 1.0
        views[method] = {"filtered": (filtered[:n] / scale).round(4).tolist(),
                         "envelope": (env[:n] / scale).round(4).tolist()}
    return {"fs": fs, "duration_s": n / fs, "views": views}


def report(asset_id: str, at: str | datetime | None = None) -> str:
    """Rapport d'intervention (Markdown) : etat, diagnostic, pronostic."""
    st = status(asset_id, at)
    result = diagnose_asset(asset_id, at)
    text = report_markdown(result, asset=st["name"], when=result["snapshot"])
    body, _, disclaimer = text.rstrip().rpartition("\n\n")
    lines = [body, "", "## Surveillance", ""]
    deg = st["degradation"]
    first = st["first_alarm"].replace("T", " ") if st["first_alarm"] else "aucune"
    since = deg["since"].replace("T", " ") if deg["since"] else "-"
    level = f"{deg['level_vs_baseline']:.1f}".replace(".", ",")
    lines.append(f"- Niveau : {st['level']} ; niveau global à {level} fois la référence")
    lines.append(f"- Première alarme confirmée : {first}")
    lines.append(f"- Stade de dégradation : {deg['stage']}, {deg['label'].lower()} (depuis {since})")
    if deg["doubling_time_h"]:
        lines.append(f"- Tendance : niveau global ×2 en {deg['doubling_time_h']:.0f} h "
                     "au rythme des 12 dernières heures")
    lines.append(f"- Action : {deg['action']}")
    lines += ["", disclaimer, ""]
    return "\n".join(lines)


def degradation(asset_id: str, at: str | datetime | None = None) -> dict:
    """Stade de degradation (0-4), depuis quand, tendance recente et action recommandee."""
    full = history(asset_id)
    df = _cut(full, at)
    stage = int(df["stage"].iloc[-1])
    label, action = STAGES[stage]
    reached = {}
    for s_ in range(1, 5):
        rows = df[df["stage"] >= s_]
        reached[s_] = rows["timestamp"].iloc[0].isoformat() if len(rows) else None
    recent = df[df["hours"] > df["hours"].iloc[-1] - 12]
    doubling = None
    if stage >= 2 and len(recent) >= 12:
        k = float(np.polyfit(recent["hours"], np.log(recent["hi"]), 1)[0])
        if k > np.log(2) / 240:  # croissance perceptible (x2 en moins de 10 jours)
            doubling = float(np.log(2) / k)
    return {
        "stage": stage,
        "label": label,
        "action": action,
        "since": reached.get(stage) if stage else None,
        "stages_reached": reached,
        "level_vs_baseline": float(df["hi"].iloc[-1] / full.attrs["baseline_rms"]),
        "doubling_time_h": doubling,
        "thresholds": {"growing_x": GROWING_FACTOR, "danger_x": DANGER_FACTOR},
    }


def expected_frequencies() -> dict[str, float]:
    return fault_frequencies(CATALOG[ims.BEARING], ims.RPM / 60)
