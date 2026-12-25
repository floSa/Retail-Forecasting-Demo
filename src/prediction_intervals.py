"""
Prévision probabiliste — fourchettes P10 / P90.

Le moteur produit une prévision *ponctuelle* (une valeur par magasin × SKU ×
jour). Pour un usage réassort / stock de sécurité, on veut aussi une
**fourchette** : entre quelles bornes la vente réelle a-t-elle de bonnes chances
de tomber ? On la calibre **empiriquement sur le backtest**, sans réentraîner :
on connaît, sur les plis déjà joués, l'écart entre le prévu et le réel — on en
déduit de combien la réalité s'écarte typiquement de la prévision.

Méthode  :
  1. Grain de calibration = magasin × jour (le grain de pilotage, WAPE 0,155 —
     au grain SKU les ~46 % de zéros rendent la notion de fourchette peu
     parlante). On somme les SKU par magasin × jour.
  2. On mesure le ratio r = réel / prévu, et on prend ses quantiles empiriques
     P10 / P90 — d'où des facteurs multiplicatifs f10, f90 tels que
     [prévu × f10, prévu × f90] couvre ~80 % des cas.
  3. Un jeu de facteurs par semaine d'horizon (1 à 4), mesuré sur le backtest de
     28 jours, et un cinquième pour tout ce qui est au-delà, mesuré sur les semestres
     rejoués de src/horizon_long.py (semestres de CHOIX seulement).
  4. Agrégation (mois, semestre) : les aléas journaliers se compensent en partie. La
     part qui ne se compense pas (corrélation ρ) est réglée sur les mêmes semestres,
     puis la couverture est contrôlée sur ceux de VERIFICATION
     (results/backtest/horizon_long/couverture_scenario*.csv).

Usage :
    python -m src.prediction_intervals --scenario 1
"""
from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd

from src import config

# quantiles cibles de la fourchette
P_LOW, P_HIGH = 0.10, 0.90
HORIZON_WEEKS = 4                       # semaines calibrées (backtest = 28 j)
MIN_PRED = 1.0                          # magasin×jour ignoré si prévu <= 1 (ratio instable)
# Corrélation moyenne des aléas journaliers pour l'agrégation (cf. aggregate_band).
# Calibrée sur le backtest du scénario 1 : ρ=0,05 donne au cumul 28 j × magasin une
# couverture de 83 % mesurée hors du pli de calibration (ρ=0 -> 73 %, trop serré).
# Scénario 2 : 54 % seulement, son biais (+7 %) n'est pas un aléa. Fourchette à 6 mois
# ou réseau entier : trop peu de points pour vérifier.
AGG_RHO = 0.05


LOIN = HORIZON_WEEKS + 1                # facteurs au-delà de 28 jours


