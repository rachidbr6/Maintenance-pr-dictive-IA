"""Serveur MCP : les outils d'analyse vibratoire mis a disposition d'un LLM.

Le diagnostic vibratoire reste un savoir-faire rare. Ce serveur expose les
calculs du depot via le Model Context Protocol : un technicien formule sa
demande en langage naturel a l'assistant de son choix (Claude Desktop, un IDE,
un agent maison...), et le modele appelle ces outils. Les calculs restent
deterministes et locaux : le LLM orchestre et explique, il ne calcule rien et
aucun signal brut ne quitte la machine.

Lancement (stdio, pour un client MCP local) :
    python -m vibro.mcp_server
Ou en HTTP :
    python -m vibro.mcp_server --http --port 8765
"""

from __future__ import annotations

import argparse
import sys
from functools import wraps
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from vibro import fleet
from vibro.bearings import CATALOG, fault_frequencies, fault_orders
from vibro.config import DATA
from vibro.diagnosis import diagnose

INSTRUCTIONS = """\
Outils de surveillance et de diagnostic vibratoire de roulements.
Règles :
- Tous les chiffres viennent des outils : n'en invente aucun et cite les preuves
  (harmoniques trouvées, émergences en dB) quand tu annonces un défaut.
- Un diagnostic automatique se confirme par un technicien avant intervention.
- Pas de durée de vie résiduelle en heures : les projections se sont révélées
  peu fiables sur les essais de vie. Raisonne en stade de dégradation (0 à 4)
  et en fenêtre d'intervention, fournis par degradation_assessment.
- Les équipements de démonstration sont les roulements d'essais de vie publics
  du banc IMS (université de Cincinnati), rejoués comme un parc en service ; le
  paramètre `at` (ISO 8601) fixe l'instant d'observation.
"""

mcp = MCPServer("vibro-diagnostic", instructions=INSTRUCTIONS, version="2.0.0")

INDICATORS = {
    "rms": "valeur efficace de l'accélération",
    "kurtosis": "caractère impulsionnel (3 pour un bruit gaussien)",
    "crest_factor": "facteur de crête",
    "peak_to_peak": "amplitude crête à crête",
    "bpfo_level": "émergence BPFO (bague extérieure) dans l'enveloppe, en dB",
    "bpfi_level": "émergence BPFI (bague intérieure) dans l'enveloppe, en dB",
    "bsf_level": "émergence 2xBSF (élément roulant) dans l'enveloppe, en dB",
    "anomaly_score": "score Isolation Forest (négatif = anormal)",
}

AssetId = Annotated[str, Field(description='Identifiant de l\'équipement, par exemple "ims2-p1" (voir list_assets).')]
At = Annotated[
    str | None,
    Field(description="Instant d'observation ISO 8601, par exemple 2004-02-18T12:00:00. "
                      "Par défaut : la dernière mesure."),
]
Indicator = Annotated[
    Literal["rms", "kurtosis", "crest_factor", "peak_to_peak", "bpfo_level", "bpfi_level", "bsf_level",
            "anomaly_score"],
    Field(description="Indicateur à tracer."),
]
BearingName = Annotated[
    Literal[tuple(sorted(CATALOG))],
    Field(description="Désignation du roulement dans le catalogue (ressource catalog://bearings)."),
]
Rpm = Annotated[float, Field(gt=0, le=100_000, description="Vitesse de rotation de l'arbre, en tr/min.")]


def _round(obj):
    """4 chiffres significatifs : assez pour raisonner, sans bruit numerique pour le LLM."""
    if isinstance(obj, float):
        return float(f"{obj:.4g}") if np.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _round(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round(v) for v in obj]
    return obj


