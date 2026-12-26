"""API de la console (FastAPI), sans le pont MCP."""

import pytest
from fastapi.testclient import TestClient

from vibro.web.app import app

ASSETS = ["ims2-p1", "ims2-p2", "ims2-p3", "ims2-p4"]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("VIBRO_NO_MCP", "1")
    with TestClient(app) as c:
        yield c


def test_console_page_and_assets_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "<html" in page.text.lower()
    for asset in ("/static/js/app.js", "/static/js/charts.js", "/static/css/app.css", "/static/fonts/fonts.css"):
        assert client.get(asset).status_code == 200, asset


def test_meta_exposes_the_rules(client):
    meta = client.get("/api/meta").json()
    assert meta["threshold_db"] == 10.5
    assert set(meta["stages"]) == {"0", "1", "2", "3", "4"}
    assert meta["families"]["BSF"]["multiple"] == 2.0
    assert meta["mcp"] == {"available": False, "error": "désactivé (VIBRO_NO_MCP=1)"}


def test_without_data_the_api_says_what_to_do(client, data_root):
    assert client.get("/api/tests").json() == []
    response = client.get("/api/fleet", params={"test": 2})
    assert response.status_code == 409
    assert "download_data.py" in response.json()["detail"]


def test_fleet_and_trend(client, ims_fleet):
    tests = client.get("/api/tests").json()
    assert [t["test"] for t in tests] == [2]
    assert len(tests[0]["timestamps"]) == 400

    rows = client.get("/api/fleet", params={"test": 2}).json()
    assert [r["asset_id"] for r in rows] == ASSETS
    assert rows[0]["degradation"]["stage"] == 4

    trend = client.get("/api/assets/ims2-p1/trend").json()
    assert {len(v) for v in trend["series"].values()} == {400}
    assert trend["danger_rms"] == pytest.approx(4 * trend["baseline_rms"])


def test_errors_map_to_http_status_codes(client, ims_fleet):
    assert client.get("/api/assets/K999/trend").status_code == 404
    assert client.get("/api/assets/ims2-p1/trend", params={"at": "1999-01-01"}).status_code == 400
    missing = client.get("/api/assets/ims2-p1/diagnosis", params={"at": "2004-02-13T12:00:00"})
    assert missing.status_code == 409
    assert "signal brut" in missing.json()["detail"]


def test_diagnosis_from_the_raw_block(client, ims_snapshot):
    result = client.get("/api/assets/ims2-p1/diagnosis").json()
    assert result["verdict"]["fault"] == "BPFO"
    assert set(result["spectra"]) == {"kurtogram", "cpw"}
    assert set(result["waveform"]["views"]) == {"kurtogram", "cpw"}
    assert result["kurtogram"]["best"]["high"] > result["kurtogram"]["best"]["low"]

    report = client.get("/api/assets/ims2-p1/report")
    assert report.status_code == 200
    assert "## Surveillance" in report.text


def test_validation_results_are_served(client):
    validation = client.get("/api/validation").json()
    assert validation["cwru"]["threshold_db"] == 10.5
    assert "windows" not in validation["cwru"]["rows"][0]
    assert validation["ims"] is not None and validation["calibration"] is not None