def _week_bucket(horizon_days: pd.Series, max_wk: int = HORIZON_WEEKS) -> pd.Series:
    """Semaine d'horizon, plafonnée à `max_wk` (5 = au-delà de 28 jours)."""
    return (((horizon_days - 1) // 7) + 1).clip(lower=1, upper=max_wk)


def _facteurs_jour(dates, factors: pd.DataFrame, hist_end) -> tuple[np.ndarray, np.ndarray]:
    """Facteurs bas et haut de chaque jour. Sans facteurs au-delà de 28 jours (semestres
    non rejoués), la fourchette est extrapolée en √(horizon)."""
    horizon = (pd.to_datetime(dates) - pd.Timestamp(hist_end)).dt.days.clip(lower=1)
    fmap = factors.set_index("wk")
    wk = _week_bucket(horizon, int(fmap.index.max()))
    f10, f90 = wk.map(fmap.f10).to_numpy(float), wk.map(fmap.f90).to_numpy(float)
    if LOIN not in fmap.index:
        grow = np.sqrt((horizon / (HORIZON_WEEKS * 7)).clip(lower=1.0)).to_numpy()
        f10, f90 = 1.0 - (1.0 - f10) * grow, 1.0 + (f90 - 1.0) * grow
    return f10, f90


def rho_de(factors: pd.DataFrame) -> tuple[float, float]:
    """(ρ entre les jours d'un magasin, ρ entre magasins)."""
    if "rho" not in factors:
        return AGG_RHO, AGG_RHO
    return float(factors["rho"].iloc[0]), float(factors["rho_magasins"].iloc[0])


def _semestres(scenario: int) -> pd.DataFrame | None:
    from src import horizon_long as hl
    p = hl.dossier() / f"magasin_jour_scenario{scenario}.parquet"
    if not p.exists():
        return None
    d = pd.read_parquet(p).rename(columns={hl.RETENUE: "val"})
    d["date"] = pd.to_datetime(d["date"])
    d["horizon"] = (d["date"] - pd.to_datetime(d["origine"])).dt.days
    d["mois"] = d["date"].dt.to_period("M").astype(str)
    d["usage"] = np.where(d["origine"].isin(list(hl.CHOIX)), "choix", "verification")
    return d


LECTURES = {"magasin × mois": ["store_id", "mois"], "magasin × semestre": ["store_id"],
            "réseau × mois": ["mois"], "réseau × semestre": []}


def _ecarts_semestres(d: pd.DataFrame, factors: pd.DataFrame) -> pd.DataFrame:
    """Réel, prévu et demi-fourchettes par magasin et par jour des semestres rejoués."""
    b = pd.concat([store_day_bounds(g[["store_id", "date", "val"]], factors, value="val", hist_end=o)
                   .merge(g[["store_id", "date", "reel", "usage", "origine", "mois"]],
                          on=["store_id", "date"]) for o, g in d.groupby("origine")], ignore_index=True)
    # mois entamé : pas une lecture mensuelle
    b["mois_plein"] = b.groupby(["origine", "mois"])["date"].transform("nunique") >= 20
    b["dlo"], b["dhi"] = b["val"] - b["lo"], b["hi"] - b["val"]
    b["dlo2"], b["dhi2"] = b["dlo"] ** 2, b["dhi"] ** 2
    return b


def couverture_semestres(b: pd.DataFrame, rho: float, rho_magasins: float) -> pd.DataFrame:
    """Part des cas où le réel tombe dans la fourchette, à quatre niveaux de lecture."""
    sommes, sorties = ["reel", "val", "dlo", "dhi", "dlo2", "dhi2"], []
    for nom, cles in LECTURES.items():
        x = b[b["mois_plein"]] if "mois" in cles else b
        base = ["usage", "origine"] + [c for c in cles if c != "store_id"]
        g = x.groupby(base + ["store_id"], as_index=False)[sommes].sum()
        for c in ("dlo", "dhi"):
            g[c] = np.sqrt((1 - rho) * g[c + "2"] + rho * g[c] ** 2)
            g[c + "2"] = g[c] ** 2
        if "store_id" not in cles:
            g = g.groupby(base, as_index=False)[sommes].sum()
            for c in ("dlo", "dhi"):
                g[c] = np.sqrt((1 - rho_magasins) * g[c + "2"] + rho_magasins * g[c] ** 2)
        ok = (g["reel"] >= g["val"] - g["dlo"]) & (g["reel"] <= g["val"] + g["dhi"])
        sorties.append(ok.groupby(g["usage"]).agg(couverture="mean", n="size").reset_index()
                       .assign(lecture=nom))
    return pd.concat(sorties, ignore_index=True)[["lecture", "usage", "couverture", "n"]]


def _regler_rho(b: pd.DataFrame) -> tuple[float, float]:
    """Les deux ρ dont la couverture, sur les semestres de choix, est la plus proche de 80 %.
    Réglage sur les mois : il y en a six fois plus que de semestres."""
    cible, grille = P_HIGH - P_LOW, np.round(np.arange(0.0, 0.41, 0.01), 2)

    def meilleur(lecture, calcule):
        def ecart(r):
            c = calcule(r)
            return abs(c[(c.lecture == lecture) & (c.usage == "choix")].couverture.iloc[0] - cible)
        return float(min(grille, key=ecart))
    rho = meilleur("magasin × mois", lambda r: couverture_semestres(b, r, 0.0))
    return rho, meilleur("réseau × mois", lambda r: couverture_semestres(b, rho, r))


def calibrate(scenario: int) -> pd.DataFrame:
    """Calibre les facteurs f10/f90 par semaine d'horizon depuis le backtest.

    Retourne un DataFrame [wk, f10, f90, n, couverture] et l'écrit dans
    results/forecast/pi_factors_scenario{scenario}.csv."""
    bt = config.RESULTS_DIR / "backtest" / f"scenario{scenario}" / "results.parquet"
    if not bt.exists():
        raise FileNotFoundError(
            f"Backtest manquant ({bt}). Lancer d'abord : "
            f"python -m src.backtest --scenario {scenario}")
    r = pd.read_parquet(bt)

    # SKU -> magasin × jour (grain pilotage), sur la prévision livrée (récursive)
    sd = (r.groupby(["fold", "store_id", "date", "horizon"], as_index=False)
          .agg(real=("y_true", "sum"), pred=(config.OPERATIONAL_PRED, "sum")))
    sd = sd[sd.pred > MIN_PRED].copy()
    sd["ratio"] = sd.real / sd.pred
    sd["wk"] = _week_bucket(sd.horizon)

    fac = (sd.groupby("wk").ratio
           .quantile([P_LOW, P_HIGH]).unstack()
           .rename(columns={P_LOW: "f10", P_HIGH: "f90"}))
    fac["n"] = sd.groupby("wk").size()

    # couverture réelle de l'intervalle par semaine (contrôle de calibration)
    chk = sd.merge(fac[["f10", "f90"]], left_on="wk", right_index=True)
    inside = (chk.ratio >= chk.f10) & (chk.ratio <= chk.f90)
    fac["couverture"] = chk.assign(inside=inside).groupby("wk").inside.mean()

    fac = fac.reset_index()
    d = _semestres(scenario)
    if d is not None:                 # au-delà de 28 jours : semestres rejoués
        loin = d[(d.usage == "choix") & (d.horizon > HORIZON_WEEKS * 7) & (d.val > 20)]
        q = (loin.reel / loin.val).quantile([P_LOW, P_HIGH]).to_numpy()
        dedans = (loin.reel / loin.val).between(*q).mean()
        fac.loc[len(fac)] = [LOIN, q[0], q[1], len(loin), dedans]
        fac["wk"], fac["n"] = fac["wk"].astype(int), fac["n"].astype(int)
        fac["rho"], fac["rho_magasins"] = _regler_rho(_ecarts_semestres(d[d.usage == "choix"], fac))
        from src.horizon_long import dossier
        couverture_semestres(_ecarts_semestres(d, fac), *rho_de(fac)).round(4).to_csv(
            dossier() / f"couverture_scenario{scenario}.csv", index=False)
    out = config.RESULTS_DIR / "forecast" / f"pi_factors_scenario{scenario}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    fac.to_csv(out, index=False)
    return fac


def load_factors(scenario: int) -> pd.DataFrame | None:
    p = config.RESULTS_DIR / "forecast" / f"pi_factors_scenario{scenario}.csv"
    return pd.read_csv(p) if p.exists() else None


def add_line_intervals(forecast_df: pd.DataFrame, factors: pd.DataFrame,
                       hist_end=None) -> pd.DataFrame:
    """Ajoute quantity_p10/p90 et ca_p10/p90 à la prévision quotidienne.

    Le facteur magasin×jour est appliqué uniformément aux SKU de ce jour (la
    calibration est au grain magasin×jour) : la somme des bornes par SKU
    redonne bien la borne au grain magasin×jour."""
    df = forecast_df.copy()
    f10, f90 = _facteurs_jour(df["date"], factors, hist_end or config.HIST_END)
    df["quantity_p10"] = (df["quantity_pred"] * f10).clip(lower=0)
    df["quantity_p90"] = df["quantity_pred"] * f90
    df["ca_p10"] = (df["ca_pred"] * f10).clip(lower=0)
    df["ca_p90"] = df["ca_pred"] * f90
    return df


def store_day_bounds(df_lines: pd.DataFrame, factors: pd.DataFrame,
                     value="ca_net", date_col="date", hist_end=None) -> pd.DataFrame:
    """Réduit des lignes (…×SKU×jour) au grain magasin×jour et pose la fourchette.

    Utilisé côté dashboard sur la cascade CA (`ca_net`) : la fourchette relative
    du CA est celle du volume (CA ∝ volume à hypothèses données), donc on
    applique le même facteur magasin×jour. Retourne [store_id, date, month,
    val, lo, hi] avec lo/hi = bornes au grain magasin×jour."""
    sd = (df_lines.groupby(["store_id", date_col], as_index=False)[value].sum()
          .rename(columns={value: "val"}))
    f10, f90 = _facteurs_jour(sd[date_col], factors, hist_end or config.HIST_END)
    sd["lo"] = (sd["val"] * f10).clip(lower=0)
    sd["hi"] = sd["val"] * f90
    sd["month"] = pd.to_datetime(sd[date_col]).dt.to_period("M").astype(str)
    return sd


def aggregate_band(store_day: pd.DataFrame, value="val", low="lo",
                   high="hi", rho: float = AGG_RHO,
                   rho_magasins: float | None = None) -> tuple[float, float, float]:
    """Agrège une fourchette sur un ensemble de lignes magasin × jour.

    Les aléas se compensent en partie : σ_agg = √[(1−ρ)·Σσ² + ρ·(Σσ)²]. ρ=0 suppose des
    jours indépendants (trop serré), ρ=1 des erreurs toutes dans le même sens (trop large).
    On agrège d'abord les jours de chaque magasin, puis les magasins entre eux.
    Retourne (point, borne_basse, borne_haute)."""
    def cumule(dev, r=rho):
        return np.sqrt((1 - r) * (dev ** 2).sum() + r * dev.sum() ** 2)

    point = float(store_day[value].sum())
    dev = pd.DataFrame({"s": store_day["store_id"].to_numpy(),
                        "lo": (store_day[value] - store_day[low]).clip(lower=0).to_numpy(),
                        "hi": (store_day[high] - store_day[value]).clip(lower=0).to_numpy()})
    par_magasin = pd.DataFrame([(cumule(g["lo"]), cumule(g["hi"])) for _, g in dev.groupby("s")],
                               columns=["lo", "hi"])
    r = rho if rho_magasins is None else rho_magasins
    s_lo, s_hi = float(cumule(par_magasin["lo"], r)), float(cumule(par_magasin["hi"], r))
    return point, max(point - s_lo, 0.0), point + s_hi


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenario", type=int, default=1, choices=[1, 2])
    a = ap.parse_args()
    fac = calibrate(a.scenario)
    print(f"=== Facteurs de fourchette P{int(P_LOW*100)}/P{int(P_HIGH*100)} "
          f"— scénario {a.scenario} ===")
    print(fac.round(3).to_string(index=False))
    print(f"\nCouverture visée {int((P_HIGH - P_LOW) * 100)}% ; "
          f"moyenne obtenue {fac.couverture.mean():.1%} (grain magasin×jour).")
    print(f"-> results/forecast/pi_factors_scenario{a.scenario}.csv")
    sys.exit(0)
