"""
Comparaison scénario 1 (base) contre scénario 2 (base + météo) sur les
backtests : la météo améliore-t-elle la prévision ?

Deux lentilles :
  - grain natif SKU × magasin × jour, dominé par le bruit des séries fines ;
  - grain de PILOTAGE magasin × jour (celui de la décision), où ce bruit se compense.

Avec la météo connue au moment de prévoir (normale saisonnière), le scénario 2 est
MOINS bon que le scénario 1 ; il ne le dépasse qu'avec la météo observée après coup.

Sortie : results/backtest/comparaison_scenarios.csv + affichage console, et
comparaison_scenarios_meteo_observee.csv si le backtest `--meteo observee` existe
(météo réelle des 28 jours donnée au modèle : une borne haute, pas un résultat).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config
from src.modeling import wape

OP = config.OPERATIONAL_PRED   # la branche réellement livrée


def compare(dossier_s2: str = "scenario2", sortie: str = "comparaison_scenarios.csv") -> pd.DataFrame:
    b1 = pd.read_parquet(config.RESULTS_DIR / "backtest" / "scenario1" / "results.parquet")
    b2 = pd.read_parquet(config.RESULTS_DIR / "backtest" / dossier_s2 / "results.parquet")
    wx = pd.read_csv(config.DATA_REF / "weather.csv", parse_dates=["date"])
    for b in (b1, b2):
        b["date"] = pd.to_datetime(b["date"])

    key = ["store_id", "sku_id", "date"]
    sku = b1[key + ["y_true", OP]].merge(
        b2[key + ["y_true", OP]], on=key, suffixes=("_s1", "_s2"))
    sku = sku.merge(wx[["store_id", "date", "temp_anomaly", "rain_mm"]],
                    on=["store_id", "date"])

    def agg_store(b):
        return (b.groupby(["store_id", "date"], observed=True)[["y_true", OP]]
                .sum().reset_index())
    st = agg_store(b1).merge(agg_store(b2), on=["store_id", "date"],
                             suffixes=("_s1", "_s2"))
    st = st.merge(wx[["store_id", "date", "temp_anomaly", "rain_mm"]],
                  on=["store_id", "date"])

    segments = [("tous jours", lambda d: np.ones(len(d), bool)),
                ("anomalie température > 3°C", lambda d: d.temp_anomaly.abs() > 3),
                ("anomalie température > 5°C", lambda d: d.temp_anomaly.abs() > 5),
                ("pluie > 6 mm", lambda d: d.rain_mm > 6)]
    rows = []
    for grain, df in [("SKU × magasin × jour", sku), ("magasin × jour (pilotage)", st)]:
        for seg, fn in segments:
            d = df[fn(df)]
            w1 = wape(d.y_true_s1, d[OP + "_s1"])
            w2 = wape(d.y_true_s2, d[OP + "_s2"])
            rows.append(dict(grain=grain, segment=seg, n=len(d),
                             WAPE_scenario1=round(w1, 4), WAPE_scenario2=round(w2, 4),
                             gain_scenario2_pct=round((w1 - w2) / w1 * 100, 1)))
    out = pd.DataFrame(rows)
    out.to_csv(config.RESULTS_DIR / "backtest" / sortie, index=False)
    return out


if __name__ == "__main__":
    print("Météo connue au moment de prévoir (normale saisonnière) :")
    print(compare().to_string(index=False))
    obs = "scenario2_meteo_observee"
    if (config.RESULTS_DIR / "backtest" / obs / "results.parquet").exists():
        print("\nBorne haute, météo parfaitement prévue :")
        print(compare(obs, "comparaison_scenarios_meteo_observee.csv").to_string(index=False))
