"""Géométrie des roulements, fréquences de défaut et zones ISO 20816-3."""

import pytest

from vibro.bearings import CATALOG, family_fundamentals, fault_frequencies, fault_orders, iso_zone, match_peak

SKF_6317 = CATALOG["SKF 6317"]


def test_cwru_orders_match_the_published_table():
    """Ordres publiés par le CWRU Bearing Data Center pour le 6205-2RS côté entraînement."""
    orders = fault_orders(CATALOG["SKF 6205-2RS"])
    assert orders["BPFI"] == pytest.approx(5.4152, rel=1e-3)
    assert orders["BPFO"] == pytest.approx(3.5848, rel=1e-3)
    assert orders["FTF"] == pytest.approx(0.39828, rel=1e-3)
    # Le CWRU publie la fréquence « élément roulant » à 2 x BSF.
    assert 2 * orders["BSF"] == pytest.approx(4.7135, rel=1e-3)


def test_ims_frequencies_match_the_nasa_documentation():
    """Rexnord ZA-2115 à 2000 tr/min : valeurs de la documentation du jeu IMS."""
    f = fault_frequencies(CATALOG["Rexnord ZA-2115"], 2000 / 60)
    assert f["BPFO"] == pytest.approx(236.4, abs=0.1)
    assert f["BPFI"] == pytest.approx(296.9, abs=0.1)
    assert f["BSF"] == pytest.approx(139.9, abs=0.1)
    assert f["FTF"] == pytest.approx(14.8, abs=0.1)


def test_frequency_ordering_and_cage_speed():
    f = fault_frequencies(SKF_6317, 24.8)
    assert f["BPFI"] > f["BPFO"] > f["BSF"] > f["FTF"]
    assert f["FTF"] < 24.8  # la cage tourne moins vite que l'arbre


def test_ball_family_is_twice_the_ball_spin_frequency():
    f = fault_frequencies(SKF_6317, 24.8)
    fundamentals = family_fundamentals(SKF_6317, 24.8)
    assert fundamentals["BSF"] == pytest.approx(2 * f["BSF"])
    assert fundamentals["BPFO"] == pytest.approx(f["BPFO"])


@pytest.mark.parametrize(("velocity", "expected"), [(1.0, "A"), (3.0, "B"), (5.0, "C"), (9.0, "D")])
def test_iso_zones_group_1_rigid(velocity, expected):
    assert iso_zone(velocity)[0] == expected


def test_iso_zones_depend_on_machine_group():
    assert iso_zone(3.0, group="2", foundation="rigide")[0] == "C"
    assert iso_zone(3.0, group="1", foundation="souple")[0] == "A"


def test_iso_zone_rejects_invalid_values():
    with pytest.raises(ValueError):
        iso_zone(-1.0)
    with pytest.raises(ValueError):
        iso_zone(float("nan"))


def test_match_peak_finds_the_harmonic():
    bpfo = fault_frequencies(SKF_6317, 24.8)["BPFO"]
    name, harmonic, error = match_peak(2 * bpfo * 1.005, SKF_6317, 24.8)
    assert (name, harmonic) == ("BPFO", 2)
    assert error == pytest.approx(0.005, abs=1e-6)
    assert match_peak(1.37, SKF_6317, 24.8) is None
