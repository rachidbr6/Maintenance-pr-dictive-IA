"""Traitement du signal vibratoire : indicateurs, spectres, enveloppe, kurtogramme.

Ce module produit les indicateurs consommes par le detecteur d'anomalies
(niveau 1) et les spectres utilises par le diagnostic (niveau 2).
"""

from __future__ import annotations

import numpy as np
from scipy.signal import resample_poly

from vibro.bearings import Bearing, family_fundamentals

FEATURE_NAMES = [
    "rms",
    "kurtosis",
    "crest_factor",
    "peak_to_peak",
    "bpfo_level",
    "bpfi_level",
    "bsf_level",
]


# --------------------------------------------------------------------------- temps

def time_domain_features(signal: np.ndarray) -> dict[str, float]:
    """Indicateurs statistiques classiques sur une fenetre de signal.

    Le kurtosis vaut ~3 pour un signal gaussien ; une valeur > 6 signale des
    impulsions transitoires typiques d'un ecaillage de roulement.
    """
    x = np.asarray(signal, dtype=float)
    mean = float(np.mean(x))
    xc = x - mean
    rms = float(np.sqrt(np.mean(x**2)))
    sigma = float(np.std(x))
    kurtosis = float(np.mean(xc**4) / sigma**4) if sigma > 0 else 0.0
    skewness = float(np.mean(xc**3) / sigma**3) if sigma > 0 else 0.0
    peak = float(np.max(np.abs(x)))
    crest = peak / rms if rms > 0 else 0.0
    return {
        "rms": rms,
        "kurtosis": kurtosis,
        "crest_factor": crest,
        "peak_to_peak": float(np.ptp(x)),
        "peak": peak,
        "skewness": skewness,
    }


# ------------------------------------------------------------------------ spectres

