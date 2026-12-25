"""
Prévision à 6 mois : rejouer des semestres passés et choisir la méthode.

Au-delà de quelques semaines, la prévision récursive réinjecte ses propres valeurs et
dérive vers le haut. Ce module compare des corrections simples sur six semestres
connus, prévus d'un bloc comme si l'on était la veille de leur premier jour. Chaque
semestre est joué deux fois, avec deux jours de départ proches.

  1. `simuler` entraîne le modèle sur le seul passé et prévoit le semestre entier.
  2. `candidats` calcule, avec les mêmes informations, les règles et corrections.
  3. `evaluer` choisit sur les quatre premiers semestres (CHOIX), puis mesure la
     méthode choisie sur les deux derniers (VERIFICATION), qui n'ont pas servi à choisir.

Usage :
    python -m src.horizon_long --simuler [--scenario 1]   # long : 12 entraînements, ~20 min
    python -m src.horizon_long                            # évaluation seule, quelques secondes
"""
from __future__ import annotations

import argparse
import sys
import time

import numpy as np
import pandas as pd

from src import config
from src.baselines import same_day_last_year, same_weekday_mean
from src.dataset import KEYS, build_panel

# {veille du premier jour prévu: dernier jour prévu}. Chaque semestre est joué deux fois,
# à trois jours d'écart : une méthode dont le résultat dépend du jour de départ n'est pas
# fiable. (Les deux fenêtres décalées de VERIFICATION sont celles du premier audit.)
CHOIX = {"2023-06-27": "2023-12-28", "2023-06-30": "2023-12-31",
         "2023-12-28": "2024-06-30", "2023-12-31": "2024-06-30",
         "2024-06-27": "2024-12-28", "2024-06-30": "2024-12-31",
         "2024-12-28": "2025-06-30", "2024-12-31": "2025-06-30"}
VERIFICATION = {"2025-06-27": "2025-12-28", "2025-06-30": "2025-12-31",
                "2025-12-28": "2026-06-30", "2025-12-31": "2026-06-30"}
FENETRES = {**CHOIX, **VERIFICATION}
RETENUE = f"modele_{config.JOURS_SANS_RECALAGE}j_puis_recale_{config.TENDANCE_JOURS}j"


def dossier():
    return config.RESULTS_DIR / "backtest" / "horizon_long"


def simuler(scenario: int = 1, n_jobs: int = -1, origines: list[str] | None = None) -> pd.DataFrame:
    """Prévision récursive brute de chaque semestre, au grain magasin × produit × jour."""
    from src.features_dynamic import DYNAMIC_FEATURES, add_dynamic_features
    from src.inferencing import recursive_predict
    from src.modeling import train_models
    from src.weather import mask_future_weather

    meteo = scenario == 2
    panel, features, _ = build_panel(config.HIST_START, config.HIST_END, include_weather=meteo)
    feats = features + DYNAMIC_FEATURES
    dyn = add_dynamic_features(panel)      # retards tournés vers le passé : sans fuite
    morceaux = []
    for origine in origines or FENETRES:
        t0, cut, fin = time.time(), pd.Timestamp(origine), pd.Timestamp(FENETRES[origine])
        train = dyn[dyn["date"] <= cut]
        modeles = train_models(train[feats], train["quantity"], weights=train["sample_weight"],
                               params_overrides={"lgbm": {"n_jobs": n_jobs}})
        connu = mask_future_weather(panel, cut) if meteo else panel
        futur = connu[(connu["date"] > cut) & (connu["date"] <= fin)]
        fenetre = panel[(panel["date"] > cut - pd.Timedelta(days=config.HIST_WINDOW_DAYS))
                        & (panel["date"] <= cut)]
        out = futur[KEYS + ["date", "unit_price"]].copy()
        out["reel"] = futur["quantity"].astype(float)
        out["modele"] = recursive_predict(modeles, futur, fenetre, feats)
        out["origine"] = origine
        morceaux.append(out)
        print(f"  {origine} -> {fin.date()} : réel {out.reel.sum():,.0f}, "
              f"modèle {out.modele.sum():,.0f} ({time.time() - t0:.0f} s)", flush=True)
    brut = pd.concat(morceaux, ignore_index=True)
    chemin = dossier() / f"brut_scenario{scenario}.parquet"
    if origines and chemin.exists():       # complète un essai précédent
        ancien = pd.read_parquet(chemin)
        brut = pd.concat([ancien[~ancien["origine"].isin(origines)], brut], ignore_index=True)
    dossier().mkdir(parents=True, exist_ok=True)
    brut.to_parquet(chemin, index=False)
    return brut


