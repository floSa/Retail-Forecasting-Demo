"""
Prévision opérationnelle : entraînement sur tout l'historique puis
prévision magasin × SKU × jour du 2026-07-01 au 2026-12-31 (atterrissage fin
d'année), par scénario.

Stratégie : prévision récursive du modèle pendant 28 jours, l'horizon où elle a été
mesurée. Au-delà, le modèle réinjecte ses propres prévisions et dérive : on garde sa
répartition par produit et par jour, mais le niveau de chaque magasin et de chaque mois
devient celui de l'an dernier corrigé de la tendance (choix : src/horizon_long.py).

Le CA prévisionnel par ligne = quantité prévue × prix théorique futur
(base_price × CPI projeté × (1 − remise des promos planifiées)) — le
calendrier promo 2026 H2 est déjà dans data/referentiel/promo_calendar.csv.

Usage :
    python -m src.forecast --scenario 1 [--mode fast|ensemble]
"""
from __future__ import annotations

import argparse
import sys
import time

import pandas as pd

from src import config
from src.dataset import KEYS, build_panel
from src.features_dynamic import DYNAMIC_FEATURES, add_dynamic_features
from src.horizon_long import prevision_livree
from src.inferencing import recursive_predict
from src.modeling import train_models


def run_forecast(scenario: int = 1, mode: str | None = None) -> pd.DataFrame:
    t0 = time.time()
    include_weather = scenario == 2
    print(f"=== Prévision scénario {scenario} : {config.HIST_END} -> {config.FORECAST_END} ===")

    panel, features, _ = build_panel(config.HIST_START, config.FORECAST_END,
                                     include_weather=include_weather)
    feats = features + DYNAMIC_FEATURES
    hist_end = pd.Timestamp(config.HIST_END)
    hist = panel[panel["date"] <= hist_end]
    future = panel[panel["date"] > hist_end]
    assert not hist.quantity.isna().any() and future.quantity.isna().all()

    print(f"Entraînement sur {len(hist):,} lignes…")
    hist_dyn = add_dynamic_features(hist)
    models = train_models(hist_dyn[feats], hist_dyn["quantity"],
                          weights=hist_dyn["sample_weight"], mode=mode)

    # Prévision opérationnelle = RÉCURSIVE pure (config.OPERATIONAL_PRED). Au backtest
    # du scénario 1, l'hybride gagne 1,8 % de WAPE au grain produit mais sous-prévoit de
    # 6,6 % ; la récursive sur-prévoit de 3,0 % et fait mieux dès qu'on agrège
    # (0,155 contre 0,167 par magasin et par jour).
    print(f"Prévision récursive ({future['date'].nunique()} jours)…")
    hist_window = hist[hist["date"] > hist_end - pd.Timedelta(days=config.HIST_WINDOW_DAYS)]
    pred = recursive_predict(models, future, hist_window, feats).values

    out = future[KEYS + ["date", "product_family", "unit_price", "is_open"]].copy()
    out["quantity_modele"] = pred          # avant recalage, pour comparaison
    out["quantity_pred"] = prevision_livree(hist, future, pred, hist_end)
    out["ca_pred"] = out["quantity_pred"] * out["unit_price"]
    out["scenario"] = scenario

    # Fourchettes P10/P90 (prévision probabiliste) : calibrées sur le backtest
    # s'il est disponible (sinon on livre la prévision ponctuelle seule).
    try:
        from src import prediction_intervals as pi
        factors = pi.calibrate(scenario)
        out = pi.add_line_intervals(out, factors)
        print(f"Fourchettes P10/P90 calibrées (couverture ~{factors.couverture.mean():.0%} "
              f"au grain magasin×jour).")
    except FileNotFoundError:
        print("Backtest absent : prévision ponctuelle seule (fourchettes P10/P90 non calibrées). "
              "Lancer le backtest puis relancer pour les obtenir.")

    out_dir = config.RESULTS_DIR / "forecast"
    out_dir.mkdir(parents=True, exist_ok=True)
    out.to_parquet(out_dir / f"forecast_daily_scenario{scenario}.parquet", index=False)
    print(f"-> {out_dir / f'forecast_daily_scenario{scenario}.parquet'} "
          f"({len(out):,} lignes, {time.time() - t0:.0f}s)")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenario", type=int, default=1, choices=[1, 2])
    ap.add_argument("--mode", default=None, choices=[None, "fast", "ensemble"])
    a = ap.parse_args()
    run_forecast(scenario=a.scenario, mode=a.mode)
    sys.exit(0)
