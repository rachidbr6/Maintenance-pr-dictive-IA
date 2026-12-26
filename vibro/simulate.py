"""Signaux vibratoires synthetiques : sain, ou avec defaut de roulement.

Aucune donnee OCP n'est distribuee dans ce depot. Ces signaux servent aux tests,
a la calibration du seuil de diagnostic et a la demonstration de la chaine
temps reel ; la validation, elle, est faite sur des bancs d'essai publics
(CWRU, IMS -- voir `vibro.datasets`).

Usage:
    python -m vibro.simulate --fault bpfo --out data/k201_bpfo.csv
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

from vibro.bearings import CATALOG, fault_frequencies
from vibro.config import ACQUISITION


def _burst_kernel(fs: float, resonance_hz: float, damping: float) -> np.ndarray:
    """Reponse impulsionnelle d'une resonance amortie, tronquee a -60 dB."""
    t = np.arange(int(np.log(1000) / damping * fs) + 1) / fs
    return np.exp(-damping * t) * np.sin(2 * np.pi * resonance_hz * t)


def _impact_train(
    n: int, fs: float, rate_hz: float, rng: np.random.Generator, jitter: float = 0.01,
    modulation_hz: float | None = None, modulation_depth: float = 0.0,
) -> np.ndarray:
    """Peigne d'impulsions a `rate_hz` (glissement aleatoire), module en amplitude si demande."""
    comb = np.zeros(n)
    period = 1.0 / rate_hz
    t0 = rng.uniform(0, period)
    while True:
        idx = int(round(t0 * fs))
        if idx >= n:
            break
        amp = 1.0
        if modulation_hz:
            amp = 1.0 + modulation_depth * np.cos(2 * np.pi * modulation_hz * t0)
        comb[idx] += amp
        # Glissement de ~1 % : un defaut reel n'est jamais parfaitement periodique.
        t0 += period * (1 + rng.normal(0, jitter))
    return comb


def synth_signal(
    fs: float,
    duration_s: float,
    shaft_speed_hz: float,
    fault: str | None = None,
    bearing_name: str = "SKF 6317",
    impact_amplitude: float = 3.0,
    noise_std: float = 0.18,
    resonance_hz: float = 5_000.0,
    damping: float = 900.0,
    seed: int = 42,
) -> np.ndarray:
    """Construit un signal d'acceleration en m/s2.

    Composantes :
      - balourd a fr et harmonique 2 fr, bruit de fond gaussien ;
      - si `fault` : train d'impacts a la frequence de defaut, chaque impact
        excitant une resonance structurelle amortie. Bague interieure : chocs
        modules par la rotation de l'arbre (passage dans la zone de charge) ;
        bille : chocs a 2 x BSF modules par la rotation de la cage (FTF).
    """
    rng = np.random.default_rng(seed)
    n = int(fs * duration_s)
    t = np.arange(n) / fs

    signal = 0.35 * np.sin(2 * np.pi * shaft_speed_hz * t)
    signal += 0.12 * np.sin(2 * np.pi * 2 * shaft_speed_hz * t + 0.7)
    signal += rng.normal(0.0, noise_std, n)

    if fault:
        freqs = fault_frequencies(CATALOG[bearing_name], shaft_speed_hz)
        fault = fault.upper()
        if fault == "BPFO":
            comb = _impact_train(n, fs, freqs["BPFO"], rng)
        elif fault == "BPFI":
            comb = _impact_train(n, fs, freqs["BPFI"], rng, modulation_hz=shaft_speed_hz, modulation_depth=0.8)
        elif fault == "BSF":
            comb = _impact_train(n, fs, 2 * freqs["BSF"], rng, modulation_hz=freqs["FTF"], modulation_depth=0.8)
        elif fault == "FTF":
            comb = _impact_train(n, fs, freqs["FTF"], rng)
        else:
            raise ValueError(f"defaut inconnu : {fault}")
        signal += impact_amplitude * np.convolve(comb, _burst_kernel(fs, resonance_hz, damping))[:n]

    return signal


def healthy_variety(fs: float, duration_s: float, shaft_speed_hz: float, seed: int) -> np.ndarray:
    """Signal sain "realiste" a parametres aleatoires, pour calibrer les seuils.

    Harmoniques d'arbre d'amplitudes aleatoires, raies electriques (50/100 Hz),
    bruit colore par 1 a 3 resonances de structure, et parfois des chocs
    aleatoires non periodiques (manutention, cavitation) qui font monter le
    kurtosis sans creer de raie dans le spectre d'enveloppe.
    """
    rng = np.random.default_rng(seed)
    n = int(fs * duration_s)
    t = np.arange(n) / fs
    x = np.zeros(n)
    for h in range(1, 7):
        x += rng.uniform(0, 0.4 / h) * np.sin(2 * np.pi * h * shaft_speed_hz * t + rng.uniform(0, 2 * np.pi))
    for f_line in (50.0, 100.0):
        x += rng.uniform(0, 0.05) * np.sin(2 * np.pi * f_line * t + rng.uniform(0, 2 * np.pi))

    noise = rng.normal(0, 1, n)
    colored = 0.3 * noise
    for _ in range(rng.integers(1, 4)):
        f_res = rng.uniform(0.08, 0.42) * fs
        r = rng.uniform(0.97, 0.995)
        a = [1, -2 * r * np.cos(2 * np.pi * f_res / fs), r**2]
        colored += rng.uniform(0.02, 0.15) * lfilter([1], a, noise)
    x += colored * rng.uniform(0.1, 0.5) / max(np.std(colored), 1e-12)

    if rng.random() < 0.3:
        shocks = np.zeros(n)
        for idx in rng.integers(0, n, size=rng.integers(1, 6)):
            shocks[idx] = rng.uniform(1, 4)
        kernel = _burst_kernel(fs, rng.uniform(0.1, 0.4) * fs, rng.uniform(500, 1500))
        x += np.std(x) * np.convolve(shocks, kernel)[:n]
    return x


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fault", choices=["bpfo", "bpfi", "bsf", "ftf"], default=None)
    parser.add_argument("--speed", type=float, default=24.8, help="vitesse d'arbre en Hz")
    parser.add_argument("--duration", type=float, default=2.0, help="duree en secondes")
    parser.add_argument("--bearing", default="SKF 6317")
    parser.add_argument("--fs", type=float, default=None, help="frequence d'echantillonnage (Hz), defaut : config")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path("data/signal.csv"))
    args = parser.parse_args()

    import pandas as pd

    fs = args.fs or ACQUISITION.sampling_rate_hz
    signal = synth_signal(fs=fs, duration_s=args.duration, shaft_speed_hz=args.speed,
                          fault=args.fault, bearing_name=args.bearing, seed=args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"time": np.arange(len(signal)) / fs, "acceleration": signal}).to_csv(args.out, index=False)
    label = args.fault.upper() if args.fault else "sain"
    print(f"{len(signal)} échantillons ({label}, fs={fs:.0f} Hz) -> {args.out}")


if __name__ == "__main__":
    main()