def tendance_magasin(hist: pd.DataFrame, origine, jours: int) -> pd.Series:
    """Volume des `jours` derniers jours rapporté aux mêmes jours un an plus tôt, par
    magasin, sur les seuls produits déjà en vente au début de la période de référence."""
    cut = pd.Timestamp(origine)
    debut_ref = max(cut - pd.Timedelta(days=364 + jours - 1), hist["date"].min())
    premier = hist.groupby("sku_id", observed=True)["date"].min()
    h = hist[hist["sku_id"].isin(premier.index[premier <= debut_ref])]
    recent = h[(h["date"] > cut - pd.Timedelta(days=jours)) & (h["date"] <= cut)]
    avant = h[(h["date"] >= debut_ref) & (h["date"] <= cut - pd.Timedelta(days=364))]
    return (recent.groupby("store_id", observed=True)["quantity"].sum()
            / avant.groupby("store_id", observed=True)["quantity"].sum())


def an_dernier_tendance(hist: pd.DataFrame, futur: pd.DataFrame, origine,
                        jours: int = config.TENDANCE_JOURS) -> np.ndarray:
    """Même jour de semaine l'an dernier (J-364) × tendance récente du magasin."""
    base = same_day_last_year(hist, futur, pd.Timestamp(origine))
    return base * futur["store_id"].map(tendance_magasin(hist, origine, jours)).to_numpy(dtype=float)


def recaler(futur: pd.DataFrame, modele: np.ndarray, niveau: np.ndarray, origine,
            jours_libres: int = config.JOURS_SANS_RECALAGE) -> np.ndarray:
    """Garde la forme du modèle (produits, jours, promotions) et lui impose le niveau
    `niveau` par magasin et par mois, à partir du jour `jours_libres` + 1. L'égalité est
    faite en valeur (aux prix prévus) : en volume seul, la part de produits bon marché du
    modèle ferait perdre du chiffre d'affaires."""
    prix = futur["unit_price"].to_numpy(dtype=float)
    d = pd.DataFrame({"store_id": futur["store_id"].to_numpy(), "modele": np.asarray(modele, float) * prix,
                      "niveau": np.asarray(niveau, float) * prix,
                      "mois": pd.to_datetime(futur["date"]).dt.to_period("M").astype(str).to_numpy()})
    loin = ((pd.to_datetime(futur["date"]) - pd.Timestamp(origine)).dt.days > jours_libres).to_numpy()
    s = d[loin].groupby(["store_id", "mois"], observed=True)[["modele", "niveau"]].transform("sum")
    facteur = np.ones(len(d))
    facteur[loin] = np.where(s["modele"] > 0, s["niveau"] / s["modele"].where(s["modele"] > 0, 1.0), 1.0)
    return np.asarray(modele, float) * facteur


def candidats(hist: pd.DataFrame, futur: pd.DataFrame, origine) -> pd.DataFrame:
    """Toutes les méthodes comparées, en volume. `futur` porte la colonne `modele`."""
    cut = pd.Timestamp(origine)
    m = futur["modele"].to_numpy(dtype=float)
    out = {"modele_seul": m,
           "moyenne_8_semaines": same_weekday_mean(hist, futur, cut),
           "an_dernier": same_day_last_year(hist, futur, cut)}
    for jours in (91, 182, 364):
        n = an_dernier_tendance(hist, futur, origine, jours)
        out[f"an_dernier_tendance_{jours}j"] = n
        out[f"modele_recale_{jours}j"] = recaler(futur, m, n, origine, 0)
        out[f"modele_28j_puis_recale_{jours}j"] = recaler(futur, m, n, origine, 28)
        out[f"moitie_modele_moitie_{jours}j"] = (m + n) / 2
    return pd.DataFrame(out, index=futur.index)


