"""Frequences caracteristiques de defauts de roulement et severite ISO 20816-3.

Les formules suivent Randall, *Vibration-based Condition Monitoring* (Wiley, 2011).
ATTENTION : la geometrie d'un roulement doit etre verifiee contre la fiche
constructeur avant tout usage terrain. Un nombre de billes ou un diametre de
bille errone decale toutes les frequences de defaut.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Bearing:
    """Geometrie d'un roulement.

    Attributes:
        name: designation constructeur (ex. "SKF 6205-2RS").
        n_balls: nombre d'elements roulants Z (par rangee pour un double rangee).
        ball_diameter_mm: diametre d'un element roulant d.
        pitch_diameter_mm: diametre primitif D.
        contact_angle_deg: angle de contact alpha (0 pour un roulement rigide a billes).
        source: d'ou vient la geometrie (fiche constructeur, publication...).
    """

    name: str
    n_balls: int
    ball_diameter_mm: float
    pitch_diameter_mm: float
    contact_angle_deg: float = 0.0
    source: str = ""

    @property
    def ratio(self) -> float:
        """d/D * cos(alpha)."""
        return (self.ball_diameter_mm / self.pitch_diameter_mm) * math.cos(
            math.radians(self.contact_angle_deg)
        )


INCH = 25.4

CATALOG: dict[str, Bearing] = {
    # Roulements des bancs d'essai publics utilises pour la validation.
    "SKF 6205-2RS": Bearing(
        "SKF 6205-2RS", n_balls=9, ball_diameter_mm=0.3126 * INCH, pitch_diameter_mm=1.537 * INCH,
        source="CWRU Bearing Data Center, côté entraînement (drive end)",
    ),
    "SKF 6203-2RS": Bearing(
        "SKF 6203-2RS", n_balls=8, ball_diameter_mm=0.2656 * INCH, pitch_diameter_mm=1.122 * INCH,
        source="CWRU Bearing Data Center, côté ventilateur (fan end)",
    ),
    "Rexnord ZA-2115": Bearing(
        "Rexnord ZA-2115", n_balls=16, ball_diameter_mm=0.331 * INCH,
        pitch_diameter_mm=2.815 * INCH, contact_angle_deg=15.17,
        source="Banc IMS (Univ. Cincinnati) : Qiu et al., J. Sound Vib. 289 (2006)",
    ),
    # Geometries indicatives des equipements de demonstration -- A VERIFIER au catalogue.
    "SKF 6317": Bearing("SKF 6317", n_balls=8, ball_diameter_mm=34.93, pitch_diameter_mm=132.5,
                        source="indicative, à vérifier"),
    "SKF 6203": Bearing("SKF 6203", n_balls=8, ball_diameter_mm=6.75, pitch_diameter_mm=28.50,
                        source="indicative, à vérifier"),
}
# Alias historique (v1) : meme geometrie que le roulement CWRU.
CATALOG["SKF 6205"] = CATALOG["SKF 6205-2RS"]


def fault_frequencies(bearing: Bearing, shaft_speed_hz: float) -> dict[str, float]:
    """Retourne BPFO, BPFI, BSF et FTF en Hz pour une vitesse d'arbre donnee.

    BSF est la frequence de rotation propre de la bille. Un ecaillage de bille
    frappe les deux bagues a chaque tour de bille : en pratique, c'est 2 x BSF
    qui ressort du spectre d'enveloppe (voir `FAULT_FAMILIES`).
    """
    fr = shaft_speed_hz
    z = bearing.n_balls
    k = bearing.ratio
    return {
        "BPFO": (z / 2) * fr * (1 - k),
        "BPFI": (z / 2) * fr * (1 + k),
        "BSF": (bearing.pitch_diameter_mm / (2 * bearing.ball_diameter_mm)) * fr * (1 - k**2),
        "FTF": (fr / 2) * (1 - k),
    }


def fault_orders(bearing: Bearing) -> dict[str, float]:
    """Ordres (multiples de fr) des frequences de defaut."""
    return fault_frequencies(bearing, 1.0)


# Familles de defaut recherchees dans le spectre d'enveloppe :
# (frequence fondamentale exprimee depuis fault_frequencies, multiplicateur, libelle)
FAULT_FAMILIES = {
    "BPFO": ("BPFO", 1.0, "Bague extérieure"),
    "BPFI": ("BPFI", 1.0, "Bague intérieure"),
    "BSF": ("BSF", 2.0, "Élément roulant"),
}


def family_fundamentals(bearing: Bearing, shaft_speed_hz: float) -> dict[str, float]:
    """Fondamentale de chaque famille de defaut (2 x BSF pour les billes)."""
    freqs = fault_frequencies(bearing, shaft_speed_hz)
    return {fam: freqs[base] * mult for fam, (base, mult, _) in FAULT_FAMILIES.items()}


# ISO 20816-3 (machines industrielles > 15 kW) : limites de zone en vitesse
# vibratoire efficace (mm/s, bande 10-1000 Hz) selon le groupe de machine et la
# fondation. Groupe 1 : > 300 kW ; groupe 2 : 15-300 kW.
ISO_20816_3_LIMITS = {
    ("1", "rigide"): (2.3, 4.5, 7.1),
    ("1", "souple"): (3.5, 7.1, 11.0),
    ("2", "rigide"): (1.4, 2.8, 4.5),
    ("2", "souple"): (2.3, 4.5, 7.1),
}
ISO_ADVICE = {
    "A": "Bon : surveillance normale",
    "B": "Acceptable : surveillance rapprochée",
    "C": "Alerte : intervention à planifier",
    "D": "Danger : arrêt à envisager",
}


def iso_zone(velocity_rms_mm_s: float, group: str = "1", foundation: str = "rigide") -> tuple[str, str]:
    """Classe une vitesse vibratoire RMS dans les zones ISO 20816-3.

    Args:
        velocity_rms_mm_s: vitesse vibratoire efficace en mm/s (bande 10-1000 Hz).
        group: "1" (> 300 kW) ou "2" (15-300 kW).
        foundation: "rigide" ou "souple".

    Returns:
        Couple (zone, recommandation).
    """
    if not math.isfinite(velocity_rms_mm_s) or velocity_rms_mm_s < 0:
        raise ValueError("valeur de vitesse vibratoire invalide")
    ab, bc, cd = ISO_20816_3_LIMITS[(group, foundation)]
    zone = "A" if velocity_rms_mm_s < ab else "B" if velocity_rms_mm_s < bc else "C" if velocity_rms_mm_s < cd else "D"
    return zone, ISO_ADVICE[zone]


def match_peak(
    peak_hz: float,
    bearing: Bearing,
    shaft_speed_hz: float,
    tolerance: float = 0.02,
    max_harmonic: int = 3,
) -> tuple[str, int, float] | None:
    """Cherche a quel defaut (et quelle harmonique) correspond un pic spectral.

    Returns:
        (nom_defaut, rang_harmonique, erreur_relative) ou None si aucune correspondance.
    """
    best: tuple[str, int, float] | None = None
    for name, f0 in fault_frequencies(bearing, shaft_speed_hz).items():
        for harmonic in range(1, max_harmonic + 1):
            expected = harmonic * f0
            if expected <= 0:
                continue
            error = abs(peak_hz - expected) / expected
            if error <= tolerance and (best is None or error < best[2]):
                best = (name, harmonic, error)
    return best
