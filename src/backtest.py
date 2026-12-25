"""
Backtest rolling-origin à plusieurs périodes glissantes (« plis »).
WAPE (erreur absolue rapportée aux ventes) et biais, déclinés par magasin, famille,
produit et horizon. Jamais le MAPE : il explose sur les ventes à zéro.

Pour chaque pli : réentraînement sur le passé, évaluation de l'horizon
suivant en directe / récursive / hybride (α = médiane des plis PRÉCÉDENTS, 0,5 au
premier : le choisir sur le pli évalué reviendrait à regarder la réponse).

La prévision livrée (src/forecast.py) est la RÉCURSIVE : c'est elle qui est
déclinée par segment. Elle est comparée à trois règles simples sur les mêmes
jours : semaine précédente, moyenne des 8 derniers mêmes jours de semaine,
même jour l'an dernier.

Usage :
    python -m src.backtest --scenario 1 [--mode fast|ensemble] [--folds 4] [--horizon 28]

Scénarios :
    1 = base : calendaire + promos, sans signaux externes.
    2 = base + météo : ajout de la météo (anomalie de température, pluie).
        La météo de la période évaluée n'est pas connue au moment de prévoir : elle
        est remplacée par la normale saisonnière, comme en prévision réelle.
        `--meteo observee` donne la borne haute (météo parfaitement prévue), écrite
        à part dans results/backtest/scenario2_meteo_observee/.
"""
from __future__ import annotations

import argparse
import sys
import time
from typing import Any, Dict

import numpy as np
import pandas as pd

from src import config
from src.baselines import same_day_last_year, same_weekday_mean, seasonal_naive
from src.dataset import KEYS, build_panel
from src.features_dynamic import add_dynamic_features
from src.inferencing import direct_predict, recursive_predict
from src.modeling import bias, bias_pct, train_models, wape
from src.weather import mask_future_weather

ALPHA_DEFAUT = 0.5   # premier pli : aucun pli antérieur pour calibrer
MODELES = [("directe", "pred_dir"), ("recursive", "pred_rec"), ("hybride", "pred_hyb"),
           ("naive_saiso", "pred_naive"), ("moyenne_8_semaines", "pred_moy8"),
           ("an_dernier", "pred_n1")]


def alpha_from_past(past_alphas: list[float]) -> float:
    """α du pli courant : médiane des meilleurs α des plis déjà joués."""
    return float(np.median(past_alphas)) if past_alphas else ALPHA_DEFAUT


def summarize(results: pd.DataFrame) -> pd.DataFrame:
    """WAPE et biais par méthode, au grain fin et aux grains de pilotage."""
    cols = ["y_true"] + [c for _, c in MODELES]
    sd = results.groupby(["store_id", "date"], observed=True)[cols].sum()
    s28 = results.groupby(["store_id", "fold"], observed=True)[cols].sum()
    return pd.DataFrame([{**_metrics_row(n, results.y_true, results[c]),
                          "WAPE_magasin_jour": wape(sd.y_true, sd[c]),
                          "WAPE_magasin_pli": wape(s28.y_true, s28[c])} for n, c in MODELES])


def _metrics_row(name: str, y, p) -> dict:
    return dict(modele=name, WAPE=wape(y, p), biais=bias(y, p), biais_pct=bias_pct(y, p))