def welch_amplitude(signal: np.ndarray, fs: float, seg_len: int) -> tuple[np.ndarray, np.ndarray]:
    """Spectre d'amplitude moyenne sur des segments de Hann recouvrants a 50 %."""
    x = np.asarray(signal, dtype=float)
    x = x - x.mean()
    seg_len = max(8, min(int(seg_len), len(x)))
    step = max(1, seg_len // 2)
    window = np.hanning(seg_len)
    acc = np.zeros(seg_len // 2 + 1)
    count = 0
    for start in range(0, len(x) - seg_len + 1, step):
        acc += np.abs(np.fft.rfft(x[start : start + seg_len] * window)) ** 2
        count += 1
    spec = np.sqrt(acc / count) * 2 / np.sum(window)
    return np.fft.rfftfreq(seg_len, d=1 / fs), spec


def spectrum(signal: np.ndarray, fs: float, n_avg: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """FFT monolaterale avec fenetre de Hann, et moyennage optionnel.

    Le moyennage (n_avg blocs, recouvrement 50 %) reduit la variance du plancher
    de bruit au prix de la resolution frequentielle. Sur un spectre d'enveloppe
    c'est decisif : sans lui, les raies de defaut se confondent avec le bruit.

    Returns:
        (frequences_hz, amplitudes) -- amplitudes a l'echelle du signal d'entree.
    """
    n = len(signal)
    seg_len = n if n_avg <= 1 else n // ((n_avg + 1) // 2)
    return welch_amplitude(signal, fs, seg_len)


def velocity_rms_mm_s(acceleration_m_s2: np.ndarray, fs: float, band_hz: tuple[float, float] = (10.0, 1000.0)) -> float:
    """Vitesse vibratoire efficace en mm/s sur la bande ISO 20816-3 (10-1000 Hz).

    Integration dans le domaine frequentiel, v(f) = a(f) / (2 pi f) : plus stable
    qu'une integration temporelle qui derive. L'entree doit etre en m/s2.
    """
    x = np.asarray(acceleration_m_s2, dtype=float)
    x = x - x.mean()
    spec = np.abs(np.fft.rfft(x)) * 2 / len(x)
    freqs = np.fft.rfftfreq(len(x), d=1 / fs)
    band = (freqs >= band_hz[0]) & (freqs <= band_hz[1])
    velocity = np.zeros_like(spec)
    velocity[band] = spec[band] / (2 * np.pi * freqs[band])
    return float(np.sqrt(np.sum((velocity * 1000.0) ** 2) / 2))


def resample(signal: np.ndarray, fs_in: float, fs_out: float) -> np.ndarray:
    """Re-echantillonnage polyphase avec filtre anti-repliement."""
    if fs_in == fs_out:
        return np.asarray(signal, dtype=float)
    from fractions import Fraction

    ratio = Fraction(fs_out / fs_in).limit_denominator(1000)
    return resample_poly(np.asarray(signal, dtype=float), ratio.numerator, ratio.denominator)


# ------------------------------------------------------------------------ enveloppe

def _band_analytic(spec_full: np.ndarray, n: int, fs: float, low: float, high: float, taper: float = 0.2) -> np.ndarray:
    """Signal analytique limite a [low, high] Hz, par masquage dans le domaine frequentiel.

    Le masque est une fenetre de Tukey (bords adoucis) pour limiter les
    oscillations de Gibbs qui etaleraient les impacts.
    """
    freqs = np.fft.fftfreq(n, d=1 / fs)
    idx = np.nonzero((freqs >= low) & (freqs <= high))[0]
    analytic_spec = np.zeros(n, dtype=complex)
    if len(idx) == 0:
        return np.fft.ifft(analytic_spec)
    m = len(idx)
    w = np.ones(m)
    edge = int(taper * m / 2)
    if edge > 0:
        ramp = 0.5 * (1 - np.cos(np.linspace(0, np.pi, edge)))
        w[:edge] = ramp
        w[-edge:] = ramp[::-1]
    analytic_spec[idx] = 2 * spec_full[idx] * w
    return np.fft.ifft(analytic_spec)


def complex_kurtosis(c: np.ndarray) -> float:
    """Kurtosis spectral d'une enveloppe complexe : 0 pour un bruit gaussien,
    -1 pour une sinusoide pure, positif pour un signal impulsionnel."""
    p2 = np.mean(np.abs(c) ** 2)
    if p2 <= 0:
        return 0.0
    return float(np.mean(np.abs(c) ** 4) / p2**2 - 2.0)


def kurtogram(
    signal: np.ndarray,
    fs: float,
    min_bandwidth_hz: float = 0.0,
    max_level: float = 4.0,
) -> dict:
    """Kurtogramme "force brute" sur un banc de filtres 1/3-binaire (Antoni, 2007).

    Le niveau k decoupe [0, fs/2] en 2^k bandes contigues de largeur fs/2^(k+1) ;
    les niveaux intermediaires k + 0.6 en 3 x 2^(k-1) bandes. Pour chaque bande,
    on calcule le kurtosis spectral de l'enveloppe complexe ; la bande la plus
    impulsionnelle est celle ou la resonance excitee par les chocs domine le bruit.

    Args:
        min_bandwidth_hz: largeur minimale des bandes testees. Elle doit couvrir
            plusieurs harmoniques de la frequence de defaut, sans quoi la
            demodulation ne peut pas les restituer.

    Returns:
        {"levels": [...], "best": {"level", "low", "high", "center", "bandwidth", "kurtosis"}}
    """
    x = np.asarray(signal, dtype=float)
    x = x - x.mean()
    n = len(x)
    spec_full = np.fft.fft(x)
    nyq = fs / 2

    levels = []
    k_values = [1.0, 1.6, 2.0, 2.6, 3.0, 3.6, 4.0, 4.6, 5.0]
    best = None
    for k in k_values:
        if k > max_level:
            break
        n_bands = 2 ** int(k) if float(k).is_integer() else 3 * 2 ** (int(k) - 1)
        bw = nyq / n_bands
        if bw < min_bandwidth_hz:
            break
        row = []
        for b in range(n_bands):
            low, high = b * bw, (b + 1) * bw
            c = _band_analytic(spec_full, n, fs, max(low, 1.0), min(high, nyq * 0.999))
            kurt = complex_kurtosis(c)
            row.append(kurt)
            if best is None or kurt > best["kurtosis"]:
                best = {"level": k, "low": low, "high": high, "center": (low + high) / 2,
                        "bandwidth": bw, "kurtosis": kurt}
        levels.append({"level": k, "bandwidth": bw, "kurtosis": row})

    if best is None:  # bande minimale plus large que le spectre : on garde tout
        best = {"level": 0.0, "low": 0.0, "high": nyq, "center": nyq / 2, "bandwidth": nyq,
                "kurtosis": complex_kurtosis(_band_analytic(spec_full, n, fs, 1.0, nyq * 0.999))}
    return {"levels": levels, "best": best}


def cepstral_prewhitening(signal: np.ndarray) -> np.ndarray:
    """Blanchiment cepstral : spectre ramene a un module unite, phase conservee.

    Supprime d'un coup les composantes discretes (balourd, engrenages) et la
    coloration des resonances, sans parametre. Combine a l'analyse d'enveloppe,
    c'est l'une des methodes de reference du benchmark CWRU (Smith et Randall, 2015).
    """
    x = np.asarray(signal, dtype=float)
    spec = np.fft.rfft(x - x.mean())
    mag = np.abs(spec)
    mag[mag == 0] = 1.0
    return np.fft.irfft(spec / mag, n=len(x))


def band_envelope(
    signal: np.ndarray, fs: float, band_hz: tuple[float, float] | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Signal limite a une bande et son enveloppe (module du signal analytique).

    Meme filtrage que `squared_envelope_spectrum` : c'est ce que la methode "voit"
    avant de chercher les frequences de defaut, utile pour montrer les chocs.
    """
    x = np.asarray(signal, dtype=float)
    x = x - x.mean()
    n = len(x)
    nyq = fs / 2
    low, high = band_hz if band_hz else (1.0, nyq * 0.999)
    c = _band_analytic(np.fft.fft(x), n, fs, max(low, 1.0), min(high, nyq * 0.999))
    return c.real, np.abs(c)


def squared_envelope_spectrum(
    signal: np.ndarray,
    fs: float,
    band_hz: tuple[float, float] | None = None,
    segment_s: float | None = None,
    fmax_hz: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Spectre de l'enveloppe au carre (SES) d'une bande de frequence.

    Le signal est limite a la bande, demodule (enveloppe complexe), puis le
    spectre de |enveloppe|^2 est moyenne sur des segments recouvrants (Welch).

    Args:
        band_hz: bande a demoduler ; None = toute la bande utile.
        segment_s: duree des segments moyennes (0,5 s pour un bloc <= 2 s, 1 s au-dela).
        fmax_hz: frequence maximale retournee.
    """
    x = np.asarray(signal, dtype=float)
    x = x - x.mean()
    n = len(x)
    nyq = fs / 2
    low, high = band_hz if band_hz else (1.0, nyq * 0.999)
    c = _band_analytic(np.fft.fft(x), n, fs, max(low, 1.0), min(high, nyq * 0.999))
    env2 = np.abs(c) ** 2
    if segment_s is None:
        segment_s = 0.5 if n / fs <= 2.0 else 1.0
    freqs, amps = welch_amplitude(env2, fs, int(round(segment_s * fs)))
    if fmax_hz is not None:
        keep = freqs <= fmax_hz
        freqs, amps = freqs[keep], amps[keep]
    return freqs, amps


def envelope_spectrum(
    signal: np.ndarray,
    fs: float,
    band_hz: tuple[float, float] = (3000.0, 10000.0),
    n_avg: int = 4,
) -> tuple[np.ndarray, np.ndarray]:
    """Spectre d'enveloppe simple (v1) : filtrage passe-bande fixe puis demodulation.

    Conserve pour la compatibilite ; le diagnostic utilise `squared_envelope_spectrum`
    avec une bande choisie par kurtogramme ou apres blanchiment cepstral.
    """
    from scipy.signal import butter, hilbert, sosfiltfilt

    low, high = band_hz
    nyquist = fs / 2
    if high >= nyquist:
        high = 0.95 * nyquist
    if low >= high:
        low = high / 4
    sos = butter(4, [low / nyquist, high / nyquist], btype="bandpass", output="sos")
    filtered = sosfiltfilt(sos, np.asarray(signal, dtype=float))
    return spectrum(np.abs(hilbert(filtered)), fs, n_avg=n_avg)


# ------------------------------------------------------------------- pics, niveaux

def band_level(freqs: np.ndarray, amps: np.ndarray, target_hz: float, half_width_hz: float = 3.0) -> float:
    """Amplitude maximale dans une bande etroite centree sur une frequence cible."""
    mask = (freqs >= target_hz - half_width_hz) & (freqs <= target_hz + half_width_hz)
    return float(amps[mask].max()) if mask.any() else 0.0


def harmonic_snr(
    freqs: np.ndarray,
    amps: np.ndarray,
    f0: float,
    harmonics: int = 3,
    tolerance: float = 0.02,
) -> list[dict]:
    """Emergence de chaque harmonique h x f0 au-dessus du plancher local, en dB.

    Le pic est cherche dans +/- `tolerance` (glissement des elements roulants) ;
    le plancher est la mediane du spectre dans +/- 0,4 x f0 hors fenetre de recherche.
    """
    df = freqs[1] - freqs[0] if len(freqs) > 1 else 1.0
    out = []
    for h in range(1, harmonics + 1):
        target = h * f0
        half = max(tolerance * target, 1.5 * df)
        win = (freqs >= target - half) & (freqs <= target + half)
        ring = (np.abs(freqs - target) <= 0.4 * f0 + half) & ~win
        if not win.any() or ring.sum() < 5:
            out.append({"harmonic": h, "expected_hz": target, "found_hz": None, "amplitude": 0.0, "snr_db": 0.0})
            continue
        i = np.argmax(np.where(win, amps, -np.inf))
        floor = float(np.median(amps[ring]))
        snr = 20 * np.log10(amps[i] / floor) if floor > 0 and amps[i] > 0 else 0.0
        out.append({"harmonic": h, "expected_hz": float(target), "found_hz": float(freqs[i]),
                    "amplitude": float(amps[i]), "snr_db": float(snr)})
    return out


def family_score(harmonic_rows: list[dict]) -> float:
    """Score d'une famille de defaut : moyenne des deux meilleures emergences (dB).

    Exiger deux harmoniques evite qu'un pic isole -- bruit, raie electrique --
    suffise a nommer un defaut.
    """
    snrs = sorted((r["snr_db"] for r in harmonic_rows), reverse=True)
    return float(np.mean(snrs[:2])) if snrs else 0.0


def top_peaks(
    freqs: np.ndarray, amps: np.ndarray, n: int = 5, min_hz: float = 5.0, min_separation_hz: float = 4.0
) -> list[tuple[float, float]]:
    """Retourne les n pics les plus energetiques au-dessus de min_hz (pics voisins fusionnes)."""
    mask = freqs >= min_hz
    f, a = freqs[mask], amps[mask]
    selected: list[int] = []
    for i in np.argsort(a)[::-1]:
        if all(abs(f[i] - f[j]) >= min_separation_hz for j in selected):
            selected.append(int(i))
        if len(selected) == n:
            break
    return [(float(f[i]), float(a[i])) for i in sorted(selected, key=lambda j: f[j])]


# ------------------------------------------------------------------ vecteur features

def extract_features(
    signal: np.ndarray,
    fs: float,
    bearing: Bearing,
    shaft_speed_hz: float,
) -> dict[str, float]:
    """Vecteur de features d'une fenetre d'acquisition (niveau 1, surveillance).

    Indicateurs temporels + emergence (dB) des familles BPFO / BPFI / BSF dans le
    spectre d'enveloppe apres blanchiment cepstral. Ces niveaux relatifs restent
    comparables d'une machine a l'autre, contrairement a des amplitudes brutes.
    """
    features = {k: v for k, v in time_domain_features(signal).items() if k in FEATURE_NAMES}
    fundamentals = family_fundamentals(bearing, shaft_speed_hz)
    fmax = 3.6 * max(fundamentals.values())
    freqs, amps = squared_envelope_spectrum(cepstral_prewhitening(signal), fs, fmax_hz=fmax)
    for fam, f0 in fundamentals.items():
        features[f"{fam.lower()}_level"] = family_score(harmonic_snr(freqs, amps, f0))
    return features
