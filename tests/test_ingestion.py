"""Chaîne temps réel sans broker : message MQTT, point InfluxDB, alarme confirmée."""

from datetime import UTC, datetime

import pytest

from vibro.anomaly import AnomalyDetector
from vibro.config import ACQUISITION
from vibro.ingestion.collector import AlarmLogic, to_point
from vibro.ingestion.publisher import build_topic, feature_payload
from vibro.signal import FEATURE_NAMES
from vibro.simulate import synth_signal

FS = ACQUISITION.sampling_rate_hz
SPEED = 24.8
BEARING = "SKF 6317"


def _payload(seed, fault=None, asset="K201"):
    window = synth_signal(fs=FS, duration_s=1.0, shaft_speed_hz=SPEED, fault=fault, bearing_name=BEARING, seed=seed)
    return feature_payload(window, fs=FS, asset=asset, bearing_name=BEARING, shaft_speed_hz=SPEED,
                           bearing_temperature_c=52.4, timestamp=datetime(2026, 3, 2, 8, 0, seed % 60, tzinfo=UTC))


@pytest.fixture(scope="module")
def detector():
    import pandas as pd

    baseline = pd.DataFrame([{k: _payload(seed)[k] for k in FEATURE_NAMES} for seed in range(60)])
    return AnomalyDetector().fit(baseline)


def test_payload_carries_features_and_context():
    payload = _payload(1)
    assert set(FEATURE_NAMES) <= set(payload)
    assert payload["asset"] == "K201"
    assert payload["temperature"] == 52.4
    assert payload["timestamp"].startswith("2026-03-02T08:00:01")


def test_topic_follows_the_site_convention():
    assert build_topic("pilote", "preparation", "K201", "vibration_features") == \
        "site/pilote/preparation/K201/vibration_features"


def test_influx_point_has_tags_and_fields():
    line = to_point(_payload(1)).to_line_protocol()
    assert line.startswith("vibration_features,asset=K201,bearing=SKF\\ 6317 ")
    assert "rms=" in line and "temperature=52.4" in line


def test_alarm_needs_persistence_and_fires_once(detector):
    logic = AlarmLogic(detector)
    assert all(logic.update(_payload(100 + i)) is None for i in range(8))

    fired = [logic.update(_payload(200 + i, fault="bpfo")) for i in range(6)]
    assert fired[0] is None and fired[1] is None  # 1 puis 2 fenêtres anormales : pas encore
    assert fired[2] is not None  # 3 sur les 4 dernières : alarme confirmée
    assert fired[2]["asset"] == "K201" and fired[2]["anomaly_score"] < fired[2]["threshold"]
    assert fired[3:] == [None, None, None]  # front montant seulement


def test_alarm_state_is_per_asset(detector):
    logic = AlarmLogic(detector)
    for i in range(3):
        logic.update(_payload(300 + i, fault="bpfo", asset="K201"))
    assert logic.update(_payload(400, asset="K202")) is None
    assert logic.active["K201"] and not logic.active["K202"]
