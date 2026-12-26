"""Traitement du signal : indicateurs, vitesse ISO, kurtogramme, enveloppe."""

import numpy as np
import pytest

from vibro.bearings import CATALOG, fault_frequencies
from vibro.signal import (
    FEATURE_NAMES,
    band_envelope,
    cepstral_prewhitening,
    extract_features,
    harmonic_snr,
    kurtogram,
    resample,
    squared_envelope_spectrum,
    time_domain_features,
    velocity_rms_mm_s,
)
from vibro.simulate import synth_signal

FS = 25_600.0
SPEED = 24.8
BEARING = CATALOG["SKF 6317"]


@pytest.fixture(scope="module")
def bpfo_signal():
    return synth_signal(fs=FS, duration_s=1.0, shaft_speed_hz=SPEED, fault="bpfo", seed=1)


def test_gaussian_noise_has_kurtosis_three():
    stats = time_domain_features(np.random.default_rng(0).normal(size=200_000))
    assert stats["kurtosis"] == pytest.approx(3.0, abs=0.1)


def test_sine_rms_and_crest_factor():
    t = np.arange(int(FS)) / FS
    stats = time_domain_features(2.0 * np.sin(2 * np.pi * 50 * t))
    assert stats["rms"] == pytest.approx(2.0 / np.sqrt(2), rel=1e-3)
    assert stats["crest_factor"] == pytest.approx(np.sqrt(2), rel=1e-3)


def test_impacts_raise_kurtosis(bpfo_signal):
    healthy = synth_signal(fs=FS, duration_s=1.0, shaft_speed_hz=SPEED, seed=1)
    assert time_domain_features(healthy)["kurtosis"] < 4
    assert time_domain_features(bpfo_signal)["kurtosis"] > 6


def test_velocity_of_a_pure_sine():
    """10 m/s² à 100 Hz : v = a / (2 pi f), soit 11,25 mm/s efficaces."""
    t = np.arange(int(FS)) / FS
    acc = 10.0 * np.sin(2 * np.pi * 100 * t)
    expected = 10.0 / (2 * np.pi * 100) / np.sqrt(2) * 1000
    assert velocity_rms_mm_s(acc, FS) == pytest.approx(expected, rel=0.02)


def test_velocity_ignores_content_below_10_hz():
    t = np.arange(int(4 * FS)) / FS
    assert velocity_rms_mm_s(np.sin(2 * np.pi * 4 * t), FS) < 0.05


def test_kurtogram_selects_the_excited_resonance(bpfo_signal):
    best = kurtogram(bpfo_signal, FS)["best"]
    assert best["low"] <= 5_000 <= best["high"]
    assert best["kurtosis"] > 1


def test_band_envelope_bounds_the_filtered_signal(bpfo_signal):
    filtered, env = band_envelope(bpfo_signal, FS, (3_000.0, 7_000.0))
    assert filtered.shape == env.shape == bpfo_signal.shape
    assert np.all(env >= np.abs(filtered) - 1e-9)


def test_envelope_spectrum_peaks_at_bpfo(bpfo_signal):
    bpfo = fault_frequencies(BEARING, SPEED)["BPFO"]
    freqs, amps = squared_envelope_spectrum(bpfo_signal, FS, band_hz=(3_000.0, 7_000.0), fmax_hz=3 * bpfo)
    window = (freqs > 0.5 * bpfo) & (freqs < 1.5 * bpfo)
    peak = freqs[window][np.argmax(amps[window])]
    assert peak == pytest.approx(bpfo, rel=0.02)

    rows = harmonic_snr(freqs, amps, bpfo, harmonics=3)
    assert [r["harmonic"] for r in rows] == [1, 2, 3]
    assert rows[0]["snr_db"] > 15


def test_cepstral_prewhitening_keeps_length_and_flattens_spectrum(bpfo_signal):
    white = cepstral_prewhitening(bpfo_signal)
    assert white.shape == bpfo_signal.shape
    magnitude = np.abs(np.fft.rfft(white))[1:-1]
    assert magnitude.std() / magnitude.mean() < 0.05


def test_resample_changes_length():
    assert len(resample(np.zeros(48_000), 48_000.0, 12_000.0)) == 12_000


def test_feature_vector_has_the_published_names(bpfo_signal):
    features = extract_features(bpfo_signal, FS, BEARING, SPEED)
    assert set(features) == set(FEATURE_NAMES)
    assert features["bpfo_level"] > features["bpfi_level"]
