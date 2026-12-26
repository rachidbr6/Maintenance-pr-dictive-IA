"""Publication MQTT des features vibratoires depuis la passerelle edge.

Point d'architecture important : on ne publie PAS les echantillons bruts
(25 600 valeurs/s/capteur satureraient le broker et le reseau atelier). La
passerelle bufferise le signal par fenetres d'une seconde, calcule les features
localement, et ne publie que celles-ci. Le bloc brut n'est remonte qu'a la
demande, quand une anomalie est confirmee et qu'un diagnostic fin est requis.

Demonstration (signal simule, broker local) :
    python -m vibro.ingestion.publisher --fault bpfo
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime

import numpy as np
import paho.mqtt.client as mqtt

from vibro.bearings import CATALOG
from vibro.config import ACQUISITION, MQTT
from vibro.signal import extract_features


def build_topic(site: str, workshop: str, asset: str, measure: str) -> str:
    return MQTT.topic_pattern.format(site=site, workshop=workshop, asset=asset, measure=measure)


def feature_payload(
    signal: np.ndarray,
    *,
    fs: float,
    asset: str,
    bearing_name: str,
    shaft_speed_hz: float,
    bearing_temperature_c: float | None = None,
    timestamp: datetime | None = None,
) -> dict:
    """Message publie pour une fenetre : features de surveillance et contexte."""
    payload = extract_features(signal, fs, CATALOG[bearing_name], shaft_speed_hz)
    payload.update({
        "timestamp": (timestamp or datetime.now(UTC)).isoformat(timespec="milliseconds"),
        "asset": asset,
        "bearing": bearing_name,
        "shaft_speed_hz": shaft_speed_hz,
    })
    if bearing_temperature_c is not None:
        payload["temperature"] = bearing_temperature_c
    return payload


def publish_window(
    client: mqtt.Client,
    signal: np.ndarray,
    *,
    site: str,
    workshop: str,
    asset: str,
    bearing_name: str,
    shaft_speed_hz: float,
    bearing_temperature_c: float | None = None,
) -> dict:
    """Calcule les features d'une fenetre et les publie sur le broker."""
    payload = feature_payload(
        signal, fs=ACQUISITION.sampling_rate_hz, asset=asset, bearing_name=bearing_name,
        shaft_speed_hz=shaft_speed_hz, bearing_temperature_c=bearing_temperature_c,
    )
    client.publish(build_topic(site, workshop, asset, "vibration_features"), json.dumps(payload), qos=MQTT.qos)
    return payload


def connect() -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect(MQTT.host, MQTT.port, keepalive=60)
    client.loop_start()
    return client


def main() -> None:
    from vibro.simulate import synth_signal

    parser = argparse.ArgumentParser(description="Passerelle de demonstration : signal simule -> features -> MQTT")
    parser.add_argument("--asset", default="K201")
    parser.add_argument("--bearing", default="SKF 6317", choices=sorted(CATALOG))
    parser.add_argument("--speed", type=float, default=24.8, help="vitesse d'arbre (Hz)")
    parser.add_argument("--fault", choices=["bpfo", "bpfi", "bsf"], default=None)
    args = parser.parse_args()

    fs = ACQUISITION.sampling_rate_hz
    client = connect()
    print(f"publication sur {MQTT.host}:{MQTT.port}, Ctrl+C pour arrêter")
    try:
        while True:
            window = synth_signal(fs=fs, duration_s=ACQUISITION.window_seconds, shaft_speed_hz=args.speed,
                                  fault=args.fault, bearing_name=args.bearing, seed=int(time.time()))
            sent = publish_window(client, window, site="pilote", workshop="preparation", asset=args.asset,
                                  bearing_name=args.bearing, shaft_speed_hz=args.speed, bearing_temperature_c=52.4)
            print(f"{sent['timestamp']}  rms={sent['rms']:.3f}  kurtosis={sent['kurtosis']:.2f}  "
                  f"BPFO={sent['bpfo_level']:.1f} dB")
            time.sleep(ACQUISITION.window_seconds)
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
