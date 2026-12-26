# Maintenance prédictive de machines tournantes : surveillance vibratoire, diagnostic de roulements et assistant MCP

Chaîne complète de surveillance d'état : capteurs, transport MQTT, stockage InfluxDB, détection d'anomalies non supervisée, puis diagnostic vibratoire qui **nomme le défaut** (bague extérieure, bague intérieure, élément roulant), en donne les preuves et situe la machine sur une échelle de dégradation. Une console web rejoue un parc de roulements réels, et un serveur MCP met ces calculs à disposition d'un assistant IA.

Projet né d'un stage de 8 semaines au **service Maintenance Industrielle & Digitalisation du Groupe OCP** (juin à août 2025), puis repris et validé sur des données publiques.

![Console de surveillance : historique d'un roulement de l'essai IMS 2 en défaut évolutif](docs/screenshots/01-surveillance.png)

---

## Nouveautés de la v2

La v1 (étiquette [`v1`](https://github.com/rachidbr6/Maintenance-pr-dictive-IA/tree/v1)) posait la chaîne MQTT → InfluxDB → Isolation Forest et un spectre d'enveloppe sur bande fixe, testés sur signaux synthétiques. La v2 :

- **réécrit le diagnostic** : bande de démodulation choisie par kurtogramme, blanchiment cepstral, spectre d'enveloppe au carré, score par famille de défaut sur trois harmoniques ;
- **fixe son seuil de décision avant toute donnée réelle**, sur 1 200 signaux sains simulés, puis le gèle ;
- **le valide sur deux bancs publics** : CWRU (64 enregistrements, défauts calibrés) et NASA IMS (essais de vie jusqu'à la ruine) ;
- **rejoue huit roulements IMS comme un parc en service** : alarme confirmée 3 fois sur 4, diagnostic confirmé, stade de dégradation de 0 à 4 ;
- **renonce à la durée de vie résiduelle en heures**, mesures à l'appui (voir [Pourquoi des stades](#pourquoi-des-stades-et-pas-une-durée-de-vie-en-heures)) ;
- ajoute une **console web** et un **serveur MCP** de 8 outils ;
- est couverte par **77 tests** (aucun téléchargement nécessaire) et une intégration continue.

---

## Périmètre

Ce dépôt est une **ré-implémentation publique et autonome** du travail de stage. Il ne contient **aucune donnée, aucun code et aucun secret du Groupe OCP**. Les démonstrations utilisent des signaux simulés et deux jeux de données publics, téléchargés par un script et jamais versionnés (voir [Données](#données)). Les repères d'équipement K201, B14… sont des étiquettes de démonstration.

---

## Le problème

Sur une installation lourde, un arrêt fortuit immobilise une ligne entière. La maintenance corrective subit la panne ; la maintenance préventive systématique remplace des organes encore sains. La maintenance prédictive vise le bon moment, à condition de savoir lire l'état réel de la machine.

Le verrou est là : le niveau vibratoire global **ne voit pas un écaillage naissant de roulement**. L'énergie du défaut est minuscule devant le balourd et le bruit. Elle se trouve dans la modulation d'amplitude d'une résonance haute fréquence, que chaque choc réexcite. Sur un signal simulé de défaut de bague extérieure :

```text
$ python scripts/diagnose.py data/k201_bpfo.csv --speed 24.8 --bearing "SKF 6317" --units m/s2

**Défaut de bague extérieure (BPFO), confiance forte**, score 34,6 dB pour un seuil de 10,5 dB.

| Harmonique | Attendue (Hz) | Trouvée (Hz) | Émergence (dB) |
| 1          | 73,0          | 72,0         | 36,0           |
| 2          | 146,1         | 146,0        | 33,2           |
| 3          | 219,1         | 218,0        | 30,1           |

- Vitesse vibratoire : 1,63 mm/s, zone ISO 20816-3 A (Bon : surveillance normale)
```

Le niveau global classe la machine en bon état ; le spectre d'enveloppe nomme le défaut et ses trois premières harmoniques.

---

## Architecture

```mermaid
flowchart LR
    subgraph T["Terrain"]
        A1[Accéléromètre<br/>piézoélectrique]
        A2[Thermocouple K]
    end
    subgraph E["Passerelle edge"]
        B1[Fenêtres de 1 s<br/>+ indicateurs]
    end
    subgraph TR["Transport et stockage"]
        C1[Broker MQTT<br/>Mosquitto]
        C2[(InfluxDB)]
    end
    subgraph N1["Niveau 1 : surveillance continue"]
        D1[Isolation Forest<br/>un modèle par machine]
        D2[Alarme confirmée<br/>3 fenêtres sur 4]
    end
    subgraph N2["Niveau 2 : diagnostic sur alarme"]
        E1[Kurtogramme, blanchiment cepstral<br/>spectre d'enveloppe au carré]
        E2[Verdict BPFO / BPFI / 2×BSF<br/>stade 0 à 4, rapport]
    end
    subgraph U["Restitution"]
        F1[Console web]
        F2[Serveur MCP<br/>assistant IA]
    end

    A1 & A2 --> B1 --> C1 --> C2 --> D1 --> D2
    D2 -- bloc brut à la demande --> E1 --> E2
    E2 --> F1
    E2 --> F2
```

**Deux niveaux volontairement séparés.** Le niveau 1 tourne en continu sur toutes les machines et répond à « quelque chose a-t-il changé ? ». Le niveau 2 ne se déclenche que sur alarme et répond à « quoi exactement, et à quel point ? ». Faire tourner l'analyse d'enveloppe en continu sur tout le parc serait coûteux et presque toujours inutile.

**Le signal brut ne circule pas sur MQTT.** À 25 600 Hz, un capteur produit 25 600 valeurs par seconde. La passerelle calcule les indicateurs localement et ne publie qu'eux (sept indicateurs et le contexte, une fois par seconde) ; le bloc brut ne remonte que sur alarme confirmée.

**Isolation Forest plutôt qu'un modèle supervisé.** Au démarrage du stage, aucun historique de pannes étiqueté n'existait. Le modèle apprend la machine en bon état et isole ce qui s'en écarte. Le piège est assumé : si la période de référence contient déjà un défaut, ce défaut devient la norme ; elle doit être validée par le service maintenance.

---

## Validation sur données publiques

### Un seuil fixé avant de regarder les résultats

Un défaut est nommé quand le score de sa famille dépasse **10,5 dB**. Ce seuil vient de 1 200 signaux sains simulés (quatre configurations de roulement, de fréquence d'échantillonnage et de durée) : leur 99<sup>e</sup> centile vaut 10,2 dB, pour un taux de fausses alarmes visé d'environ 1 %. Il a été **gelé avant tout passage sur les bancs réels** ([`scripts/calibrate_threshold.py`](scripts/calibrate_threshold.py), [`results/threshold_calibration.json`](results/threshold_calibration.json)). Les bancs ont servi à mesurer, pas à régler.

### Banc CWRU : défauts calibrés

Case Western Reserve University, roulement SKF 6205-2RS côté entraînement, 12 kHz, défauts de 0,007 à 0,028 pouce, charges de 0 à 3 ch. Le diagnostic doit **nommer la bonne famille**, pas seulement détecter quelque chose.

| | Fenêtres de 1 s | Enregistrements complets |
|---|---|---|
| Sain, sans fausse alarme | **35 / 35** | **4 / 4** |
| Bague intérieure bien nommée | 123 / 160 (77 %) | 12 / 16 |
| Bague extérieure bien nommée | 232 / 280 (83 %) | 24 / 28 |
| Élément roulant bien nommé | 32 / 160 (20 %) | 5 / 16 |
| **Tous défauts bien nommés** | **387 / 600** | **41 / 60** |

Quand le diagnostic annonce un défaut sur une fenêtre de 1 s, c'est le bon dans **96,5 %** des cas (387 sur 401). Les défauts de bille restent le point faible : leur signature à 2×BSF est faible et modulée par la cage, un constat partagé par l'étude de référence sur ce banc (Smith et Randall, 2015). Détail par enregistrement : [`results/cwru_benchmark.json`](results/cwru_benchmark.json).

### Banc NASA IMS : essais de vie jusqu'à la ruine

Quatre roulements Rexnord ZA-2115 sur un même arbre à 2 000 tr/min, un instantané toutes les 10 minutes pendant 7 jours (essai 2) ou 35 jours (essai 1). Chaque roulement est suivi comme une machine en service : Isolation Forest entraîné sur ses 24 premières heures, alarme confirmée à 3 instantanés anormaux sur 4, diagnostic confirmé quand la même famille ressort 3 fois sur 4. Les durées sont comptées avant la fin de l'essai.

| Roulement | État constaté en fin d'essai | Première alarme | Premier diagnostic | Stade 3 (×2) | Stade 4 (×4) |
|---|---|---|---|---|---|
| Essai 2, palier 1 | Bague extérieure | 55 h avant | **BPFO, 65 h avant** | 46 h avant | 2,2 h avant |
| Essai 1, palier 3 | Bague intérieure | 373 h avant | **BPFI, 8,5 h avant** | 8,5 h avant | – |
| Essai 1, palier 4 | Élément roulant | 603 h avant | **2×BSF, 48 h avant** | – | – |
| Essai 2, paliers 2 et 4 | Sains | 1,2 et 1,7 h avant | BPFO, 1,7 et 8,8 h avant | –, 2,2 h avant | – |
| Essai 2, palier 3 | Sain | aucune | aucun | – | – |
| Essai 1, paliers 1 et 2 | Sains | 651 et 9,9 h avant | aucun | – | – |

Lecture :

- Les trois défauts sont **nommés avec la bonne famille**, et aucun roulement sain ne reçoit de diagnostic avant les 9 dernières heures de son essai.
- Sur l'essai 2, le défaut de bague extérieure est nommé 65 h avant la fin, avant même que l'alarme d'anomalie ne se confirme.
- Les diagnostics BPFO des paliers sains de l'essai 2 arrivent dans les dernières heures, quand le palier 1 se ruine sur le même arbre : probablement sa vibration transmise aux capteurs voisins.
- Sur l'essai 1, les alarmes précoces (373, 603, 651 h) viennent des redémarrages du banc : après chaque arrêt, la machine ne se comporte plus comme pendant sa période de référence. Le niveau 1 a raison de le signaler, mais ce n'est pas un défaut ; le niveau 2, lui, ne nomme rien avant la fin. La console hachure ces arrêts.

Détail : [`results/ims_benchmark.json`](results/ims_benchmark.json).

### Pourquoi des stades et pas une durée de vie en heures

Le dépôt contient un modèle de dégradation exponentielle ([`vibro/rul.py`](vibro/rul.py)), éprouvé sur le roulement 1 de l'essai 2 : à 48, 36, 24, 18, 12 et 6 h du franchissement du seuil de danger, deux ajustements (depuis l'alarme, sur les 12 dernières heures). Sur ces 12 tentatives, **4 n'ont produit aucune estimation** ; les 8 autres se sont trompées de **36 h en valeur médiane**, et aucun de leurs intervalles 10 à 90 % ne contient la vraie valeur (à 36 h du seuil, le modèle annonçait 9 h).

Un nombre faux est plus dangereux qu'une absence de nombre quand il arrive dans un planning, et plus encore quand un assistant IA le relaie avec aplomb. La v2 situe donc chaque machine sur une **échelle de stades**, dont les seuils sont explicites :

| Stade | Condition | Action recommandée |
|---|---|---|
| 0 Normal | | Surveillance normale |
| 1 Anomalie | Alarme confirmée, aucun défaut nommé | Surveillance rapprochée, vérifier les conditions de marche |
| 2 Défaut naissant | Diagnostic confirmé | Remplacement au prochain arrêt programmé |
| 3 Défaut évolutif | Diagnostic confirmé et niveau global ≥ 2 × la référence | Intervenir sous quelques jours, mesure quotidienne |
| 4 Danger | Niveau global ≥ 4 × la référence | Arrêt à envisager |

Un stade atteint n'est jamais oublié. La tendance des 12 dernières heures (« niveau ×2 en 17 h ») est donnée comme une indication de rythme, pas comme une échéance.

---

## La console

`vibro-console` ouvre une console sur http://127.0.0.1:8050. Le curseur du haut fixe l'instant d'observation : comme en exploitation, la console ne voit que le passé, et le bouton lecture rejoue l'essai.

| | |
|---|---|
| ![Diagnostic : spectre d'enveloppe au carré et kurtogramme](docs/screenshots/02-diagnostic.png) | ![Chocs dans la bande démodulée, preuves par famille et rapport d'intervention](docs/screenshots/03-chocs-preuves.png) |
| **Diagnostic.** Spectre d'enveloppe au carré, peignes BPFO, BPFI et 2×BSF, harmoniques trouvées ; kurtogramme et bande retenue. | **Preuves.** Les chocs dans la bande démodulée, espacés d'une période de BPFO ; émergences par famille et par méthode ; rapport Markdown. |
| ![Essai 1 : défaut de bague intérieure, arrêts du banc hachurés](docs/screenshots/04-essai1-bague-interieure.png) | ![Validation : matrices de confusion CWRU et tableau des essais IMS](docs/screenshots/05-validation.png) |
| **Essai 1.** Le palier 3 atteint le stade 3 ; les arrêts du banc sont hachurés. | **Validation.** Les résultats ci-dessus, lus directement dans `results/`. |

---

## Le serveur MCP

Le diagnostic vibratoire reste un savoir-faire rare. Le serveur [`vibro/mcp_server.py`](vibro/mcp_server.py) expose les calculs via le [Model Context Protocol](https://modelcontextprotocol.io) : un technicien pose sa question en langage naturel à l'assistant de son choix, et le modèle appelle les outils. **Le modèle orchestre et explique ; il ne calcule rien**, et aucun signal ne quitte la machine.

| Outil | Rôle |
|---|---|
| `list_assets` | Parc surveillé : niveau, stade, diagnostic |
| `asset_status` | État détaillé d'un équipement à un instant donné |
| `get_trend` | Historique d'un indicateur, sous-échantillonné |
| `diagnose_bearing` | Diagnostic du dernier bloc brut, preuves comprises |
| `bearing_fault_frequencies` | BPFO, BPFI, BSF, FTF d'un roulement du catalogue |
| `degradation_assessment` | Stade, date d'atteinte de chaque stade, action |
| `maintenance_report` | Rapport d'intervention en Markdown |
| `analyze_signal_file` | Diagnostic d'un CSV du dossier de données |

Les paramètres sont décrits et typés (énumérations pour les roulements et les indicateurs), les erreurs reviennent au client avec leur message (équipement inconnu, date hors essai, chemin refusé hors du dossier de données), et les instructions du serveur interdisent au modèle d'inventer un chiffre ou une durée de vie. L'onglet « Outils MCP » de la console appelle ces outils par une vraie session MCP.

![Onglet Outils MCP : appel de degradation_assessment par une session MCP](docs/screenshots/06-mcp.png)

Pour Claude Desktop, ajouter à `claude_desktop_config.json` (chemins absolus) :

```json
{
  "mcpServers": {
    "vibro": {
      "command": "C:/chemin/vers/Maintenance-pr-dictive-IA/.venv/Scripts/python.exe",
      "args": ["-m", "vibro.mcp_server"],
      "env": { "VIBRO_DATA": "C:/chemin/vers/Maintenance-pr-dictive-IA/data" }
    }
  }
}
```

`python -m vibro.mcp_server --http --port 8765` sert le même serveur en Streamable HTTP.

---

## Démarrage

Python 3.11 ou plus récent.

```bash
git clone https://github.com/rachidbr6/Maintenance-pr-dictive-IA.git
cd Maintenance-pr-dictive-IA
python -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate
pip install -e ".[dev]"
pytest                             # 77 tests, sans téléchargement
```

**Diagnostic d'un signal** (simulé ici, ou votre propre CSV) :

```bash
python -m vibro.simulate --fault bpfo --out data/k201_bpfo.csv
python scripts/diagnose.py data/k201_bpfo.csv --speed 24.8 --bearing "SKF 6317" --units m/s2
python scripts/diagnose.py data/k201_bpfo.csv --speed 24.8 --json > diagnostic.json
```

**Console et serveur MCP**, sur les essais IMS (archive NASA de 1,06 Go, environ 3 Go une fois extraite, puis quelques minutes de calcul des indicateurs) :

```bash
python scripts/download_data.py --demo --ims
vibro-console                      # http://127.0.0.1:8050
vibro-mcp                          # serveur MCP sur stdio
```

Les commandes se lancent depuis la racine du dépôt ; ailleurs, la variable `VIBRO_DATA` indique le dossier de données.

**Reproduire la validation :**

```bash
python scripts/download_data.py --cwru
python scripts/calibrate_threshold.py
python scripts/benchmark_cwru.py
python scripts/benchmark_ims.py
```

**Chaîne temps réel** (Mosquitto et InfluxDB sous Docker) :

```bash
cp .env.example .env               # renseigner INFLUX_PASSWORD et INFLUX_TOKEN
docker compose up -d
set -a; source .env; set +a        # mêmes variables pour les scripts Python
python scripts/train_detector.py --asset K201              # modèle de la machine
python -m vibro.ingestion.collector models/K201.joblib     # MQTT -> InfluxDB -> alarme
python -m vibro.ingestion.publisher --asset K201 --fault bpfo   # passerelle simulée
```

---

## Méthode

**Fréquences caractéristiques de défaut** ([`vibro/bearings.py`](vibro/bearings.py)), pour un roulement de géométrie `(Z, d, D, α)` tournant à `fr` :

| Défaut | Formule | Ordre pour un SKF 6317 |
|---|---|---|
| BPFO, bague extérieure | `(Z/2)·fr·(1 − (d/D)cos α)` | 2,95 × fr |
| BPFI, bague intérieure | `(Z/2)·fr·(1 + (d/D)cos α)` | 5,05 × fr |
| BSF, bille | `(D/2d)·fr·(1 − ((d/D)cos α)²)` | 1,77 × fr |
| FTF, cage | `(fr/2)·(1 − (d/D)cos α)` | 0,37 × fr |

Un écaillage de bille frappe les deux bagues à chaque tour de bille : c'est 2 × BSF qui ressort de l'enveloppe. Les tests vérifient ces formules contre la table publiée par le CWRU et la documentation du jeu IMS.

**Diagnostic** ([`vibro/signal.py`](vibro/signal.py), [`vibro/diagnosis.py`](vibro/diagnosis.py)) :

1. **Kurtogramme** (Antoni, 2007) : sur un banc de filtres 1/3-binaire, la bande où l'enveloppe complexe est la plus impulsionnelle, c'est-à-dire la résonance excitée par les chocs. Sa largeur minimale couvre plusieurs harmoniques de la plus haute fréquence de défaut.
2. **Blanchiment cepstral** (Borghesani et al., 2013) : le spectre est ramené à un module unité, ce qui efface d'un coup les raies discrètes et la coloration des résonances, sans aucun paramètre.
3. **Spectre d'enveloppe au carré** de chacune des deux voies, moyenné par segments recouvrants.
4. **Score par famille** : émergence de chacune des trois premières harmoniques au-dessus du plancher local (médiane d'un anneau de ±0,4 f₀), dans une tolérance de ±2 % pour le glissement des éléments roulants ; le score est la moyenne des deux meilleures émergences, pour qu'un pic isolé ne suffise pas.
5. **Verdict** : la famille la mieux étayée, si son score dépasse 10,5 dB. Confiance forte au-delà de 8 dB de marge, moyenne au-delà de 3 dB. Bandes latérales à `fr` (bague intérieure) ou à FTF (bille) en preuve complémentaire.

**Sévérité ISO 20816-3** : zones A à D sur la vitesse vibratoire efficace (bande 10 à 1 000 Hz), intégrée dans le domaine fréquentiel. Un roulement en défaut naissant reste typiquement en zone A ou B : c'est exactement ce que l'analyse d'enveloppe vient compléter.

Détail en [docs/03-diagnostic-vibratoire.md](docs/03-diagnostic-vibratoire.md).

---

## Résultats déclarés pour le pilote du stage

Ces chiffres ont été mesurés pendant le stage, sur un atelier pilote et un périmètre restreint. Ils ne sont **pas reproductibles avec ce dépôt**, qui ne contient aucune donnée OCP, et décrivent un contexte précis plutôt qu'un benchmark.

| Indicateur | Avant | Après | Périmètre |
|---|---|---|---|
| Temps moyen d'analyse d'une anomalie | 4,5 h | 20 min | Atelier préparation, sur alerte |
| Défauts détectés avant arrêt machine | 30 % | 80 % | 18 équipements instrumentés |
| Temps de rédaction d'un rapport | 2 h | < 5 min | Génération automatisée |
| TRS atelier | 74 % | 81 % | Sur la durée du stage |

Un cas validé physiquement : un signal à kurtosis 8,4 sur une pompe centrifuge a conduit à un diagnostic de défaut de bague extérieure ; l'ouverture du palier lors d'un arrêt programmé a confirmé un écaillage naissant. Le TRS a bougé pendant une période où d'autres actions de maintenance étaient en cours : la part attribuable au système n'est pas isolée.

![Tableau de bord Power BI présenté dans la v1](docs/assets/powerbi-dashboard.png)

## Pilotage

La partie non technique du stage a pesé autant que le code : réunions hebdomadaires avec l'encadrante industrielle et les techniciens, registre de risques (le risque réalisé a été la qualité du signal, d'où des faux positifs de l'Isolation Forest), seuils d'alerte recalibrés avec les techniciens, et une analyse 5 Pourquoi sur le défaut confirmé qui a fait réviser une gamme d'alignement. Détail en [docs/04-pilotage-projet.md](docs/04-pilotage-projet.md).

---

## Limites

- **Défauts de bille** : 5 enregistrements CWRU sur 16, 20 % des fenêtres de 1 s. C'est la principale faiblesse du diagnostic.
- **Cas CWRU ratés** : aucun des quatre enregistrements de bague intérieure à 0,028 pouce n'est nommé, ni aucun des quatre de bague extérieure à 0,014 pouce. La liste complète des 19 enregistrements mal classés est dans la console et dans `results/`.
- **Glissement de fréquence sur l'essai IMS 2** : la raie BPFO mesurée tombe vers 230 à 232 Hz pour 236,4 Hz théoriques, au bord de la tolérance de ±2 %. Le seuil n'a pas été retouché pour autant : le geler avant les bancs était la condition d'une mesure honnête.
- **Redémarrages du banc** : sur l'essai 1, ils déclenchent des alarmes d'anomalie sans défaut (65 déclenchements pour le palier 3 avant les dernières 24 heures). En exploitation, chaque arrêt programmé appellerait une nouvelle période de référence.
- **Vitesse constante** : les deux bancs tournent à vitesse fixe. À vitesse variable, il faudrait ré-échantillonner le signal en angle avant l'analyse d'enveloppe.
- **Pas de durée de vie en heures**, pour les raisons mesurées plus haut.
- **Chaîne MQTT et InfluxDB** : messages, points InfluxDB et logique d'alarme sont testés sans broker ; le `docker-compose.yml` n'a pas été relancé pour la v2, la machine de développement n'ayant pas Docker.
- **Géométrie des roulements** : le catalogue est indicatif pour les références de démonstration (SKF 6317, 6203). Un nombre de billes erroné décale toutes les fréquences et rend le diagnostic faux sans le rendre suspect : la vérification sur la fiche constructeur est un prérequis.
- **Passage à l'échelle** : non testé au-delà de quelques dizaines d'équipements.

---

## Structure

```text
vibro/
├── signal.py            indicateurs, vitesse ISO, kurtogramme, blanchiment cepstral, enveloppe
├── bearings.py          géométries, BPFO / BPFI / BSF / FTF, zones ISO 20816-3
├── diagnosis.py         verdict par famille de défaut, rapport Markdown
├── anomaly.py           Isolation Forest et règle de persistance
├── fleet.py             parc IMS rejoué : alarmes, diagnostic confirmé, stades
├── rul.py               modèle exponentiel (expérience de pronostic)
├── simulate.py          signaux synthétiques sains et défectueux
├── config.py            configuration par variables d'environnement
├── datasets/            CWRU et NASA IMS : téléchargement et lecture
├── ingestion/           passerelle MQTT et collecteur InfluxDB
├── mcp_server.py        serveur MCP (8 outils, 1 ressource)
└── web/                 console FastAPI, interface en SVG sans framework
scripts/                 données, calibration, benchmarks, diagnostic CSV, entraînement
results/                 sorties des benchmarks (JSON), lues par la console
tests/                   77 tests sur signaux simulés et parc fictif
docs/                    architecture, pipeline IoT, méthode, pilotage, captures
```

## Données

Aucun jeu de données n'est redistribué ici ; [`scripts/download_data.py`](scripts/download_data.py) les télécharge depuis leur source.

- **CWRU Bearing Data Center**, Case Western Reserve University : https://engineering.case.edu/bearingdatacenter
- **NASA IMS Bearing Data Set** : J. Lee, H. Qiu, G. Yu, J. Lin et Rexnord Technical Services, IMS, University of Cincinnati (2007), *Bearing Data Set*, NASA Prognostics Data Repository, NASA Ames Research Center.

## Références

- ISO 20816-3:2022, évaluation de la vibration des machines industrielles
- R. B. Randall, *Vibration-based Condition Monitoring*, Wiley, 2011
- J. Antoni, « Fast computation of the kurtogram for the detection of transient faults », *MSSP* 21(1), 2007
- P. Borghesani, P. Pennacchi, R. B. Randall, N. Sawalhi, R. Ricci, « Application of cepstrum pre-whitening for the diagnosis of bearing faults under variable speed conditions », *MSSP* 36(2), 2013
- W. A. Smith, R. B. Randall, « Rolling element bearing diagnostics using the Case Western Reserve University data: A benchmark study », *MSSP* 64-65, 2015
- H. Qiu, J. Lee, J. Lin, G. Yu, « Wavelet filter-based weak signature detection method and its application on rolling element bearing prognostics », *J. Sound Vib.* 289, 2006
- F. T. Liu, K. M. Ting, Z.-H. Zhou, « Isolation Forest », ICDM 2008
- Projet voisin sur le même créneau : [LGDiMaggio/predictive-maintenance-mcp](https://github.com/LGDiMaggio/predictive-maintenance-mcp)

## Licence

MIT, voir [LICENSE](LICENSE). Polices IBM Plex sous licence SIL OFL 1.1 ([vibro/web/static/fonts/OFL.txt](vibro/web/static/fonts/OFL.txt)).

## Auteur

**Rachid Bourjila**, élève-ingénieur, ENSGSI Nancy (Industrie 4.0 et systèmes intelligents) et Mines Rabat (génie informatique).
[LinkedIn](https://www.linkedin.com/in/rachid-b-936085294/) · [GitHub](https://github.com/rachidbr6)
