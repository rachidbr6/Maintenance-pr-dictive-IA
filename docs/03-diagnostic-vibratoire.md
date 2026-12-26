# Diagnostic vibratoire

## Pourquoi la FFT directe ne suffit pas

Un écaillage naissant sur une piste de roulement produit, à chaque passage d'un élément roulant, un choc bref. Ce choc excite une résonance de la structure (quelques kHz) qui s'amortit en quelques millisecondes.

Dans le spectre direct, cette énergie est répartie sur un large bande haute fréquence et reste très en dessous du balourd à `fr` et de ses harmoniques. Le défaut existe, il est mesuré, et il est invisible.

L'information n'est pas dans la fréquence de la résonance — elle est dans **la périodicité avec laquelle cette résonance est réexcitée**. C'est une modulation d'amplitude, et c'est ce que l'analyse d'enveloppe extrait.

## Chaîne de traitement

La v1 démodulait une bande fixe de 3 à 10 kHz. C'est fragile : la résonance excitée par les chocs dépend de la machine, du capteur et de son montage, et une bande mal placée ne laisse passer que du bruit. La v2 laisse le signal choisir.

1. **Kurtogramme** (Antoni, 2007). Le spectre est découpé en bandes de plus en plus étroites (banc de filtres 1/3-binaire) ; pour chacune, on mesure le kurtosis spectral de l'enveloppe complexe. La bande la plus impulsionnelle est celle où la résonance excitée par les chocs domine. Sa largeur minimale vaut 3,2 fois la plus haute fréquence de défaut, sans quoi la démodulation ne restitue pas les harmoniques.
2. **Blanchiment cepstral** (Borghesani et al., 2013), en parallèle. Le spectre complet est ramené à un module unité, phase conservée : raies discrètes (balourd, engrenages) et coloration des résonances disparaissent d'un coup, sans paramètre.
3. **Spectre d'enveloppe au carré** de chaque voie : filtrage, démodulation (signal analytique), puis spectre de |enveloppe|² moyenné sur segments recouvrants (Welch). Sans ce moyennage, les raies de défaut se confondent avec le plancher de bruit.
4. **Score par famille de défaut.** Pour BPFO, BPFI et 2×BSF, émergence (dB) des trois premières harmoniques au-dessus du plancher local, médiane d'un anneau de ±0,4 f₀ autour de chaque raie. Le pic est cherché à ±2 % de la fréquence attendue (glissement des éléments roulants). Le score d'une famille est la moyenne de ses deux meilleures émergences : un pic isolé, bruit ou raie électrique, ne suffit pas.
5. **Verdict.** La famille la mieux étayée sur la meilleure des deux voies, si son score dépasse **10,5 dB**. Ce seuil a été fixé sur 1 200 signaux sains simulés (99<sup>e</sup> centile, environ 1 % de fausses alarmes visé) puis gelé avant toute évaluation sur données réelles (`scripts/calibrate_threshold.py`). Preuves jointes : harmoniques trouvées, bandes latérales à `fr` pour la bague intérieure (passage dans la zone de charge) ou à FTF pour une bille (rotation de la cage).

Sur un instantané, le défaut est annoncé ; il n'est **confirmé** que s'il ressort trois fois sur les quatre derniers instantanés.

## Fréquences caractéristiques

Pour un roulement de `Z` éléments, diamètre d'élément `d`, diamètre primitif `D`, angle de contact `α`, arbre à `fr` :

| Défaut | Formule |
|---|---|
| BPFO (piste extérieure) | `(Z/2)·fr·(1 − (d/D)·cos α)` |
| BPFI (piste intérieure) | `(Z/2)·fr·(1 + (d/D)·cos α)` |
| BSF (élément roulant) | `(D/2d)·fr·(1 − ((d/D)·cos α)²)` |
| FTF (cage) | `(fr/2)·(1 − (d/D)·cos α)` |

**Contrôle de cohérence à faire systématiquement.** Divisez la fréquence par `fr` : vous obtenez un ordre. Pour un roulement rigide à billes courant, BPFO tombe entre 2 et 5, BPFI entre 3 et 7, FTF toujours sous 0,5. Un pic présenté comme BPFO à un ordre de 5,7 sur un roulement à 8 billes n'est pas un BPFO — c'est une harmonique, ou une erreur de géométrie dans le catalogue.

Pour un SKF 6317 (`Z = 8`, `d ≈ 34,9 mm`, `D ≈ 132,5 mm`, `α = 0`) :

