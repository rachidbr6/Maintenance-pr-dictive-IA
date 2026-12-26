"""Console de surveillance vibratoire (FastAPI + page statique).

    python -m vibro.web            # http://127.0.0.1:8050

La console rejoue les essais de vie IMS comme un parc en service : un curseur
fixe l'instant d'observation, on ne voit que le passe. La page "Outils MCP"
interroge le serveur MCP du depot par une vraie session stdio, comme le ferait
un assistant (Claude Desktop, IDE...).
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from vibro import fleet
from vibro.bearings import FAULT_FAMILIES
from vibro.diagnosis import THRESHOLD_DB
from vibro.rul import DANGER_FACTOR

STATIC = Path(__file__).parent / "static"
RESULTS = Path(os.environ.get("VIBRO_RESULTS", Path(__file__).resolve().parents[2] / "results"))


def _clean(obj: Any) -> Any:
    """JSON strict : NaN/inf -> None, numpy -> python."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return f if math.isfinite(f) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj


class McpBridge:
    """Session MCP persistante vers `python -m vibro.mcp_server` (stdio)."""

    def __init__(self) -> None:
        self._client = None
        self._stack = None
        self._lock = asyncio.Lock()
        self.error: str | None = None

    async def start(self) -> None:
        from contextlib import AsyncExitStack

        from mcp import Client, StdioServerParameters

        params = StdioServerParameters(command=sys.executable, args=["-m", "vibro.mcp_server"],
                                       env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])})
        self._stack = AsyncExitStack()
        try:
            self._client = await self._stack.enter_async_context(Client(params))
        except Exception as exc:  # la console reste utilisable sans MCP
            self.error = f"{type(exc).__name__}: {exc}"
            self._client = None

    @property
    def available(self) -> bool:
        return self._client is not None

    async def stop(self) -> None:
        if self._stack:
            await self._stack.aclose()

    async def tools(self) -> list[dict]:
        if not self._client:
            raise HTTPException(503, f"serveur MCP indisponible : {self.error}")
        async with self._lock:
            result = await self._client.list_tools()
        return [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in result.tools]

    async def call(self, name: str, arguments: dict) -> dict:
        if not self._client:
            raise HTTPException(503, f"serveur MCP indisponible : {self.error}")
        async with self._lock:
            result = await self._client.call_tool(name, arguments)
        texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
        return {"is_error": bool(result.is_error), "structured": result.structured_content, "text": texts}


bridge = McpBridge()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.environ.get("VIBRO_NO_MCP") == "1":
        bridge.error = "désactivé (VIBRO_NO_MCP=1)"
    else:
        await bridge.start()
    yield
    await bridge.stop()


app = FastAPI(title="Console de surveillance vibratoire", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'\"")) from exc
    except FileNotFoundError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/meta")
def meta() -> dict:
    """Constantes affichees par la console (stades, familles, seuils)."""
    return {
        "stages": {str(k): {"label": label, "action": action} for k, (label, action) in fleet.STAGES.items()},
        "families": {k: {"label": v[2], "multiple": v[1]} for k, v in FAULT_FAMILIES.items()},
        "threshold_db": THRESHOLD_DB,
        "baseline_hours": fleet.BASELINE_HOURS,
        "growing_factor": fleet.GROWING_FACTOR,
        "danger_factor": DANGER_FACTOR,
        "mcp": {"available": bridge.available, "error": bridge.error},
    }


@app.get("/api/tests")
def tests() -> list[dict]:
    out = []
    for test in (2, 1):
        assets = [a for a in fleet.available_assets() if a.test == test]
        if not assets:
            continue
        h = fleet.history(assets[0].asset_id)
        out.append({
            "test": test,
            "label": f"Essai {test}",
            "start": h["timestamp"].iloc[0].isoformat(),
            "end": h["timestamp"].iloc[-1].isoformat(),
            "timestamps": [t.isoformat() for t in h["timestamp"]],
            "assets": [a.asset_id for a in assets],
        })
    return out


@app.get("/api/fleet")
def fleet_status(test: int = 2, at: str | None = None) -> JSONResponse:
    assets = [a for a in fleet.available_assets() if a.test == test]
    if not assets:
        raise HTTPException(409, "données IMS absentes : voir scripts/download_data.py")
    return JSONResponse(_clean([_guard(fleet.status, a.asset_id, at) for a in assets]))


@app.get("/api/assets/{asset_id}/trend")
def asset_trend(asset_id: str, at: str | None = None) -> JSONResponse:
    df = _guard(fleet.trend, asset_id, None, at)
    full = fleet.history(asset_id)
    cols = {c: df[c].tolist() for c in ("hours", "rms", "hi", "kurtosis", "bpfo_level", "bpfi_level",
                                         "bsf_level", "anomaly_score", "stage")}
    cols["timestamp"] = [t.isoformat() for t in df["timestamp"]]
    cols["alarm"] = [bool(v) for v in df["alarm"]]
    cols["is_anomaly"] = [bool(v) for v in df["is_anomaly"]]
    cols["verdict"] = df["verdict"].tolist()
    cols["diagnosis"] = df["diagnosis"].tolist()
    return JSONResponse(_clean({
        "asset_id": asset_id,
        "duration_h": float(full["hours"].iloc[-1]),
        "start": full["timestamp"].iloc[0].isoformat(),
        "baseline_rms": full.attrs["baseline_rms"],
        "growing_rms": full.attrs["growing_rms"],
        "danger_rms": full.attrs["danger_rms"],
        "threshold": full.attrs["threshold"],
        "baseline_hours": fleet.BASELINE_HOURS,
        "series": cols,
    }))


@app.get("/api/assets/{asset_id}/diagnosis")
def asset_diagnosis(asset_id: str, at: str | None = None) -> JSONResponse:
    result = _guard(fleet.diagnose_asset, asset_id, at, include_spectra=True)
    kg = result.pop("kurtogram")
    result["kurtogram"] = {"levels": kg["levels"], "best": kg["best"]}
    result["families"] = {k: {"label": v[2]} for k, v in FAULT_FAMILIES.items()}
    return JSONResponse(_clean(result))


@app.get("/api/assets/{asset_id}/report", response_class=PlainTextResponse)
def asset_report(asset_id: str, at: str | None = None) -> str:
    return _guard(fleet.report, asset_id, at)


def _load(name: str) -> dict | None:
    path = RESULTS / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


@app.get("/api/validation")
def validation() -> JSONResponse:
    cwru = _load("cwru_benchmark.json")
    if cwru:
        for row in cwru["rows"]:
            row.pop("windows", None)
    return JSONResponse(_clean({"cwru": cwru, "ims": _load("ims_benchmark.json"),
                                "calibration": _load("threshold_calibration.json")}))


class ToolCall(BaseModel):
    name: str
    arguments: dict = {}


@app.get("/api/mcp/tools")
async def mcp_tools() -> list[dict]:
    return await bridge.tools()


@app.post("/api/mcp/call")
async def mcp_call(call: ToolCall) -> JSONResponse:
    return JSONResponse(_clean(await bridge.call(call.name, call.arguments)))
