"""Serveur MCP, appelé en mémoire comme le ferait un client (Claude Desktop, agent)."""

import asyncio

import pytest
from mcp import Client

from scripts.download_data import DEMO, make_demo
from vibro.mcp_server import mcp

TOOLS = {"list_assets", "asset_status", "get_trend", "diagnose_bearing", "bearing_fault_frequencies",
         "degradation_assessment", "maintenance_report", "analyze_signal_file"}


def _list_tools():
    async def run():
        async with Client(mcp) as client:
            return (await client.list_tools()).tools

    return {tool.name: tool for tool in asyncio.run(run())}


def _call(name, arguments=None):
    async def run():
        async with Client(mcp) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def _error_text(result):
    assert result.is_error
    return result.content[0].text


def test_tools_publish_described_schemas():
    tools = _list_tools()
    assert set(tools) == TOOLS
    props = tools["bearing_fault_frequencies"].input_schema["properties"]
    assert "Rexnord ZA-2115" in props["bearing"]["enum"]
    assert props["rpm"]["description"]
    assert set(tools["get_trend"].input_schema["properties"]["indicator"]["enum"]) >= {"rms", "anomaly_score"}


def test_fault_frequencies():
    result = _call("bearing_fault_frequencies", {"bearing": "Rexnord ZA-2115", "rpm": 2000})
    assert not result.is_error
    freqs = result.structured_content["frequencies_hz"]
    assert freqs["BPFO"] == pytest.approx(236.4, abs=0.1)
    assert freqs["FTF"] == pytest.approx(14.8, abs=0.1)


def test_invalid_arguments_are_rejected():
    assert _call("bearing_fault_frequencies", {"bearing": "SKF 9999", "rpm": 2000}).is_error
    assert _call("bearing_fault_frequencies", {"bearing": "SKF 6317", "rpm": -5}).is_error


def test_fleet_tools(ims_fleet):
    assets = _call("list_assets").structured_content["result"]
    assert [a["asset_id"] for a in assets] == ["ims2-p1", "ims2-p2", "ims2-p3", "ims2-p4"]
    assert assets[0]["stage"] == 4 and assets[0]["diagnosis"] == "BPFO"

    trend = _call("get_trend", {"asset_id": "ims2-p1", "indicator": "rms", "max_points": 20}).structured_content
    assert len(trend["values"]) <= 20 and len(trend["values"]) == len(trend["timestamps"])

    deg = _call("degradation_assessment", {"asset_id": "ims2-p1", "at": "2004-02-13T12:00:00"})
    assert deg.structured_content["stage"] == 0


def test_errors_reach_the_client_with_their_message(ims_fleet):
    assert "équipement inconnu" in _error_text(_call("asset_status", {"asset_id": "K999"}))
    assert "aucune mesure avant" in _error_text(_call("asset_status", {"asset_id": "ims2-p1", "at": "1999-01-01"}))


def test_signal_file_must_stay_inside_the_data_folder(data_root):
    args = {"sampling_rate_hz": 12000, "rpm": 1797, "bearing": "SKF 6205-2RS"}
    assert "chemin refusé" in _error_text(_call("analyze_signal_file", {"path": "../secret.csv", **args}))
    assert "fichier introuvable" in _error_text(_call("analyze_signal_file", {"path": "absent.csv", **args}))


def test_demo_signal_file_is_diagnosed(data_root):
    make_demo(data_root)
    result = _call("analyze_signal_file", {
        "path": DEMO["path"].as_posix(), "sampling_rate_hz": DEMO["fs"], "rpm": DEMO["rpm"],
        "bearing": DEMO["bearing"], "units": "m/s2",
    })
    assert not result.is_error
    content = result.structured_content
    assert content["verdict"]["fault"] == "BPFO"
    assert content["iso"]["zone"] in "ABCD"
    assert "spectra" not in content  # résultat condensé pour un LLM

    wrong_column = _call("analyze_signal_file", {
        "path": DEMO["path"].as_posix(), "sampling_rate_hz": DEMO["fs"], "rpm": DEMO["rpm"],
        "bearing": DEMO["bearing"], "column": "vitesse",
    })
    assert "colonne absente" in _error_text(wrong_column)


def test_report_tool_returns_markdown(ims_snapshot):
    result = _call("maintenance_report", {"asset_id": "ims2-p1"})
    assert not result.is_error
    assert result.content[0].text.startswith("# Rapport de diagnostic vibratoire")
