"""
Règles simples à battre : semaine précédente (lag-7), moyenne de 8 semaines,
même jour l'an dernier.

Semaine précédente : pour un horizon h > 7 jours, la référence est la valeur du même jour de
semaine de la DERNIÈRE semaine connue avant le cutoff (soit d - 7·⌈h/7⌉),
avec repli sur la moyenne des 7 derniers jours connus de la série.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.dataset import KEYS


def seasonal_naive(df_hist: pd.DataFrame, df_eval: pd.DataFrame,
                   cutoff: pd.Timestamp, m: int = 7,
                   target: str = "quantity") -> np.ndarray:
    """
    Args:
        df_hist : historique réel (KEYS + date + target), dates <= cutoff.
        df_eval : lignes à prédire (KEYS + date), dates > cutoff.
    Returns:
        prédictions alignées sur df_eval (échelle réelle).
    """
    ev = df_eval[KEYS + ["date"]].copy()
    h = (ev["date"] - cutoff).dt.days
    ev["ref_date"] = ev["date"] - pd.to_timedelta(m * np.ceil(h / m).astype(int), unit="D")

    lookup = df_hist.set_index(KEYS + ["date"])[target]
    pred = lookup.reindex(pd.MultiIndex.from_frame(ev[KEYS + ["ref_date"]])).values.astype(float)

    # repli : moyenne des m derniers jours connus de la série
    fallback = (df_hist.sort_values("date").groupby(KEYS, observed=True)[target]
                .apply(lambda s: s.tail(m).mean()))
    fb = fallback.reindex(pd.MultiIndex.from_frame(ev[KEYS])).values
    return np.where(np.isfinite(pred), pred, fb)


def same_weekday_mean(df_hist: pd.DataFrame, df_eval: pd.DataFrame, cutoff: pd.Timestamp,
                      n_weeks: int = 8, target: str = "quantity") -> np.ndarray:
    """Règle simple : moyenne des `n_weeks` derniers mêmes jours de semaine connus."""
    recent = df_hist[df_hist["date"] > cutoff - pd.Timedelta(weeks=n_weeks)]
    prof = recent.groupby(KEYS + [recent["date"].dt.day_of_week.rename("dow")],
                          observed=True)[target].mean()
    key = pd.MultiIndex.from_arrays([df_eval[k] for k in KEYS] + [df_eval["date"].dt.day_of_week])
    return prof.reindex(key).fillna(0.0).to_numpy(dtype=float)


def same_day_last_year(df_hist: pd.DataFrame, df_eval: pd.DataFrame, cutoff: pd.Timestamp,
                       target: str = "quantity") -> np.ndarray:
    """Règle simple : même jour de semaine l'an dernier (J-364) ; repli sur la moyenne
    des dernières semaines pour les produits lancés depuis moins d'un an."""
    lookup = df_hist.set_index(KEYS + ["date"])[target]
    key = pd.MultiIndex.from_arrays([df_eval[k] for k in KEYS]
                                    + [df_eval["date"] - pd.Timedelta(days=364)])
    pred = lookup.reindex(key).to_numpy(dtype=float)
    return np.where(np.isfinite(pred), pred, same_weekday_mean(df_hist, df_eval, cutoff, target=target))
