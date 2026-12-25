"""
Chiffres clés de la démonstration, tirés des fichiers de résultats.

Le tableau de bord et la présentation lisent ces valeurs ; un test vérifie que le README
et docs/ ne citent rien d'autre. Écrit results/chiffres_cles.json.

Usage :  python -m src.chiffres
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from src import config
from src.horizon_long import RETENUE

SORTIE = config.RESULTS_DIR / "chiffres_cles.json"


def _fiabilite(dossier: str) -> dict:
    s = pd.read_csv(config.RESULTS_DIR / "backtest" / dossier / "summary.csv").set_index("modele")
    return {nom: {"produit_jour": float(s.WAPE[m]), "magasin_jour": float(s.WAPE_magasin_jour[m]),
                  "biais": float(s.biais_pct[m])}
            for nom, m in [("modele", "recursive"), ("moyenne_8_semaines", "moyenne_8_semaines"),
                           ("semaine_precedente", "naive_saiso"), ("an_dernier", "an_dernier")]}


def _six_mois(scenario: int = 1) -> dict:
    d = config.RESULTS_DIR / "backtest" / "horizon_long"
    det = pd.read_csv(d / f"semestres_scenario{scenario}.csv")
    v = det[det.usage == "verification"]
    noms = {"avant": "modele_seul", "apres": RETENUE, "an_dernier": "an_dernier"}
    fenetres = [{"debut": str((pd.Timestamp(o) + pd.Timedelta(days=1)).date()), "fin": g.fin.iloc[0],
                 **{k: float(g.set_index("methode").ecart_reseau_pct[m]) for k, m in noms.items()}}
                for o, g in v.groupby("origine")]
    synth = pd.read_csv(d / f"synthese_scenario{scenario}.csv").set_index("methode")
    couv = pd.read_csv(d / f"couverture_scenario{scenario}.csv")
    couv = couv[couv.usage == "verification"].set_index("lecture").couverture
    return {"fenetres": fenetres,
            "ecart_reseau_moyen": {k: float(synth.ecart_absolu_verification[m]) for k, m in noms.items()},
            "erreur_magasin_semestre": {k: float(synth.erreur_magasin_semestre_verification[m])
                                        for k, m in noms.items()},
            "erreur_magasin_mois": {k: float(synth.erreur_magasin_mois_verification[m])
                                    for k, m in noms.items()},
            "couverture": {k: float(c) for k, c in couv.items()}}


def calculer() -> dict:
    from src.cascade_ca import cascade
    from src.dataset import load_tables
    from src.etp import compute_etp
    from src import prediction_intervals as pi

    t = load_tables()
    ventes = t["sales"]
    an = pd.Timestamp(config.HIST_END).year
    ca = ventes.groupby([ventes.date.dt.year, ventes.date.dt.month > 6])["revenue"].sum()
    out = {"fiabilite_28_jours": {"base": _fiabilite("scenario1"), "meteo": _fiabilite("scenario2"),
                                  "meteo_parfaite": _fiabilite("scenario2_meteo_observee")},
           "six_mois": _six_mois(1), "six_mois_meteo": _six_mois(2), "atterrissage": {}}
    for sc in (1, 2):
        fc = pd.read_parquet(config.RESULTS_DIR / "forecast" / f"forecast_daily_scenario{sc}.parquet")
        fc["date"] = pd.to_datetime(fc["date"])
        casc = cascade(fc, ventes, t["traffic"])
        fac = pi.load_factors(sc)
        _, lo, hi = pi.aggregate_band(pi.store_day_bounds(casc, fac), rho=pi.rho_de(fac)[0],
                                      rho_magasins=pi.rho_de(fac)[1])
        realise, prevu = float(ca[an, False]), float(casc.ca_net.sum())
        out["atterrissage"][f"scenario{sc}"] = {
            "realise": realise, "prevu": prevu, "total": realise + prevu,
            "prevu_bas": lo, "prevu_haut": hi,
            "an_dernier": float(ca[an - 1].sum()), "s2_an_dernier": float(ca[an - 1, True]),
            "prevu_modele_seul": float((fc.quantity_modele * fc.unit_price).sum())}
        if sc == 1:
            _, _, mois = compute_etp(casc, t["hourly"], t["stores"])
            out["personnel"] = {"etp_reseau": float(mois.groupby("month").etp.sum().mean())}
            out["panier_moyen"] = float(casc.ca_net.sum() / casc.transactions.sum())
    ec = pd.read_csv(config.RESULTS_DIR / "ecarts" / "ecarts_scenario1.csv")
    out["ecarts"] = {c: float(ec[c].sum()) for c in
                     ("ca_prev", "ca_reel", "ecart_total", "effet_prix", "effet_volume", "effet_mix")}
    fam = pd.read_csv(config.RESULTS_DIR / "explain" / "by_family.csv")
    out["poids_familles"] = dict(zip(fam.famille, fam.importance_pct.astype(float)))
    out["donnees"] = {"lignes": len(ventes), "magasins": int((t["stores"].is_online == 0).sum()),
                      "produits": len(t["products"]), "familles": int(t["products"].product_family.nunique()),
                      "campagnes": len(t["promos"]), "part_rupture": float(ventes.is_rupture.mean()),
                      "part_zero": float(np.mean(ventes.quantity == 0))}
    return out


if __name__ == "__main__":
    c = calculer()
    SORTIE.write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(c, indent=1, ensure_ascii=False))
