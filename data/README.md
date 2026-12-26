# Les données

> **Données entièrement synthétiques, enseigne fictive.** Aucun chiffre ne vient d'un vrai commerçant.

Tout est fabriqué par `src/generate_data.py`, avec un tirage fixe : à météo égale, on retrouve les mêmes données.

**Une exception : la météo.** `referentiel/weather.csv` contient la météo passée des 12 villes, fournie par
[Open-Meteo](https://open-meteo.com/) (licence CC BY 4.0). Elle a été téléchargée une fois. L'application ne se
connecte à rien.

## Le périmètre

- 12 magasins dans de vraies villes françaises, plus un canal `ONLINE` (le site internet).
- 60 produits en 8 familles. Quatre ont été lancés en cours de route.
- 5 ans d'historique, du 01/07/2021 au 30/06/2026. Les prix, promotions et horaires vont jusqu'à fin 2026.
- 56 campagnes promotionnelles de six types.

## Les fichiers

`referentiel/` (CSV)

| Fichier | Une ligne par | Contenu |
|---|---|---|
| `stores.csv` | magasin | ville, région, taille, surface |
| `store_hours.csv` | magasin et jour de semaine | heures d'ouverture |
| `products.csv` | produit | famille, marque, prix de base, date de lancement |
| `promo_calendar.csv` | campagne | type, dates, remise, magasins ou Online |
| `promo_scope.csv` | campagne et produit | produits concernés |
| `inflation.csv` | mois | indice des prix |
| `weather.csv` | magasin et jour | température, pluie, écart à la normale |

`transactions/` (Parquet)

| Fichier | Une ligne par | Contenu |
|---|---|---|
| `sales_daily.parquet` | magasin, produit et jour | quantité, prix, chiffre d'affaires, rupture, promotion |
| `traffic_daily.parquet` | magasin et jour | nombre de tickets |
| `sales_hourly.parquet` | magasin, jour et heure | chiffre d'affaires et tickets |

`sales_daily.parquet` compte 1 363 726 lignes. 46 % ont une quantité nulle et 1,1 % sont en rupture.

## Ce que le programme y a mis

- Des rythmes : samedi fort en magasin, saisons par famille, fêtes de fin d'année, jours fériés.
- Une tendance propre à chaque magasin. Le canal Online croît vite.
- L'inflation des prix.
- Un effet différent pour chaque type de promotion, avec un creux après les remises.
- Des ruptures de stock, qui limitent les ventes.
- Un effet de la météo, **accentué exprès** pour être visible.

Le modèle ne connaît pas ces règles. Il doit les retrouver.

## Les refaire

```bash
uv run python -m src.generate_data
```

La météo est relue dans `referentiel/weather.csv`, sans connexion : les données refaites sont les mêmes que celles
fournies. Git voit pourtant les `.parquet` modifiés : ils notent les versions de pandas et pyarrow, le contenu est le même.

Pour redemander la météo à Open-Meteo :

```bash
uv run python -m src.generate_data --refresh-weather
```

Les valeurs renvoyées ont un peu changé depuis le premier téléchargement : les fichiers fournis sont alors
remplacés par des données légèrement différentes. Pour les retrouver : `git checkout data results`.

Treize contrôles s'exécutent à chaque fois (sommes par heure et par jour, prix positifs, etc.). Leur résultat est
dans `results/data_quality_report.txt`.