def _friendly(fn):
    """Erreurs attendues (identifiant inconnu, date hors essai, fichier refuse...) renvoyees au
    client avec leur message, sans trace d'appel cote serveur ; resultats arrondis."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return _round(fn(*args, **kwargs))
        except (KeyError, ValueError, FileNotFoundError) as exc:
            raise ToolError(str(exc.args[0]) if exc.args else str(exc)) from exc

    return wrapper


def _condensed(result: dict) -> dict:
    """Resultat de diagnostic sans les spectres, lisible par un LLM."""
    method = result["methods"][result["chosen_method"]]
    return {
        "snapshot": result.get("snapshot"),
        "bearing": result["bearing"],
        "verdict": result["verdict"],
        "evidence": result["evidence"],
        "method": {"name": method["label"], "band_hz": method["band_hz"]},
        "family_scores_db": {f: v["score_db"] for f, v in method["families"].items()},
        "threshold_db": result["threshold_db"],
        "indicators": result["indicators"],
        "fault_frequencies_hz": result["fault_frequencies_hz"],
        "top_envelope_peaks": [{"frequency_hz": p["frequency_hz"], "match": p["match"]} for p in result["peaks"]],
    }


@mcp.tool(structured_output=True)
@_friendly
def list_assets(at: At = None) -> list[dict]:
    """Liste les équipements surveillés avec leur niveau (normal, alerte, danger), leur stade et leur diagnostic."""
    out = []
    for asset in fleet.available_assets():
        st = fleet.status(asset.asset_id, at)
        out.append({
            "asset_id": st["asset_id"], "name": st["name"], "level": st["level"], "at": st["at"],
            "stage": st["degradation"]["stage"], "stage_label": st["degradation"]["label"],
            "first_alarm": st["first_alarm"], "diagnosis": st["diagnosis"], "diagnosis_label": st["diagnosis_label"],
        })
    return out


@mcp.tool(structured_output=True)
@_friendly
def asset_status(asset_id: AssetId, at: At = None) -> dict:
    """État détaillé d'un équipement : indicateurs, score d'anomalie, alarme, diagnostic confirmé et stade."""
    return fleet.status(asset_id, at)


@mcp.tool(structured_output=True)
@_friendly
def get_trend(
    asset_id: AssetId,
    indicator: Indicator = "rms",
    at: At = None,
    max_points: Annotated[int, Field(ge=10, le=1000, description="Nombre maximal de points renvoyés.")] = 120,
) -> dict:
    """Historique d'un indicateur jusqu'à l'instant d'observation, sous-échantillonné."""
    df = fleet.trend(asset_id, [indicator], at, max_points=max_points)
    return {
        "asset_id": asset_id,
        "indicator": indicator,
        "description": INDICATORS[indicator],
        "timestamps": [t.isoformat() for t in df["timestamp"]],
        "values": [float(v) for v in df[indicator]],
    }


@mcp.tool(structured_output=True)
@_friendly
def diagnose_bearing(asset_id: AssetId, at: At = None) -> dict:
    """Diagnostic du dernier bloc de signal brut d'un équipement : spectre d'enveloppe, familles de
    défaut BPFO / BPFI / 2xBSF, preuves (harmoniques, bandes latérales) et recommandation."""
    return _condensed(fleet.diagnose_asset(asset_id, at))


@mcp.tool(structured_output=True)
@_friendly
def bearing_fault_frequencies(bearing: BearingName, rpm: Rpm) -> dict:
    """Fréquences caractéristiques de défaut (BPFO, BPFI, BSF, FTF) d'un roulement du catalogue à une vitesse donnée."""
    b = CATALOG[bearing]
    freqs = fault_frequencies(b, rpm / 60)
    return {
        "bearing": b.name,
        "geometry": {"rolling_elements": b.n_balls, "ball_diameter_mm": b.ball_diameter_mm,
                     "pitch_diameter_mm": b.pitch_diameter_mm, "contact_angle_deg": b.contact_angle_deg,
                     "source": b.source},
        "shaft_hz": rpm / 60,
        "frequencies_hz": freqs,
        "orders": fault_orders(b),
        "note": "Un écaillage de bille ressort en général à 2 x BSF dans le spectre d'enveloppe.",
    }


@mcp.tool(structured_output=True)
@_friendly
def degradation_assessment(asset_id: AssetId, at: At = None) -> dict:
    """Stade de dégradation (0 normal, 1 anomalie, 2 défaut naissant, 3 défaut évolutif, 4 danger),
    date d'atteinte de chaque stade, tendance récente et action recommandée.

    Les stades 3 et 4 correspondent à un niveau global de 2 et 4 fois la référence de la machine.
    """
    return {"asset_id": asset_id, **fleet.degradation(asset_id, at)}


@mcp.tool()
@_friendly
def maintenance_report(asset_id: AssetId, at: At = None) -> str:
    """Rapport d'intervention en Markdown : verdict, preuves, mesures, stade de dégradation et action."""
    return fleet.report(asset_id, at)


@mcp.tool(structured_output=True)
@_friendly
def analyze_signal_file(
    path: Annotated[str, Field(description="Chemin du CSV, relatif au dossier de données (variable VIBRO_DATA).")],
    sampling_rate_hz: Annotated[float, Field(gt=0, description="Fréquence d'échantillonnage du signal, en Hz.")],
    rpm: Rpm,
    bearing: BearingName,
    column: Annotated[str, Field(description="Colonne contenant l'accélération.")] = "acceleration",
    units: Annotated[
        Literal["m/s2", "g"] | None,
        Field(description="Unité de l'accélération, pour situer la vibration dans les zones ISO 20816-3."),
    ] = None,
) -> dict:
    """Diagnostic d'un signal d'accélération enregistré en CSV dans le dossier de données."""
    import pandas as pd

    root = Path(DATA.root).resolve()
    target = (root / path).resolve()
    if root not in target.parents:
        raise ValueError("chemin refusé : le fichier doit se trouver dans le dossier de données")
    if not target.is_file():
        raise FileNotFoundError(f"fichier introuvable : {path}")
    table = pd.read_csv(target)
    if column not in table.columns:
        raise ValueError(f"colonne absente : {column} (colonnes : {', '.join(map(str, table.columns))})")
    signal = table[column].to_numpy(dtype=float)
    result = diagnose(signal, sampling_rate_hz, CATALOG[bearing], rpm / 60, units=units)
    out = _condensed(result)
    out["iso"] = result["iso"]
    return out


@mcp.resource("catalog://bearings")
def bearing_catalog() -> dict:
    """Catalogue des roulements connus et origine de leur géométrie."""
    return {name: {"rolling_elements": b.n_balls, "ball_diameter_mm": b.ball_diameter_mm,
                   "pitch_diameter_mm": b.pitch_diameter_mm, "contact_angle_deg": b.contact_angle_deg,
                   "source": b.source} for name, b in CATALOG.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--http", action="store_true", help="transport Streamable HTTP au lieu de stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    # Journaux lisibles sous Windows (la console n'est pas en UTF-8 par defaut).
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if args.http:
        mcp.run("streamable-http", host=args.host, port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
