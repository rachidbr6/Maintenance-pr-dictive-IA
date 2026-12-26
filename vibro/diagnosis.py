"""Diagnostic vibratoire de niveau 2 : quel defaut, sur quel organe, a quel point.

Chaine pour un bloc de signal brut :
  1. indicateurs temporels (+ vitesse ISO 20816-3 si l'unite est connue) ;
  2. deux spectres d'enveloppe au carre :
       - bande choisie par kurtogramme (la resonance la plus impulsionnelle),
       - signal blanchi par cepstre (aucun parametre) ;
  3. pour chaque famille de defaut (BPFO, BPFI, 2 x BSF), emergence des trois
     premieres harmoniques au-dessus du plancher local ;
  4. verdict : la famille la mieux etayee, si son score depasse le seuil.

Le seuil a ete fixe sur des signaux synthetiques sains (voir
`scripts/calibrate_threshold.py`), avant toute evaluation sur donnees reelles.
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np

from vibro.bearings import FAULT_FAMILIES, Bearing, family_fundamentals, fault_frequencies, iso_zone, match_peak
from vibro.signal import (
    cepstral_prewhitening,
    family_score,
    harmonic_snr,
    kurtogram,
    squared_envelope_spectrum,
    time_domain_features,
    top_peaks,
    velocity_rms_mm_s,
)

# Score minimal (dB) pour nommer un defaut. Taux de fausse alarme vise : ~1 %
# par bloc sur signaux sains synthetiques (scripts/calibrate_threshold.py).
THRESHOLD_DB = 10.5
G = 9.80665

FAULT_TITLES = {
    "BPFO": "Défaut de bague extérieure",
    "BPFI": "Défaut de bague intérieure",
    "BSF": "Défaut d'élément roulant",
}

RECOMMENDATIONS = {
    "BPFO": (
        "Écaillage probable de la bague extérieure. Planifier le remplacement du roulement "
        "au prochain arrêt programmé, vérifier l'alignement et le serrage du palier, "
        "et resserrer la surveillance (une mesure par jour)."
    ),
    "BPFI": (
        "Écaillage probable de la bague intérieure. Ce défaut évolue souvent plus vite : "
        "planifier le remplacement sans attendre, contrôler l'ajustement sur l'arbre."
    ),
    "BSF": (
        "Défaut probable d'un élément roulant. Contrôler la lubrification et la "
        "contamination du lubrifiant, planifier le remplacement du roulement."
    ),
}


def _confidence(margin_db: float) -> str:
    if margin_db >= 8.0:
        return "forte"
    if margin_db >= 3.0:
        return "moyenne"
    return "faible"


def _analyze_spectrum(freqs, amps, fundamentals: dict[str, float]) -> dict:
    families = {}
    for fam, f0 in fundamentals.items():
        rows = harmonic_snr(freqs, amps, f0, harmonics=3)
        families[fam] = {"fundamental_hz": f0, "harmonics": rows, "score_db": family_score(rows)}
    best = max(families, key=lambda f: families[f]["score_db"])
    return {"families": families, "best_family": best, "best_score_db": families[best]["score_db"]}


def _sidebands(freqs, amps, center: float, spacing: float, tolerance: float = 0.02) -> dict:
    """Emergence des bandes laterales a +/- spacing autour d'une raie."""
    out = {}
    for sign, label in ((-1, "inferieure"), (1, "superieure")):
        rows = harmonic_snr(freqs, amps, center + sign * spacing, harmonics=1, tolerance=tolerance)
        out[label] = rows[0]
    return out


