"""Pronostic : duree de vie residuelle (RUL) par modele de degradation exponentielle.

Apres une alarme confirmee, l'indicateur de sante HI(t) (RMS lisse) est ajuste
par HI(t) = b0 + a * exp(k * t), ou b0 est le niveau de reference de la
machine. On extrapole l'instant ou HI atteindra le seuil de danger, avec un
intervalle obtenu par re-echantillonnage des residus.

Limite assumee : un tel modele demande plusieurs degradations completes pour
etre valide. Sur trois essais de vie, c'est une demonstration de methode, pas
une performance garantie -- la console et le serveur MCP l'affichent comme tel.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DANGER_FACTOR = 4.0  # seuil de danger : 4 x le niveau de reference (+12 dB)


def smooth(series: pd.Series, window: int = 6) -> pd.Series:
    """Mediane glissante (6 instantanes = 1 h a 10 min d'intervalle)."""
    return series.rolling(window, min_periods=1).median()


def fit_exponential(t_h: np.ndarray, hi: np.ndarray, baseline: float) -> tuple[float, float] | None:
    """Ajuste log(HI - b0) = log(a) + k t par moindres carres. Retourne (a, k) ou None."""
    excess = np.asarray(hi, dtype=float) - baseline
    ok = excess > 0.02 * baseline
    if ok.sum() < 4:
        return None
    k, log_a = np.polyfit(np.asarray(t_h, dtype=float)[ok], np.log(excess[ok]), 1)
    if not np.isfinite(k) or k <= 0:
        return None
    return float(np.exp(log_a)), float(k)


def crossing_time(a: float, k: float, baseline: float, danger: float) -> float:
    """Instant (h) ou b0 + a exp(k t) atteint le seuil de danger."""
    return float(np.log((danger - baseline) / a) / k)


def estimate_rul(
    t_h: np.ndarray,
    hi: np.ndarray,
    baseline: float,
    now_h: float,
    danger_factor: float = DANGER_FACTOR,
    n_boot: int = 300,
    seed: int = 0,
) -> dict:
    """Estime la duree de vie residuelle a l'instant `now_h` (heures).

    Args:
        t_h, hi: historique de l'indicateur depuis l'alarme (jusqu'a now_h inclus).
        baseline: niveau de reference de la machine (meme unite que hi).

    Returns:
        {"status", "rul_h", "rul_low_h", "rul_high_h", "danger_level", "model"}.
    """
    t_h = np.asarray(t_h, dtype=float)
    hi = np.asarray(hi, dtype=float)
    danger = danger_factor * baseline
    out = {"danger_level": danger, "baseline": baseline, "now_h": now_h}
    if len(hi) and hi[-1] >= danger:
        return {**out, "status": "danger", "rul_h": 0.0, "rul_low_h": 0.0, "rul_high_h": 0.0, "model": None}

    fit = fit_exponential(t_h, hi, baseline)
    if fit is None:
        return {**out, "status": "insufficient", "rul_h": None, "rul_low_h": None, "rul_high_h": None,
                "model": None}
    a, k = fit
    t_cross = crossing_time(a, k, baseline, danger)

    rng = np.random.default_rng(seed)
    excess = hi - baseline
    ok = excess > 0.02 * baseline
    tt, yy = t_h[ok], np.log(excess[ok])
    resid = yy - (np.log(a) + k * tt)
    boots = []
    for _ in range(n_boot):
        y_b = np.log(a) + k * tt + rng.choice(resid, size=len(resid), replace=True)
        kb, la = np.polyfit(tt, y_b, 1)
        if kb > 0:
            boots.append(np.log((danger - baseline) / np.exp(la)) / kb)
    low, high = (np.percentile(boots, [10, 90]) if boots else (t_cross, t_cross))
    return {
        **out,
        "status": "estimated",
        "rul_h": max(0.0, t_cross - now_h),
        "rul_low_h": max(0.0, float(low) - now_h),
        "rul_high_h": max(0.0, float(high) - now_h),
        "model": {"a": a, "k_per_h": k, "doubling_time_h": float(np.log(2) / k)},
    }
