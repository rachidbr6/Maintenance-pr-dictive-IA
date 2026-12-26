"""Detection d'anomalies non supervisee par Isolation Forest (niveau 1).

Le choix du non supervise est impose par le contexte : au demarrage du projet,
aucun historique de pannes etiquete n'etait disponible. Le modele est donc
entraine uniquement sur des fenetres considerees saines (baseline), un modele
par equipement : chaque machine est comparee a elle-meme.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from vibro.signal import FEATURE_NAMES


@dataclass
class AnomalyDetector:
    """Isolation Forest + normalisation, entraine sur une baseline saine.

    Le seuil d'alerte n'est pas le `contamination` de scikit-learn : il est
    deduit de la distribution des scores sur la baseline elle-meme (quantile
    bas), ce qui le rend explicite et ajustable par le service maintenance.
    """

    features: list[str] = field(default_factory=lambda: list(FEATURE_NAMES))
    contamination: float = 0.05
    n_estimators: int = 200
    random_state: int = 42
    threshold_quantile: float = 0.005
    threshold_margin: float = 0.0

    def __post_init__(self) -> None:
        self.scaler = StandardScaler()
        self.model = IsolationForest(
            n_estimators=self.n_estimators,
            contamination=self.contamination,
            random_state=self.random_state,
        )
        self.threshold: float | None = None
        self._fitted = False

    def fit(self, df_healthy: pd.DataFrame) -> AnomalyDetector:
        """Entraine le modele sur des fenetres en etat nominal."""
        missing = set(self.features) - set(df_healthy.columns)
        if missing:
            raise KeyError(f"colonnes manquantes dans la baseline : {sorted(missing)}")
        x = self.scaler.fit_transform(df_healthy[self.features])
        self.model.fit(x)
        baseline_scores = self.model.decision_function(x)
        self.threshold = float(np.quantile(baseline_scores, self.threshold_quantile)) - self.threshold_margin
        self._fitted = True
        return self

    def score(self, df: pd.DataFrame) -> pd.DataFrame:
        """Annote un DataFrame avec le score d'anomalie et le drapeau booleen.

        Le score de `decision_function` est positif pour un point nominal,
        negatif pour un point isole. `is_anomaly` compare au seuil de baseline.
        """
        if not self._fitted:
            raise RuntimeError("le modele doit etre entraine avant scoring")
        x = self.scaler.transform(df[self.features])
        out = df.copy()
        out["anomaly_score"] = self.model.decision_function(x)
        out["is_anomaly"] = out["anomaly_score"] < self.threshold
        return out

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump({"scaler": self.scaler, "model": self.model, "features": self.features,
                     "threshold": self.threshold}, path)

    @classmethod
    def load(cls, path: str | Path) -> AnomalyDetector:
        payload = joblib.load(path)
        detector = cls(features=payload["features"])
        detector.scaler = payload["scaler"]
        detector.model = payload["model"]
        detector.threshold = payload.get("threshold", 0.0)
        detector._fitted = True
        return detector


def persistent_alarm(flags: np.ndarray | pd.Series, k: int = 3, n: int = 4) -> np.ndarray:
    """Alarme confirmee si au moins k des n dernieres fenetres sont anormales.

    Une fenetre isolee au-dessus du seuil (choc de manutention, parasite) ne
    declenche rien : c'est la persistance qui fait l'alerte.
    """
    f = np.asarray(flags, dtype=int)
    window = np.convolve(f, np.ones(n, dtype=int))[: len(f)]
    return window >= k


def first_alarm(flags: np.ndarray | pd.Series, k: int = 3, n: int = 4) -> int | None:
    """Indice de la premiere alarme confirmee, ou None."""
    alarm = persistent_alarm(flags, k, n)
    hits = np.flatnonzero(alarm)
    return int(hits[0]) if len(hits) else None


def rolling_baseline(df: pd.DataFrame, n_windows: int = 500) -> pd.DataFrame:
    """Selectionne les premieres fenetres comme baseline.

    Hypothese forte : l'equipement etait sain durant cette periode. En production,
    cette selection doit etre validee par le service maintenance, pas prise
    automatiquement -- sans quoi un defaut deja present devient la norme.
    """
    if len(df) < n_windows:
        raise ValueError(f"baseline trop courte : {len(df)} fenetres pour {n_windows} demandees")
    return df.iloc[:n_windows]
