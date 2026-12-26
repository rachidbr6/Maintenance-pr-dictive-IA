"""Fixtures partagées. Aucun jeu de données téléchargé : tout est simulé.

`ims_fleet` fabrique un essai IMS 2 fictif (400 instantanés à 10 min d'écart) :
le palier 1 se dégrade à partir de la 36e heure, les trois autres restent sains.
`ims_snapshot` y ajoute le bloc brut du dernier instantané, pour le diagnostic fin.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from vibro import fleet, mcp_server
from vibro.config import DataConfig
from vibro.datasets import ims
from vibro.simulate import synth_signal

START = datetime(2004, 2, 12, 10, 32, 39)
N_SNAPSHOTS = 400
ONSET_H = 36.0
GROWTH_H = 8.0  # constante de temps de la croissance exponentielle du palier 1


def _feature_table(seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    hours = np.arange(N_SNAPSHOTS) / 6.0
    rows = []
    for bearing in (1, 2, 3, 4):
        growth = np.exp(np.clip(hours - ONSET_H, 0, None) / GROWTH_H) if bearing == 1 else np.ones_like(hours)
        damaged = (hours > ONSET_H + 2) if bearing == 1 else np.zeros_like(hours, dtype=bool)
        bpfo = rng.normal(6.0, 1.0, len(hours)) + np.where(damaged, 12.0 + 2 * np.log(growth), 0.0)
        for i, h in enumerate(hours):
            rows.append({
                "test": 2,
                "index": i,
                "timestamp": (START + timedelta(hours=float(h))).isoformat(),
                "bearing": bearing,
                "rms": rng.normal(0.075, 0.002) * growth[i],
                "kurtosis": rng.normal(3.6, 0.1) + (2.0 if damaged[i] else 0.0),
                "crest_factor": rng.normal(6.0, 0.2) + (1.5 if damaged[i] else 0.0),
                "peak_to_peak": rng.normal(0.84, 0.03) * growth[i],
                "skewness": rng.normal(0.08, 0.02),
                "bpfo_level": bpfo[i],
                "bpfi_level": rng.normal(4.0, 1.0),
                "bsf_level": rng.normal(3.5, 1.0),
                "kg_bpfo_db": bpfo[i] - 1.0,
                "kg_bpfi_db": rng.normal(3.5, 1.0),
                "kg_bsf_db": rng.normal(3.0, 1.0),
                "kg_kurtosis": rng.normal(1.1, 0.05),
                "kg_low_hz": 5000.0,
                "kg_high_hz": 7500.0,
                "verdict": "BPFO" if damaged[i] else "",
                "verdict_score_db": bpfo[i],
            })
    return pd.DataFrame(rows)


def _clear_caches() -> None:
    fleet._features.cache_clear()
    fleet.history.cache_clear()


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    """Dossier de données vide, utilisé par le parc et par le serveur MCP."""
    config = DataConfig(root=str(tmp_path))
    monkeypatch.setattr(fleet, "DATA", config)
    monkeypatch.setattr(mcp_server, "DATA", config)
    _clear_caches()
    yield tmp_path
    _clear_caches()


@pytest.fixture
def ims_fleet(data_root):
    folder = data_root / "ims"
    folder.mkdir()
    _feature_table().to_csv(folder / "features_test2.csv", index=False)
    return data_root


@pytest.fixture
def last_timestamp() -> str:
    return (START + timedelta(hours=(N_SNAPSHOTS - 1) / 6.0)).isoformat()


@pytest.fixture
def ims_snapshot(ims_fleet, last_timestamp):
    """Bloc brut (20 480 x 4) du dernier instantané : défaut BPFO sur la voie du palier 1."""
    folder = ims_fleet / "ims" / ims.TESTS[2].folder
    folder.mkdir()
    n = 20_480
    block = np.empty((n, 4))
    for channel in range(4):
        fault = "bpfo" if channel == 0 else None
        block[:, channel] = synth_signal(fs=ims.FS, duration_s=n / ims.FS, shaft_speed_hz=ims.RPM / 60,
                                         fault=fault, bearing_name=ims.BEARING, seed=channel)[:n]
    name = datetime.fromisoformat(last_timestamp).strftime("%Y.%m.%d.%H.%M.%S")
    np.savetxt(folder / name, block, fmt="%.4f", delimiter="\t")
    return ims_fleet
