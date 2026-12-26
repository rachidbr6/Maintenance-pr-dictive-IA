"""Diagnostic de niveau 2 : verdict par famille de défaut et rapport d'intervention."""

import pytest

from vibro.bearings import CATALOG
from vibro.diagnosis import THRESHOLD_DB, _confidence, _fr, diagnose, report_markdown
from vibro.simulate import synth_signal

FS = 25_600.0
SPEED = 24.8
BEARING = CATALOG["SKF 6317"]


def _diag(fault, seed=1, **kwargs):
    x = synth_signal(fs=FS, duration_s=1.0, shaft_speed_hz=SPEED, fault=fault, seed=seed)
    return diagnose(x, FS, BEARING, SPEED, **kwargs)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_healthy_signal_names_no_fault(seed):
    result = _diag(None, seed=seed)
    assert result["verdict"]["fault"] is None
    assert result["verdict"]["score_db"] < THRESHOLD_DB
    assert result["evidence"] is None


@pytest.mark.parametrize(("fault", "family"), [("bpfo", "BPFO"), ("bpfi", "BPFI"), ("bsf", "BSF")])
def test_each_simulated_fault_is_named(fault, family):
    verdict = _diag(fault)["verdict"]
    assert verdict["fault"] == family
    assert verdict["margin_db"] > 8
    assert verdict["confidence"] == "forte"


def test_inner_ring_evidence_includes_shaft_sidebands():
    evidence = _diag("bpfi")["evidence"]
    assert len(evidence["harmonics"]) == 3
    assert evidence["sidebands"]["spacing_hz"] == pytest.approx(SPEED)


def test_iso_zone_needs_known_units():
    assert _diag("bpfo")["iso"] is None
    iso = _diag("bpfo", units="m/s2")["iso"]
    assert iso["zone"] in "ABCD"
    assert iso["velocity_rms_mm_s"] > 0
    in_g = _diag("bpfo", units="g")["iso"]
    assert in_g["velocity_rms_mm_s"] == pytest.approx(9.80665 * iso["velocity_rms_mm_s"], rel=1e-6)


def test_spectra_are_attached_on_request():
    result = _diag("bpfo", include_spectra=True)
    assert set(result["spectra"]) == {"kurtogram", "cpw"}
    assert len(result["spectra"]["cpw"]["freqs"]) == len(result["spectra"]["cpw"]["amps"])
    assert "levels" in result["kurtogram"]


@pytest.mark.parametrize(("margin", "label"), [(8.0, "forte"), (5.0, "moyenne"), (3.0, "moyenne"), (2.9, "faible")])
def test_confidence_levels(margin, label):
    assert _confidence(margin) == label


def test_french_number_format():
    assert _fr(12345.678, 1) == "12\u202f345,7"
    assert _fr(0.5, 2) == "0,50"


def test_report_is_written_in_french():
    result = _diag("bpfo")
    text = report_markdown(result, asset="K201", when="2004-02-19T03:22:39")
    assert text.startswith("# Rapport de diagnostic vibratoire : K201")
    assert "- Acquisition : 2004-02-19 03:22:39" in text
    assert "Défaut de bague extérieure (BPFO)" in text
    assert "| Harmonique | Attendue (Hz) | Trouvée (Hz) | Émergence (dB) |" in text
    assert "à confirmer par un technicien" in text

    without_time = report_markdown(result)
    assert "- Analyse : " in without_time and "(UTC)" in without_time


def test_healthy_report_has_no_evidence_table():
    text = report_markdown(_diag(None))
    assert "Aucun défaut de roulement identifié" in text
    assert "## Preuves" not in text