| | Ordre | À 24,8 Hz (1488 tr/min) |
|---|---|---|
| BPFO | 2,946 | 73,0 Hz |
| BPFI | 5,054 | 125,4 Hz |
| BSF | 1,765 | 43,8 Hz |
| FTF | 0,368 | 9,1 Hz |

Les formules sont vérifiées par `tests/test_bearings.py` contre la table publiée par le CWRU pour le 6205-2RS et contre la documentation du jeu IMS.

> La géométrie du catalogue embarqué est indicative et doit être confrontée à la fiche constructeur. Un nombre d'éléments roulants erroné décale toutes les fréquences et rend le diagnostic faux sans le rendre suspect — c'est le mode de défaillance le plus dangereux de cette chaîne.

## Indicateurs temporels

| Indicateur | Formule | Lecture |
|---|---|---|
| RMS | `√(⟨x²⟩)` | Énergie globale ; monte tard dans la dégradation |
| Kurtosis | `⟨(x−x̄)⁴⟩/σ⁴` | ≈ 3 pour du bruit gaussien ; > 6 signale des impacts |
| Facteur de crête | `max\|x\|/RMS` | Sensible aux chocs isolés, mais sature quand le défaut se généralise |

Le kurtosis est le meilleur détecteur précoce des trois — et il redescend quand le défaut s'étend et que les impacts deviennent continus. Un kurtosis qui baisse n'est donc pas nécessairement une bonne nouvelle : il faut le lire avec le RMS.

## Sévérité ISO 20816-3

Machines > 15 kW, 120–15 000 tr/min, vitesse vibratoire efficace bande 10–1000 Hz :

| Zone | État | v RMS (mm/s) | Recommandation |
|---|---|---|---|
| A | Bon | < 2,3 | Surveillance normale |
| B | Acceptable | 2,3 – 4,5 | Surveillance rapprochée |
| C | Alerte | 4,5 – 7,1 | Intervention à planifier |
| D | Danger | ≥ 7,1 | Arrêt à envisager |

L'intégration accélération → vitesse se fait dans le domaine fréquentiel (`v(f) = a(f)/2πf`) : une intégration temporelle dérive et fausse le niveau.

**Ces zones et l'analyse d'enveloppe répondent à des questions différentes.** Un roulement en défaut naissant reste typiquement en zone A ou B — c'est normal, le niveau global n'a pas encore bougé. Classer un équipement « bon » sur la seule base ISO 20816 et s'arrêter là, c'est rater exactement les défauts qu'on cherche à anticiper.

## Pronostic : des stades plutôt qu'une durée de vie

Trois modèles de durée de vie résiduelle sont classiques : linéaire `F(t) = F₀ + βt`, exponentiel `F(t) = F₀·e^(λt)`, et Weibull. Le modèle exponentiel est implémenté (`vibro/rul.py`) et a été éprouvé sur l'essai de vie IMS 2 (`scripts/benchmark_ims.py`) : sur 12 projections faites entre 48 h et 6 h avant le franchissement du seuil de danger, 4 n'ont rien produit et les 8 autres se sont trompées de 36 h en valeur médiane, sans qu'aucun intervalle 10 à 90 % ne contienne la vraie valeur. Le défaut se « lisse » puis repart, et l'extrapolation suit chaque palier.

Un nombre faux est plus dangereux qu'une absence de nombre quand il arrive dans un planning de maintenance. La console et le serveur MCP raisonnent donc en **stades** :

| Stade | Condition | Action |
|---|---|---|
| 0 Normal | | Surveillance normale |
| 1 Anomalie | Alarme confirmée, aucun défaut nommé | Surveillance rapprochée, vérifier les conditions de marche |
| 2 Défaut naissant | Diagnostic confirmé | Remplacement au prochain arrêt programmé |
| 3 Défaut évolutif | Diagnostic confirmé, niveau global ≥ 2 × la référence (+6 dB) | Intervenir sous quelques jours, mesure quotidienne |
| 4 Danger | Niveau global ≥ 4 × la référence (+12 dB) | Arrêt à envisager |

Le niveau global est la médiane glissante du RMS sur une heure ; la référence est la médiane du RMS sur la période de bon fonctionnement. Un stade atteint n'est pas oublié. Le temps de doublement du niveau sur les 12 dernières heures est donné en indication de rythme, jamais comme une échéance.