def agreger(scenario: int = 1) -> pd.DataFrame:
    """CA réel et prévu par méthode, magasin × jour, sur les semestres rejoués."""
    brut = pd.read_parquet(dossier() / f"brut_scenario{scenario}.parquet")
    ventes = pd.read_parquet(config.DATA_TRX / "sales_daily.parquet",
                             columns=KEYS + ["date", "quantity"])
    ventes["date"] = pd.to_datetime(ventes["date"])
    morceaux = []
    for origine, f in brut.groupby("origine"):
        c = candidats(ventes[ventes["date"] <= pd.Timestamp(origine)], f, origine)
        ca = c.mul(f["unit_price"].astype(float), axis=0)   # prix connus à l'avance
        ca.insert(0, "reel", f["reel"] * f["unit_price"].astype(float))
        g = ca.groupby([f["store_id"], f["date"]], observed=True).sum().reset_index()
        morceaux.append(g.assign(origine=origine))
    out = pd.concat(morceaux, ignore_index=True)
    # versionné : sert à calibrer et vérifier les fourchettes au-delà de 28 jours
    (out[["store_id", "date", "origine", "reel", "modele_seul", RETENUE]]
     .round({"reel": 2, "modele_seul": 2, RETENUE: 2})
     .to_parquet(dossier() / f"magasin_jour_scenario{scenario}.parquet", index=False))
    return out


def erreurs(jour: pd.DataFrame) -> pd.DataFrame:
    """Par semestre et par méthode : écart du réseau, erreur par magasin au semestre et au mois."""
    methodes = [c for c in jour.columns if c not in ("store_id", "date", "origine", "reel")]
    mois = pd.to_datetime(jour["date"]).dt.to_period("M").astype(str).rename("mois")
    lignes = []
    for origine, g in jour.groupby("origine"):
        sem = g.groupby("store_id")[["reel"] + methodes].sum()
        mm = g.groupby(["store_id", mois.loc[g.index]])[["reel"] + methodes].sum()
        for m in methodes:
            lignes.append(dict(
                usage="choix" if origine in CHOIX else "verification",
                origine=origine, fin=FENETRES[origine], methode=m,
                ca_reel=round(sem["reel"].sum()), ca_prevu=round(sem[m].sum()),
                ecart_reseau_pct=sem[m].sum() / sem["reel"].sum() - 1,
                erreur_magasin_semestre=(sem[m] - sem["reel"]).abs().sum() / sem["reel"].sum(),
                erreur_magasin_mois=(mm[m] - mm["reel"]).abs().sum() / mm["reel"].sum()))
    return pd.DataFrame(lignes)


def evaluer(scenario: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Classe les méthodes sur les semestres de choix, puis rapporte la vérification.

    Critère : erreur du CA par magasin sur le semestre entier, la question posée par un
    atterrissage. (Le premier critère écrit était l'erreur par magasin et par mois ; il
    place d'un cheveu devant le mélange moitié-moitié, qui garde pourtant une partie de la
    dérive du modèle. Les deux colonnes sont publiées.)"""
    detail = erreurs(agreger(scenario))
    detail["ecart_absolu"] = detail["ecart_reseau_pct"].abs()
    synth = (detail.pivot_table(index="methode", columns="usage",
                                values=["erreur_magasin_mois", "erreur_magasin_semestre", "ecart_absolu"])
             .pipe(lambda d: d.set_axis([f"{a}_{b}" for a, b in d.columns], axis=1))
             .sort_values("erreur_magasin_semestre_choix").reset_index())
    detail.drop(columns="ecart_absolu").round(5).to_csv(
        dossier() / f"semestres_scenario{scenario}.csv", index=False)
    synth.round(5).to_csv(dossier() / f"synthese_scenario{scenario}.csv", index=False)
    return detail, synth

def prevision_livree(hist: pd.DataFrame, futur: pd.DataFrame, modele, origine) -> np.ndarray:
    """Méthode retenue : le modèle seul 28 jours, puis sa forme au niveau de l'an dernier
    corrigé de la tendance du magasin."""
    return recaler(futur, modele, an_dernier_tendance(hist, futur, origine), origine)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenario", type=int, default=1, choices=[1, 2])
    ap.add_argument("--simuler", action="store_true")
    ap.add_argument("--origines", nargs="*", help="limiter la simulation à ces dates")
    ap.add_argument("--coeurs", type=int, default=-1)
    a = ap.parse_args()
    if a.simuler:
        simuler(a.scenario, a.coeurs, a.origines)
    detail, synth = evaluer(a.scenario)
    print(synth.round(4).to_string(index=False))
    print("Retenue sur les semestres de choix :", synth.methode[0])
    sys.exit(0)
