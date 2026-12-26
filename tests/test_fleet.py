"""Parc rejoué : alarmes, diagnostic confirmé et stades de dégradation sur un essai fictif."""

import numpy as np
import pytest

from vibro import fleet

from .conftest import GROWTH_H, N_SNAPSHOTS, ONSET_H


def test_only_downloaded_tests_are_listed(ims_fleet):
    assert [a.asset_id for a in fleet.available_assets()] == ["ims2-p1", "ims2-p2", "ims2-p3", "ims2-p4"]


def test_unknown_asset_is_named_in_the_error(ims_fleet):
    with pytest.raises(KeyError, match="équipement inconnu"):
        fleet.get_asset("K999")


def test_missing_features_explain_how_to_get_them(data_root):
    assert fleet.available_assets() == []
    with pytest.raises(FileNotFoundError, match="download_data.py --ims"):
        fleet.history("ims2-p1")


def test_degrading_bearing_walks_through_the_stages(ims_fleet):
    h = fleet.history("ims2-p1")
    assert len(h) == N_SNAPSHOTS
    assert (np.diff(h["stage"].to_numpy()) >= 0).all()  # un stade atteint n'est pas oublié
    reached = {s: float(h.loc[h["stage"] >= s, "hours"].iloc[0]) for s in (1, 2, 3, 4)}
    assert ONSET_H <= reached[1] <= reached[2] <= reached[3] <= reached[4]
    assert reached[2] < ONSET_H + 4  # le diagnostic BPFO est confirmé 3 fois sur 4
    assert reached[3] == pytest.approx(ONSET_H + GROWTH_H * np.log(2), abs=1.5)  # niveau x2
    assert reached[4] == pytest.approx(ONSET_H + GROWTH_H * np.log(4), abs=1.5)  # niveau x4
    assert h["stage"].iloc[-1] == 4


def test_healthy_bearings_stay_normal(ims_fleet):
    for asset_id in ("ims2-p2", "ims2-p3", "ims2-p4"):
        h = fleet.history(asset_id)
        assert h["stage"].max() == 0
        assert not h["alarm"].any()


def test_status_only_sees_the_past(ims_fleet):
    early = fleet.status("ims2-p1", at="2004-02-13T12:00:00")
    assert early["level"] == "normal"
    assert early["first_alarm"] is None and early["diagnosis"] is None

    late = fleet.status("ims2-p1")
    assert late["level"] == "danger"
    assert late["diagnosis"] == "BPFO" and late["diagnosis_label"] == "Bague extérieure"
    assert late["first_alarm"] < late["at"]


def test_replay_before_the_first_measurement_is_rejected(ims_fleet):
    with pytest.raises(ValueError, match="aucune mesure avant"):
        fleet.status("ims2-p1", at="2004-01-01T00:00:00")


def test_degradation_reports_stage_and_doubling_time(ims_fleet):
    deg = fleet.degradation("ims2-p1", at="2004-02-14T09:02:39")  # 46,5 h de service
    assert deg["stage"] == 3 and deg["label"] == "Défaut évolutif"
    assert 2 <= deg["level_vs_baseline"] < 4
    assert deg["doubling_time_h"] == pytest.approx(GROWTH_H * np.log(2), rel=0.25)
    assert deg["since"] == deg["stages_reached"][3]


def test_trend_can_be_downsampled(ims_fleet):
    full = fleet.trend("ims2-p1")
    assert len(full) == N_SNAPSHOTS
    short = fleet.trend("ims2-p1", columns=["rms"], max_points=50)
    assert len(short) <= 50
    assert list(short.columns) == ["timestamp", "hours", "rms"]
    assert short["timestamp"].iloc[-1] == full["timestamp"].iloc[-1]


def test_report_combines_diagnosis_and_monitoring(ims_snapshot):
    text = fleet.report("ims2-p1")
    assert text.startswith("# Rapport de diagnostic vibratoire : Essai 2, palier 1")
    assert "Défaut de bague extérieure (BPFO)" in text
    surveillance = text.split("## Surveillance", 1)[1]
    assert "Stade de dégradation : 4, danger" in surveillance
    assert text.rstrip().endswith("avant intervention._")
