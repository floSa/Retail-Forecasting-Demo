# Prévision des ventes d'un réseau de magasins — démonstrateur retail

> **Données entièrement synthétiques, enseigne fictive.** Ventes, prix, clients et promotions sont
> fabriqués par un programme. Seule la météo passée des villes est réelle (source publique Open-Meteo).

**Le problème.** Une enseigne de 12 magasins et un site internet vend 60 produits d'animalerie. Nous
sommes fin juin 2026. La direction veut savoir où finira l'année, ce que pèsent les promotions et combien
de vendeurs prévoir.

**Ce que fait l'outil.** Il prévoit les ventes par produit, par magasin et par jour. Il les traduit en
chiffre d'affaires, puis en personnel. Il dit aussi de combien il se trompe.

![Page d'accueil](docs/captures/accueil.png)

## Démarrer

Il faut [uv](https://docs.astral.sh/uv/), rien d'autre. Dans le dossier du projet :

```bash
uv run streamlit run dashboard_simulation.py
```

Le premier lancement installe les bibliothèques. L'application s'ouvre ensuite sur
<http://localhost:8501>. Les résultats sont fournis : aucun calcul long n'est nécessaire.

Suivre le parcours de 5 minutes de la page d'accueil, ou le
[scénario de démonstration](docs/scenario-demo.md).

## Ce que l'on voit

| Page | Question du métier |
|---|---|
| Combien va-t-on vendre ? | Chiffre d'affaires à 6 mois, promotions prévues, simulation |
| Zoom produit | Un produit, un magasin, un jour ; promotions et ruptures de stock |
| Comment finira l'année ? | Réalisé + prévu, comparé à l'an dernier |
| Besoin en personnel | Effectif par magasin et par heure |
| Écarts prévu / réel | Effets prix, volume et mix |
| Peut-on s'y fier ? | Tests sur le passé, limites, essai météo |
| Ce qui pilote la prévision | Poids de chaque information dans le modèle |

![Atterrissage de l'année](docs/captures/atterrissage.png)

![Fiabilité mesurée sur le passé](docs/captures/confiance.png)

## Résultats

**L'année 2026** : 5,09 M€ réalisés + 5,40 M€ prévus = **10,49 M€**, soit +3,0 % par rapport à 2025.
Fourchette : 10,31 à 10,69 M€.

**À 28 jours**, sur quatre périodes passées (mars à juin 2026). L'erreur est le WAPE : la somme des écarts
entre prévu et réel, rapportée aux ventes. Plus c'est bas, mieux c'est.

| Méthode | Par magasin et par jour | Par produit et par jour |
|---|---|---|
| **Modèle** | **15,5 %** | **70,7 %** |
| Moyenne des 8 dernières semaines | 18,8 % | 75,0 % |
| Même jour l'an dernier | 25,0 % | 95,0 % |
| Semaine précédente | 25,9 % | 93,7 % |

**À 6 mois**, sur deux semestres passés, chacun rejoué avec deux jours de départ :

| Mesure | Modèle seul | Méthode livrée | Reprise de l'an dernier |
|---|---|---|---|
| Écart de chiffre d'affaires du réseau, en moyenne | 9,6 % | **2,4 %** | 2,1 % |
| Erreur par magasin sur le semestre | 9,9 % | **3,3 %** | 4,9 % |

### Les limites

- Au total du réseau, reprendre l'an dernier fait aussi bien, voire mieux. Le gain est magasin par magasin.
- Deux semestres de vérification, c'est peu. Leurs résultats étaient en partie connus au moment du choix.
- La fourchette est trop étroite pour le semestre entier du réseau : le réel n'y tombe que 2 fois sur 4.
- La météo a été essayée. Elle dégrade la prévision (17,0 % contre 15,5 %) : elle n'est pas retenue.
- Les données sont fabriquées. Ces chiffres prouvent la méthode, pas un gain chez un vrai commerçant.

Le détail des mesures est dans [la méthode](docs/methode.md).

## Architecture

```mermaid
flowchart LR
    A[Données synthétiques] --> B[Préparation]
    B --> C[Modèle LightGBM]
    C --> D[Tests sur le passé]
    C --> E[Prévision à 6 mois]
    E --> F[Recalage sur l'an dernier et la tendance]
    F --> G[Chiffre d'affaires et personnel]
    D --> H[Application Streamlit]
    G --> H
```

| Dossier | Contenu |
|---|---|
| `dashboard_simulation.py` | L'application |
| `src/` | Données, modèle, tests sur le passé, traduction en euros et en personnel |
| `data/` | Jeu de données synthétique ([description](data/README.md)) |
| `results/` | Résultats calculés, lus par l'application |
| `tests/` | Vérifications automatiques |
| `outils/` | Fabrication de la présentation et des captures |

## Pour aller plus loin

- [Le cas d'usage](docs/cas-usage.md)
- [La méthode et l'architecture](docs/methode.md)
- [Le guide de lecture des écrans](docs/guide-de-lecture.md)
- [Le scénario de démonstration](docs/scenario-demo.md)
- [La présentation PowerPoint](docs/presentation.pptx)

```bash
uv run --group dev python -m tests.test_core   # vérifications
uv run python main.py --skip-data   # refait les résultats à partir des données fournies (long)
```

**Avant de tout recalculer.**

- Compter environ une heure, et 4 Go de mémoire. Les fichiers de `results/` sont remplacés.
- LightGBM a besoin d'OpenMP. Il manque sur macOS (`brew install libomp`) et sur un Linux minimal
  (`apt install libgomp1`). L'application, elle, n'en a pas besoin.
- Les chiffres affichés ici se retrouvent. Les fichiers détaillés peuvent différer très légèrement.
- Sans `--skip-data`, les données sont refabriquées et la météo est de nouveau demandée à Open-Meteo. Ses
  valeurs ont un peu changé depuis le premier téléchargement : les ventes et les résultats changent alors.

Réalisation : AOSIS Consulting.
