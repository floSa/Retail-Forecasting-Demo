# La méthode et l'architecture

> Enseigne fictive, données entièrement synthétiques. Tous les chiffres sortent du code ; les principaux sont
> réunis dans `results/chiffres_cles.json`.

## Le chemin des données

```mermaid
flowchart TD
    A["generate_data.py<br/>données synthétiques"] --> B["dataset.py<br/>variables du modèle"]
    B --> C["modeling.py<br/>LightGBM"]
    C --> D["backtest.py<br/>tests à 28 jours"]
    C --> E["horizon_long.py<br/>tests à 6 mois"]
    C --> F["forecast.py<br/>prévision livrée"]
    E --> F
    D --> G["prediction_intervals.py<br/>fourchettes"]
    E --> G
    F --> H["cascade_ca.py<br/>chiffre d'affaires"]
    H --> I["etp.py<br/>personnel"]
    D --> J["ecarts.py<br/>prix, volume, mix"]
    H --> K["rolling_forecast.py<br/>atterrissage"]
    G --> L["Application"]
    I --> L
    J --> L
    K --> L
```

L'application lit des fichiers déjà calculés. Elle ne réentraîne jamais le modèle. Une simulation ne refait
que la traduction en euros et en personnel : c'est immédiat.

## Les choix, et pourquoi

| Choix | Raison |
|---|---|
| Une seule maille : magasin × produit × jour | Tous les totaux se recoupent, du produit au réseau |
| Un seul modèle pour toutes les séries | Un produit récent profite de l'histoire des autres |
| LightGBM (arbres de décision) | Rapide, précis sur des tableaux, et l'on peut voir ce qui pèse |
| Objectif « Tweedie » | Il accepte beaucoup de zéros et quelques grosses ventes |
| Prévision jour après jour | Le modèle réutilise ses prévisions pour avancer dans le temps |
| Fichiers Parquet et CSV, sans base de données | Suffisant pour cette taille, rien à installer |
| Streamlit | Une application web écrite seulement en Python |

Un mode « ensemble » à trois modèles existe (`--mode ensemble`, avec `uv run --extra ensemble`). Aucun
résultat publié ne l'utilise.

## Mesurer l'erreur

**Le principe.** On cache une période connue. On la fait prévoir avec les seules informations d'avant. On
compare. C'est un *backtest*.

- **WAPE** (erreur absolue pondérée) : somme des écarts, rapportée aux ventes. Le pourcentage d'erreur
  classique est inutilisable ici : il divise par zéro les jours sans vente.
- **Biais** : la différence de total. Positif, on a prévu trop haut.
- **Trois règles simples** servent de repère. Un modèle qui ne les bat pas ne sert à rien.
- **Rien du futur n'est utilisé.** Sont supposés connus d'avance : promotions, horaires et prix.

## Résultats à 28 jours

Quatre périodes de 28 jours, de mars à juin 2026.

| Méthode | Par magasin et par jour | Par produit et par jour | Biais |
|---|---|---|---|
| **Modèle** | **15,5 %** | **70,7 %** | +3,0 % |
| Moyenne des 8 dernières semaines | 18,8 % | 75,0 % | −2,4 % |
| Même jour l'an dernier | 25,0 % | 95,0 % | −1,9 % |
| Semaine précédente | 25,9 % | 93,7 % | −6,5 % |

L'erreur par produit et par jour est forte. C'est normal : on vend souvent zéro ou un article. Le modèle
donne une moyenne attendue, utile une fois additionnée.

## L'horizon de 6 mois

### Le défaut

Au-delà de quelques semaines, le modèle se nourrit de ses propres prévisions et dérive. Il est aussi
instable : trois jours de décalage au départ font passer l'écart de +10,0 % à −5,1 %.

### La correction

1. Les 28 premiers jours viennent du modèle, sans changement.
2. Ensuite, le niveau de chaque magasin et de chaque mois vient de l'an dernier, multiplié par la tendance du
   magasin. Cette tendance compare les 364 derniers jours aux 364 précédents, à produits comparables.
3. Le modèle garde la répartition par produit et par jour.

Le code est dans `src/horizon_long.py`.

### La mesure

Six semestres passés sont rejoués, chacun avec deux jours de départ. Les quatre premiers (mi-2023 à
mi-2025) servent à choisir. Les deux derniers (mi-2025 à mi-2026) servent à vérifier.

Écart de chiffre d'affaires du réseau sur les semestres de vérification :

| Période prévue d'un bloc | Modèle seul | Méthode livrée | Reprise de l'an dernier |
|---|---|---|---|
| 28/06/2025 au 28/12/2025 | +10,0 % | **+1,3 %** | −3,5 % |
| 01/07/2025 au 31/12/2025 | −5,1 % | **−0,6 %** | −3,9 % |
| 29/12/2025 au 30/06/2026 | +16,6 % | **+4,1 %** | −0,6 % |
| 01/01/2026 au 30/06/2026 | +6,9 % | **+3,8 %** | −0,3 % |
| Écart moyen, sans le signe | 9,6 % | **2,4 %** | 2,1 % |

