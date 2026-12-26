"""Scripts en ligne de commande : signal de démonstration, diagnostic CSV, entraînement."""

import json
import re

import pandas as pd

from scripts import diagnose, download_data, train_detector
from vibro.anomaly import AnomalyDetector


def test_demo_signal_is_reproducible(tmp_path):
    download_data.main(["--demo", "--root", str(tmp_path / "a")])
    download_data.main(["--demo", "--root", str(tmp_path / "b")])
    first = (tmp_path / "a" / download_data.DEMO["path"]).read_bytes()
    assert first == (tmp_path / "b" / download_data.DEMO["path"]).read_bytes()
    table = pd.read_csv(tmp_path / "a" / download_data.DEMO["path"])
    assert list(table.columns) == ["time", "acceleration"]
    assert len(table) == int(download_data.DEMO["fs"] * download_data.DEMO["duration_s"])


def test_diagnose_cli_writes_report_and_json(tmp_path, capsys):
    csv = download_data.make_demo(tmp_path)
    common = [str(csv), "--fs", "12000", "--rpm", "1797", "--bearing", "SKF 6205-2RS", "--units", "m/s2"]

    diagnose.main([*common, "--asset", "Banc démo", "--out", str(tmp_path / "rapport.md")])
    report = (tmp_path / "rapport.md").read_text(encoding="utf-8")
    assert report.startswith("# Rapport de diagnostic vibratoire : Banc démo")
    assert "BPFO" in report
    assert "confiance forte ->" in capsys.readouterr().out  # une ligne de synthèse quand --out est donné

    diagnose.main([*common, "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["verdict"]["fault"] == "BPFO"
    assert result["iso"]["zone"] in "ABCD"


def test_train_detector_cli(tmp_path, capsys):
    out = tmp_path / "K201.joblib"
    train_detector.main(["--windows", "40", "--out", str(out)])
    printed = capsys.readouterr().out
    assert "20/20 fenêtres BPFO signalées" in printed
    assert int(re.search(r"(\d+)/20 fenêtres saines signalées", printed).group(1)) <= 2
    assert AnomalyDetector.load(out).threshold is not None