def run_backtest(scenario: int = 1, mode: str | None = None,
                 n_folds: int = config.BACKTEST_N_FOLDS,
                 horizon: int = config.BACKTEST_HORIZON_DAYS,
                 out_dir=None, meteo: str = "connue") -> Dict[str, Any]:
    t0 = time.time()
    include_weather = scenario == 2
    print(f"=== Backtest scénario {scenario} "
          f"({'avec' if include_weather else 'sans'} météo), "
          f"mode {mode or config.MODEL_MODE}, {n_folds} plis × {horizon} j ===")

    panel, features, _ = build_panel(config.HIST_START, config.HIST_END,
                                     include_weather=include_weather)
    assert not panel.quantity.isna().any(), "trous dans le panel historique"
    print(f"Panel : {len(panel):,} lignes, {len(features)} features")

    # features dynamiques des lignes de TRAIN : calculées une fois sur tout
    # l'historique (lags strictement rétrospectifs -> pas de fuite pour le train)
    panel_dyn = add_dynamic_features(panel)
    last = panel["date"].max()

    all_results, fold_metrics, alphas_folds = [], [], []
    alph_grid = np.round(np.linspace(0.0, 1.0, 11), 2)

    for i in range(n_folds, 0, -1):
        cut = last - pd.Timedelta(days=horizon * i)
        fold_no = n_folds - i + 1
        val_mask = (panel["date"] > cut) & (panel["date"] <= cut + pd.Timedelta(days=horizon))
        # ce que l'on sait au soir du cutoff : pas la météo des 28 jours suivants
        known = (mask_future_weather(panel, cut) if include_weather and meteo == "connue"
                 else panel)
        val = known[val_mask]
        train = panel_dyn[panel_dyn["date"] <= cut]
        y_true = val["quantity"].values.astype(float)
        print(f"\n[Pli {fold_no}] train <= {cut.date()} ({len(train):,} l.) | "
              f"val {val['date'].min().date()} -> {val['date'].max().date()} ({len(val):,} l.)")

        feats = features + [c for c in add_dynamic_cols() if c in train.columns]
        models = train_models(train[feats], train["quantity"],
                              weights=train["sample_weight"], mode=mode)

        # --- directe : cible masquée après le cutoff ---
        masked = known[known["date"] <= cut + pd.Timedelta(days=horizon)].copy()
        masked.loc[masked["date"] > cut, "quantity"] = np.nan
        pred_dir = direct_predict(models, masked, val.index, feats)

        # --- récursive ---
        hist_window = panel[(panel["date"] > cut - pd.Timedelta(days=config.HIST_WINDOW_DAYS))
                            & (panel["date"] <= cut)]
        pred_rec = recursive_predict(models, val, hist_window, feats).values

        # --- hybride : α des plis précédents ; le meilleur α du pli sert aux suivants ---
        alpha = alpha_from_past(alphas_folds)
        pred_hyb = alpha * pred_rec + (1 - alpha) * pred_dir
        best_alpha, best_w = ALPHA_DEFAUT, np.inf
        for a in alph_grid:
            wp = wape(y_true, a * pred_rec + (1 - a) * pred_dir)
            if np.isfinite(wp) and wp < best_w:
                best_w, best_alpha = wp, a
        alphas_folds.append(best_alpha)

        # --- règles simples, sur les mêmes lignes ---
        hist_real = panel.loc[panel["date"] <= cut, KEYS + ["date", "quantity"]]
        pred_naive = seasonal_naive(hist_real, val, cutoff=cut, m=config.SEASONAL_NAIVE_LAG)

        res = val[KEYS + ["date", "product_family"]].copy()
        res["y_true"] = y_true
        res["pred_dir"], res["pred_rec"] = pred_dir, pred_rec
        res["pred_hyb"], res["pred_naive"] = pred_hyb, pred_naive
        res["pred_moy8"] = same_weekday_mean(hist_real, val, cut)
        res["pred_n1"] = same_day_last_year(hist_real, val, cut)
        res["horizon"] = (res["date"] - cut).dt.days
        res["fold"] = fold_no
        all_results.append(res)

        met = pd.DataFrame([_metrics_row(n, y_true, res[c]) for n, c in MODELES]
                           ).assign(fold=fold_no)
        fold_metrics.append(met)
        print(met.to_string(index=False), f"\n  alpha utilisé : {alpha} | meilleur a posteriori : {best_alpha}")

    results = pd.concat(all_results, ignore_index=True)
    best_alpha = float(np.median(alphas_folds))

    summary = summarize(results)
    op = config.OPERATIONAL_PRED

    def _seg(col):
        cols = ["y_true", op, "pred_naive", "pred_moy8"]
        return (results.groupby(col, observed=True)[cols]
                .apply(lambda d: pd.Series({
                    "WAPE_modele": wape(d.y_true, d[op]),
                    "WAPE_naive": wape(d.y_true, d.pred_naive),
                    "WAPE_moyenne_8_semaines": wape(d.y_true, d.pred_moy8),
                    "biais_pct_modele": bias_pct(d.y_true, d[op]),
                    "volume_reel": d.y_true.sum()}))
                .reset_index())

    by_store, by_cat = _seg("store_id"), _seg("product_family")
    by_sku, by_horizon = _seg("sku_id"), _seg("horizon")

    w = summary.set_index("modele")["WAPE"]
    gain = (1 - w["recursive"] / w["naive_saiso"]) * 100
    gain8 = (1 - w["recursive"] / w["moyenne_8_semaines"]) * 100

    suffix = "_meteo_observee" if include_weather and meteo == "observee" else ""
    out = out_dir or (config.RESULTS_DIR / "backtest" / f"scenario{scenario}{suffix}")
    out.mkdir(parents=True, exist_ok=True)
    results.to_parquet(out / "results.parquet", index=False)
    summary.to_csv(out / "summary.csv", index=False)
    pd.concat(fold_metrics, ignore_index=True).to_csv(out / "fold_metrics.csv", index=False)
    by_store.to_csv(out / "by_store.csv", index=False)
    by_cat.to_csv(out / "by_category.csv", index=False)
    by_sku.to_csv(out / "by_sku.csv", index=False)
    by_horizon.to_csv(out / "by_horizon.csv", index=False)
    (out / "alpha.txt").write_text(str(best_alpha))

    print("\n--- SYNTHÈSE (tous plis) ---")
    print(summary.to_string(index=False))
    print(f"\nPrévision livrée (récursive) : WAPE {w['recursive']:.4f}, gain {gain:.1f}% vs semaine "
          f"précédente, {gain8:.1f}% vs moyenne 8 semaines | alpha médian : {best_alpha}")
    print(f"Résultats -> {out} | durée {time.time() - t0:.0f}s")
    return dict(summary=summary, results=results, best_alpha=best_alpha, gain_vs_naive=gain)


def add_dynamic_cols():
    from src.features_dynamic import DYNAMIC_FEATURES
    return DYNAMIC_FEATURES


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenario", type=int, default=1, choices=[1, 2])
    ap.add_argument("--mode", default=None, choices=[None, "fast", "ensemble"])
    ap.add_argument("--folds", type=int, default=config.BACKTEST_N_FOLDS)
    ap.add_argument("--horizon", type=int, default=config.BACKTEST_HORIZON_DAYS)
    ap.add_argument("--meteo", default="connue", choices=["connue", "observee"],
                    help="scénario 2 : météo connue au moment de prévoir, ou observée après coup")
    a = ap.parse_args()
    run_backtest(scenario=a.scenario, mode=a.mode, n_folds=a.folds, horizon=a.horizon,
                 meteo=a.meteo)
    sys.exit(0)