def diagnose(
    signal: np.ndarray,
    fs: float,
    bearing: Bearing,
    shaft_speed_hz: float,
    *,
    units: str | None = None,
    iso_group: str = "1",
    iso_foundation: str = "rigide",
    threshold_db: float = THRESHOLD_DB,
    include_spectra: bool = False,
) -> dict:
    """Diagnostic complet d'un bloc de signal brut.

    Args:
        signal: acceleration brute.
        fs: frequence d'echantillonnage (Hz).
        bearing: geometrie du roulement surveille.
        shaft_speed_hz: vitesse d'arbre au moment de l'acquisition.
        units: "m/s2", "g" ou None (unite inconnue : pas de zone ISO).
        include_spectra: joindre les spectres (pour l'affichage).
    """
    x = np.asarray(signal, dtype=float)
    fundamentals = family_fundamentals(bearing, shaft_speed_hz)
    f_max = max(fundamentals.values())
    fmax_view = 3.6 * f_max

    indicators = time_domain_features(x)
    iso = None
    if units in ("m/s2", "g"):
        acc = x * (G if units == "g" else 1.0)
        v = velocity_rms_mm_s(acc, fs)
        zone, advice = iso_zone(v, iso_group, iso_foundation)
        iso = {"velocity_rms_mm_s": v, "zone": zone, "advice": advice, "group": iso_group,
               "foundation": iso_foundation}

    kg = kurtogram(x, fs, min_bandwidth_hz=3.2 * f_max)
    band = (kg["best"]["low"], kg["best"]["high"])
    f_kg, a_kg = squared_envelope_spectrum(x, fs, band_hz=band, fmax_hz=fmax_view)
    f_cpw, a_cpw = squared_envelope_spectrum(cepstral_prewhitening(x), fs, fmax_hz=fmax_view)

    methods = {
        "kurtogram": {"label": "Bande choisie par kurtogramme", "band_hz": list(band),
                      "kurtosis": kg["best"]["kurtosis"], **_analyze_spectrum(f_kg, a_kg, fundamentals)},
        "cpw": {"label": "Blanchiment cepstral", "band_hz": [0.0, fs / 2],
                **_analyze_spectrum(f_cpw, a_cpw, fundamentals)},
    }
    method = max(methods, key=lambda m: methods[m]["best_score_db"])
    chosen = methods[method]
    family = chosen["best_family"]
    score = chosen["best_score_db"]
    detected = score >= threshold_db
    spectra = {"kurtogram": (f_kg, a_kg), "cpw": (f_cpw, a_cpw)}
    freqs, amps = spectra[method]

    evidence = None
    if detected:
        evidence = {"harmonics": chosen["families"][family]["harmonics"]}
        ff = fault_frequencies(bearing, shaft_speed_hz)
        if family == "BPFI":
            evidence["sidebands"] = {"spacing_hz": shaft_speed_hz,
                                     **_sidebands(freqs, amps, fundamentals["BPFI"], shaft_speed_hz)}
        elif family == "BSF":
            evidence["sidebands"] = {"spacing_hz": ff["FTF"],
                                     **_sidebands(freqs, amps, fundamentals["BSF"], ff["FTF"])}

    peaks = []
    for f_hz, amp in top_peaks(freqs, amps, n=8, min_hz=3.0, min_separation_hz=max(2.0, 0.02 * f_max)):
        hit = match_peak(f_hz, bearing, shaft_speed_hz, tolerance=0.02, max_harmonic=6)
        order = f_hz / shaft_speed_hz
        near_shaft = abs(order - round(order)) < 0.02 and round(order) >= 1
        label = f"{hit[0]} x{hit[1]}" if hit else (f"{round(order)} x fr" if near_shaft else None)
        peaks.append({"frequency_hz": f_hz, "amplitude": amp, "match": label})

    result = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "bearing": bearing.name,
        "shaft_speed_hz": shaft_speed_hz,
        "sampling_rate_hz": fs,
        "duration_s": len(x) / fs,
        "fault_frequencies_hz": fault_frequencies(bearing, shaft_speed_hz),
        "indicators": indicators,
        "iso": iso,
        "kurtogram_best": kg["best"],
        "methods": {k: {kk: vv for kk, vv in v.items()} for k, v in methods.items()},
        "chosen_method": method,
        "threshold_db": threshold_db,
        "verdict": {
            "fault": family if detected else None,
            "component": FAULT_FAMILIES[family][2] if detected else None,
            "score_db": score,
            "margin_db": score - threshold_db,
            "confidence": _confidence(score - threshold_db) if detected else None,
            "recommendation": RECOMMENDATIONS[family] if detected else None,
            "summary": (
                f"{FAULT_TITLES[family]} ({family}), confiance {_confidence(score - threshold_db)}"
                if detected else "Aucun défaut de roulement identifié"
            ),
        },
        "evidence": evidence,
        "peaks": peaks,
    }
    if include_spectra:
        result["spectra"] = {
            m: {"freqs": f.tolist(), "amps": a.tolist()} for m, (f, a) in spectra.items()
        }
        result["kurtogram"] = kg
    return result


