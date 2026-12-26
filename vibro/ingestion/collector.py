"""Abonne MQTT -> ecriture InfluxDB -> score Isolation Forest -> alarme confirmee.

Ce collecteur fait le pont entre la couche transport et la couche analytique :
il persiste chaque fenetre de features et leve une alarme quand le comportement
reste anormal sur 3 des 4 dernieres fenetres (une fenetre isolee ne suffit pas,
comme dans la console).

    python -m vibro.ingestion.collector models/K201.joblib
"""

from __future__ import annotations

import json
from collections import defaultdict, deque
from collections.abc import Callable

import paho.mqtt.client as mqtt
import pandas as pd
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

from vibro.anomaly import AnomalyDetector
from vibro.config import INFLUX, MQTT
from vibro.signal import FEATURE_NAMES

FLUX_FEATURES = """
from(bucket: "{bucket}")
  |> range(start: -{lookback})
  |> filter(fn: (r) => r._measurement == "vibration_features")
  |> filter(fn: (r) => r.asset == "{asset}")
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
"""


def load_features(client: InfluxDBClient, asset: str, lookback: str = "1h") -> pd.DataFrame:
    """Recharge l'historique des features d'un equipement depuis InfluxDB."""
    query = FLUX_FEATURES.format(bucket=INFLUX.bucket, asset=asset, lookback=lookback)
    df = client.query_api().query_data_frame(query, org=INFLUX.org)
    if isinstance(df, list):
        df = pd.concat(df, ignore_index=True)
    return df


def to_point(payload: dict) -> Point:
    point = (
        Point("vibration_features")
        .tag("asset", payload["asset"])
        .tag("bearing", payload.get("bearing", "inconnu"))
        .time(payload["timestamp"], WritePrecision.MS)
    )
    for field in [*FEATURE_NAMES, "temperature", "shaft_speed_hz"]:
        if field in payload:
            point = point.field(field, float(payload[field]))
    return point


class AlarmLogic:
    """Score chaque fenetre et confirme l'alarme a k fenetres anormales sur n, par equipement."""

    def __init__(self, detector: AnomalyDetector, k: int = 3, n: int = 4) -> None:
        self.detector = detector
        self.k = k
        self.recent: dict[str, deque] = defaultdict(lambda: deque(maxlen=n))
        self.active: dict[str, bool] = defaultdict(bool)

    def update(self, payload: dict) -> dict | None:
        """Retourne une alarme a son declenchement (front montant), sinon None."""
        scored = self.detector.score(pd.DataFrame([payload])).iloc[0]
        asset = payload["asset"]
        self.recent[asset].append(bool(scored["is_anomaly"]))
        confirmed = sum(self.recent[asset]) >= self.k
        rising = confirmed and not self.active[asset]
        self.active[asset] = confirmed
        if not rising:
            return None
        return {
            "asset": asset,
            "timestamp": payload["timestamp"],
            "anomaly_score": float(scored["anomaly_score"]),
            "threshold": float(self.detector.threshold),
            "rms": payload.get("rms"),
            "kurtosis": payload.get("kurtosis"),
        }


def run(detector: AnomalyDetector, on_alarm: Callable[[dict], None] | None = None) -> None:
    """Boucle principale : consomme les messages, persiste, score, alerte."""
    influx = InfluxDBClient(url=INFLUX.url, token=INFLUX.token, org=INFLUX.org)
    write_api = influx.write_api(write_options=SYNCHRONOUS)
    logic = AlarmLogic(detector)

    def on_message(_client, _userdata, message) -> None:
        payload = json.loads(message.payload.decode())
        write_api.write(bucket=INFLUX.bucket, org=INFLUX.org, record=to_point(payload))
        alarm = logic.update(payload)
        if alarm:
            print(f"[ALARME] {alarm}")
            if on_alarm:
                on_alarm(alarm)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_message = on_message
    client.connect(MQTT.host, MQTT.port, keepalive=60)
    client.subscribe("site/+/+/+/vibration_features", qos=MQTT.qos)
    client.loop_forever()


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        sys.exit("usage : python -m vibro.ingestion.collector <modele.joblib>")
    run(AnomalyDetector.load(sys.argv[1]))
