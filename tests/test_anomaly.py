"""Détection d'anomalies (Isolation Forest) et règle de persistance."""

import numpy as np
import pandas as pd
import pytest

from vibro.anomaly import AnomalyDetector, first_alarm, persistent_alarm, rolling_baseline
from vibro.signal import FEATURE_NAMES


def _frame(n, shift=0.0, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(rng.normal(shift, 1.0, size=(n, len(FEATURE_NAMES))), columns=FEATURE_NAMES)


def test_single_spikes_do_not_confirm_an_alarm():
    flags = [1, 0, 1, 0, 1, 0, 0, 1]
    assert not persistent_alarm(flags).any()
    assert first_alarm(flags) is None


def test_three_of_four_confirms_the_alarm():
    flags = [0, 0, 1, 1, 0, 1, 1, 1]
    assert persistent_alarm(flags).tolist() == [False] * 5 + [True] * 3
    assert first_alarm(flags) == 5


def test_detector_separates_shifted_windows():
    detector = AnomalyDetector().fit(_frame(300))
    healthy = detector.score(_frame(200, seed=1))
    drifted = detector.score(_frame(50, shift=4.0, seed=2))
    assert healthy["is_anomaly"].mean() < 0.05
    assert drifted["is_anomaly"].all()
    assert (drifted["anomaly_score"] < detector.threshold).all()


def test_detector_round_trip(tmp_path):
    detector = AnomalyDetector().fit(_frame(200))
    probe = _frame(20, shift=1.0, seed=3)
    path = tmp_path / "models" / "K201.joblib"
    detector.save(path)
    loaded = AnomalyDetector.load(path)
    assert loaded.threshold == detector.threshold
    np.testing.assert_allclose(loaded.score(probe)["anomaly_score"], detector.score(probe)["anomaly_score"])


def test_detector_guards():
    with pytest.raises(KeyError, match="colonnes manquantes"):
        AnomalyDetector().fit(_frame(50).drop(columns=["rms"]))
    with pytest.raises(RuntimeError):
        AnomalyDetector().score(_frame(5))


def test_baseline_must_be_long_enough():
    assert len(rolling_baseline(_frame(600), n_windows=500)) == 500
    with pytest.raises(ValueError, match="baseline trop courte"):
        rolling_baseline(_frame(100), n_windows=500)