def _fr(value: float, digits: int = 1) -> str:
    """Nombre a la francaise : virgule decimale, espace fine insecable pour les milliers."""
    text = f"{value:,.{digits}f}"
    return text.replace(",", "\u202f").replace(".", ",")


def _when(stamp: str) -> str:
    return stamp.replace("T", " ")[:19]


def report_markdown(result: dict, asset: str = "Équipement", when: str | None = None) -> str:
    """Rapport d'intervention lisible, a partir du resultat de `diagnose`."""
    v = result["verdict"]
    ff = result["fault_frequencies_hz"]
    ind = result["indicators"]
    fr = result["shaft_speed_hz"]
    lines = [
        f"# Rapport de diagnostic vibratoire : {asset}",
        "",
        f"- Acquisition : {_when(when)}" if when else f"- Analyse : {_when(result['generated_at'])} (UTC)",
        f"- Roulement : {result['bearing']}",
        f"- Vitesse d'arbre : {_fr(fr, 2)} Hz ({_fr(fr * 60, 0)} tr/min)",
        f"- Bloc analysé : {_fr(result['duration_s'], 2)} s à {_fr(result['sampling_rate_hz'], 0)} Hz",
        "",
        "## Verdict",
        "",
        f"**{v['summary']}**, score {_fr(v['score_db'])} dB pour un seuil de {_fr(result['threshold_db'])} dB.",
        "",
    ]
    if v["fault"]:
        lines += [v["recommendation"], "", "## Preuves", "",
                  "| Harmonique | Attendue (Hz) | Trouvée (Hz) | Émergence (dB) |", "|---|---|---|---|"]
        for row in result["evidence"]["harmonics"]:
            found = _fr(row["found_hz"]) if row["found_hz"] is not None else "-"
            lines.append(f"| {row['harmonic']} | {_fr(row['expected_hz'])} | {found} | {_fr(row['snr_db'])} |")
        sb = result["evidence"].get("sidebands")
        if sb:
            lines += ["", f"Bandes latérales à ±{_fr(sb['spacing_hz'])} Hz : "
                      f"{_fr(sb['inferieure']['snr_db'])} dB et {_fr(sb['superieure']['snr_db'])} dB."]
        lines.append("")
    method = result["methods"][result["chosen_method"]]
    lines += [
        "## Mesures",
        "",
        f"- RMS : {_fr(ind['rms'], 4)} ; kurtosis : {_fr(ind['kurtosis'], 2)} ; "
        f"facteur de crête : {_fr(ind['crest_factor'], 2)}",
        f"- Méthode retenue : {method['label']} ({_fr(method['band_hz'][0], 0)} à {_fr(method['band_hz'][1], 0)} Hz)",
        f"- Fréquences de défaut : BPFO {_fr(ff['BPFO'])} Hz, BPFI {_fr(ff['BPFI'])} Hz, "
        f"BSF {_fr(ff['BSF'])} Hz, FTF {_fr(ff['FTF'])} Hz",
    ]
    if result["iso"]:
        iso = result["iso"]
        lines.append(f"- Vitesse vibratoire : {_fr(iso['velocity_rms_mm_s'], 2)} mm/s, zone ISO 20816-3 "
                     f"{iso['zone']} ({iso['advice']})")
    lines += ["", "_Diagnostic automatique : à confirmer par un technicien avant intervention._", ""]
    return "\n".join(lines)