Au niveau des magasins :

| Mesure | Modèle seul | Méthode livrée | Reprise de l'an dernier |
|---|---|---|---|
| Erreur par magasin et par semestre | 9,9 % | **3,3 %** | 4,9 % |
| Erreur par magasin et par mois | 10,4 % | **5,7 %** | 7,4 % |

### Ce qu'il faut savoir sur ce choix

- **La vérification n'est pas aveugle.** Le défaut du modèle avait été repéré sur ces deux derniers
  semestres, avant la correction.
- **Le critère de choix a changé en cours de route.** Le premier était l'erreur par magasin et par mois. Il
  plaçait en tête un mélange à parts égales entre modèle et an dernier (5,2 % contre 5,5 %). Le critère
  retenu est l'erreur par magasin sur le semestre, car c'est la question de l'atterrissage. La méthode
  livrée y est première (2,7 % contre 3,4 % pour le mélange). Ce changement a été fait après avoir vu les
  résultats de vérification.
- **Les deux jours de départ par semestre** et le recalage en euros plutôt qu'en quantités ont aussi été
  ajoutés après les premiers résultats.
- **Le modèle apporte peu à cet horizon.** La règle « an dernier × tendance », sans modèle, donne 3,6 %
  d'erreur par magasin sur le semestre, contre 3,3 %. Le modèle sert surtout aux 28 premiers jours et au
  détail par produit.
- **D'autres durées de tendance étaient un peu meilleures en vérification** (182 jours : 2,7 %). Elles n'ont
  pas été retenues : ce serait choisir après coup.

Toutes les variantes sont dans `results/backtest/horizon_long/synthese_scenario1.csv`.

## Les fourchettes

La fourchette P10–P90 donne deux bornes. Le réel doit y tomber 8 fois sur 10. Elle est réglée sur les
erreurs passées : tests à 28 jours pour le début, semestres de choix pour la suite.

| Sur les semestres de vérification | Le réel tombe dedans |
|---|---|
| Par magasin et par mois | 79 % |
| Par magasin et par semestre | 90 % |
| Réseau, par mois | 75 % |
| Réseau, par semestre | 2 fois sur 4 |

Elle est correcte par magasin. Elle est trop étroite pour le total du réseau.

## La météo, un essai non retenu

| Prévision à 28 jours | Erreur par magasin et par jour | Biais |
|---|---|---|
| Sans météo (scénario 1) | 15,5 % | +3,0 % |
| Avec la météo connue au moment de prévoir (scénario 2) | 17,0 % | +7,4 % |
| Avec une météo parfaitement devinée (théorique) | 14,3 % | +2,9 % |

Le premier essai semblait gagnant. Il utilisait la météo réelle, connue seulement après coup. Avec la météo
normale de la saison, la seule disponible, la prévision est moins bonne. Le scénario 2 reste visible pour
montrer cette démarche. L'effet de la météo est en plus accentué dans ces données.

## Du volume au chiffre d'affaires et au personnel

- **Chiffre d'affaires** = prix moyen × articles par ticket × nombre de tickets. Sans réglage, on retrouve
  exactement la prévision du modèle.
- **Tickets prévus** = volume prévu / articles par ticket habituels du magasin (8 dernières semaines).
- **Écarts** : prix, volume et mix s'additionnent exactement. L'effet prix est nul ici, car les prix futurs
  sont connus dans ces données.
- **Personnel** : pour chaque heure, on prend le plus grand besoin entre euros à vendre, tickets à encaisser
  et effectif minimum.

## Les hypothèses à valider avec le métier

| Hypothèse | Valeur | Réglable dans l'application |
|---|---|---|
| Ventes par heure de vendeur | 120 € | oui |
| Tickets par heure de vendeur | 8 | oui |
| Effectif minimum par heure | 2 | oui |
| Temps plein mensuel | 151,67 h | oui |
| Hausse due à une promotion | médiane observée dans l'historique | oui |
| Poids d'une journée en rupture | 0,5 avec ventes, 0,1 sans vente | non |

**Attention aux hausses proposées.** « Mise en avant » et « cadeau » n'ont été joués qu'en décembre. Leur
hausse mesurée contient celle de Noël. Il faut la corriger à la baisse.

## Les limites

- Données fabriquées : le modèle retrouve des règles qu'un programme y a mises.
- Deux semestres de vérification seulement.
- Fourchette trop étroite au total du réseau.
- L'erreur à 28 jours grandit au fil des semaines.
- Un magasin ouvert depuis moins d'un an n'a pas de « même période l'an dernier ». Ce cas n'a pas été testé.
- Aucun suivi automatique en production.

## Refaire les calculs

```bash
uv run python main.py --skip-data          # tests, prévisions, résultats
uv run python -m src.horizon_long --simuler   # rejoue les semestres passés, puis compare (long)
uv run python -m src.chiffres              # chiffres clés
```
