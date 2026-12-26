"""
Tests des calculs métier et des garde-fous de mesure.

Rapides (pas d'entraînement de modèle) : ils vérifient les propriétés
mathématiques garanties par construction. Lancer :

    uv run --group dev python -m tests.test_core      (ou : uv run --group dev pytest)

Prérequis : le jeu de données doit avoir été généré (python -m src.generate_data).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config
from src import prediction_intervals as pi
from src.baselines import seasonal_naive
from src.cascade_ca import cascade, cascade_monthly, default_hypotheses
from src.ecarts import decompose


# --------------------------------------------------------------------------- #
# Fixtures légères (données versionnées si présentes, sinon jouet)
# --------------------------------------------------------------------------- #
def _load_forecast_and_tables():
    from src.dataset import load_tables
    fc_path = config.RESULTS_DIR / "forecast" / "forecast_daily_scenario1.parquet"
    if not fc_path.exists():
        return None, None
    fc = pd.read_parquet(fc_path)
    fc["date"] = pd.to_datetime(fc["date"])
    return fc, load_tables()


# --------------------------------------------------------------------------- #
# 1. Cascade : hypothèses neutres => CA net == CA modèle (au centime)
# --------------------------------------------------------------------------- #
def test_cascade_neutre_egale_modele():
    fc, t = _load_forecast_and_tables()
    if fc is None:
        print("  [skip] prévision absente")
        return
    c = cascade(fc, t["sales"], t["traffic"])  # hypothèses neutres par défaut
    ecart_rel = abs(c.ca_net.sum() / c.ca_modele.sum() - 1)
    assert ecart_rel < 1e-6, f"cascade neutre != modèle : écart {ecart_rel:.2%}"
    print(f"  [ok] cascade neutre == modèle (écart {ecart_rel:.1e})")


def test_cascade_coef_pv_proportionnel():
    """PV × k sur un mois => CA net de ce mois × k (les autres leviers neutres)."""
    fc, t = _load_forecast_and_tables()
    if fc is None:
        print("  [skip] prévision absente")
        return
    c0 = cascade(fc, t["sales"], t["traffic"])
    mois = sorted(c0.month.unique())[1]
    hyp = default_hypotheses(sorted(c0.month.unique()))
    hyp.loc[hyp.month == mois, "coef_pv"] = 1.03
    c1 = cascade(fc, t["sales"], t["traffic"], hypotheses=hyp)
    ratio = c1[c1.month == mois].ca_net.sum() / c0[c0.month == mois].ca_net.sum()
    assert abs(ratio - 1.03) < 1e-6, f"PV×1.03 => ratio {ratio:.4f}, attendu 1.03"
    print(f"  [ok] PV × 1,03 => CA net × {ratio:.4f}")


# --------------------------------------------------------------------------- #
# 2. Décomposition d'écarts : identité exacte prix + volume + mix == écart
# --------------------------------------------------------------------------- #
def test_ecarts_identite_comptable():
    rng = np.random.default_rng(0)
    n = 400
    df = pd.DataFrame({
        "store_id": rng.choice(["S01", "S02"], n),
        "sku_id": rng.choice(["SKU001", "SKU002", "SKU003"], n),
        "date": pd.Timestamp("2026-03-01") + pd.to_timedelta(rng.integers(0, 60, n), unit="D"),
        "q_reel": rng.poisson(5, n).astype(float),
        "q_prev": rng.poisson(5, n).astype(float),
        "p_reel": rng.uniform(5, 40, n),
        "is_promo": rng.integers(0, 2, n),
        "is_calendar": rng.integers(0, 2, n),
    })
    df["p_prev"] = df.p_reel * rng.uniform(0.9, 1.1, n)  # prix prévu != réel
    out = decompose(df)
    residu = (out.ecart_total - (out.effet_prix + out.effet_volume + out.effet_mix)).abs()
    assert residu.max() < 1e-6, f"identité prix+volume+mix rompue : {residu.max():.2e}"
    # la reventilation par driver recompose l'effet quantité
    qte = out.effet_volume + out.effet_mix
    driver = out.dont_promo + out.dont_calendaire + out.dont_autre
    assert (qte - driver).abs().max() < 1e-6, "reventilation par driver incohérente"
    print(f"  [ok] écart == prix+volume+mix (résidu {residu.max():.1e}) et drivers cohérents")


# --------------------------------------------------------------------------- #
# 3. Baseline naïve saisonnière : reproduit la valeur d'il y a 7 jours
# --------------------------------------------------------------------------- #
def test_seasonal_naive_lag7():
    dates = pd.date_range("2026-01-01", "2026-03-31", freq="D")
    hist = pd.DataFrame({
        "store_id": "S01", "sku_id": "SKU001", "date": dates,
        "quantity": np.arange(len(dates), dtype=float),
    })
    cutoff = pd.Timestamp("2026-03-15")
    ev = hist[hist.date > cutoff][["store_id", "sku_id", "date"]].copy()
    pred = seasonal_naive(hist[hist.date <= cutoff], ev, cutoff=cutoff, m=7)
    # 1er jour prévu (cutoff+1) : réfère à cutoff+1-7 => valeur connue
    ref = hist.set_index("date").quantity
    attendu = ref[ev.date.iloc[0] - pd.Timedelta(days=7)]
    assert abs(pred[0] - attendu) < 1e-9, f"naïve lag-7 : {pred[0]} != {attendu}"
    assert np.isfinite(pred).all(), "la naïve laisse des NaN"
    print(f"  [ok] naïve lag-7 : 1er point = {pred[0]:.0f} (= J-7 connu)")


# --------------------------------------------------------------------------- #
# 4. Cohérence horaire == journalier (données générées)
# --------------------------------------------------------------------------- #
def test_coherence_horaire_journalier():
    hp = config.DATA_TRX / "sales_hourly.parquet"
    sp = config.DATA_TRX / "sales_daily.parquet"
    if not hp.exists() or not sp.exists():
        print("  [skip] données absentes")
        return
    hourly = pd.read_parquet(hp)
    sales = pd.read_parquet(sp)
    ca_h = hourly.groupby(["store_id", "date"], observed=True)["ca"].sum()
    ca_d = sales.groupby(["store_id", "date"], observed=True)["revenue"].sum()
    diff = (ca_d - ca_h.reindex(ca_d.index).fillna(0)).abs()
    assert diff.max() < 1.0, f"Σ CA horaire != journalier : écart max {diff.max():.2f} €"
    print(f"  [ok] Σ CA horaire == journalier (écart max {diff.max():.3f} €)")


# --------------------------------------------------------------------------- #
# 5. Prévision probabiliste : bornes ordonnées et resserrement à l'agrégation
# --------------------------------------------------------------------------- #
def _toy_factors():
    return pd.DataFrame({"wk": [1, 2, 3, 4],
                         "f10": [0.80, 0.78, 0.80, 0.86],
                         "f90": [1.25, 1.25, 1.34, 1.59]})


def test_pi_bornes_ordonnees():
    """store_day_bounds + aggregate_band : lo <= point <= hi, toujours."""
    dates = pd.date_range(pd.Timestamp(config.HIST_END) + pd.Timedelta(days=1), periods=40)
    rng = np.random.default_rng(0)
    lines = pd.DataFrame({
        "store_id": rng.choice(["S01", "S02"], 400),
        "date": rng.choice(dates, 400),
        "ca_net": rng.uniform(50, 500, 400),
    })
    sd = pi.store_day_bounds(lines, _toy_factors(), value="ca_net")
    assert (sd.lo <= sd.val + 1e-9).all() and (sd.val <= sd.hi + 1e-9).all(), \
        "borne magasin×jour non ordonnée"
    point, lo, hi = pi.aggregate_band(sd)
    assert lo <= point <= hi, f"fourchette agrégée non ordonnée : {lo} {point} {hi}"
    print(f"  [ok] fourchette agrégée ordonnée : {lo:.0f} <= {point:.0f} <= {hi:.0f}")


def test_pi_agregation_resserre():
    """La demi-largeur relative agrégée < demi-largeur journalière (compensation
    des aléas indépendants)."""
    dates = pd.date_range(pd.Timestamp(config.HIST_END) + pd.Timedelta(days=1), periods=28)
    lines = pd.DataFrame({"store_id": "S01", "date": list(dates), "ca_net": 100.0})
    sd = pi.store_day_bounds(lines, _toy_factors(), value="ca_net")
    hw_jour = ((sd.hi - sd.lo) / 2 / sd.val).mean()
    point, lo, hi = pi.aggregate_band(sd)
    hw_agg = (hi - lo) / 2 / point
    assert hw_agg < hw_jour, f"agrégation ne resserre pas : {hw_agg:.3f} >= {hw_jour:.3f}"
    print(f"  [ok] resserrement au cumul : ±{hw_jour:.1%} (jour) -> ±{hw_agg:.1%} (28 j)")


def test_pi_calibration_couverture():
    """Si le backtest est là : la couverture calibrée est proche de 80 %."""
    bt = config.RESULTS_DIR / "backtest" / "scenario1" / "results.parquet"
    if not bt.exists():
        print("  [skip] backtest absent")
        return
    fac = pi.calibrate(1)
    assert (fac.f10 < 1).all() and (fac.f90 > 1).all(), "facteurs n'encadrent pas la prévision"
    assert 0.72 < fac.couverture.mean() < 0.88, \
        f"couverture hors cible : {fac.couverture.mean():.1%}"
    print(f"  [ok] couverture calibrée {fac.couverture.mean():.1%} (cible 80 %)")


# --------------------------------------------------------------------------- #
# 6. Rien de ce qui n'est pas connu au moment de prévoir
# --------------------------------------------------------------------------- #
def test_feries_connus_au_dela_du_panel():
    """Le compte à rebours ne dépend pas de la date de fin du panel."""
    from src.dataset import build_calendar
    court = build_calendar(pd.date_range("2026-05-01", "2026-06-30")).set_index("date")
    d = pd.Timestamp("2026-06-30")
    assert court.days_until_holiday[d] == 14, court.days_until_holiday[d]   # 14 juillet
    debut = build_calendar(pd.date_range("2021-07-01", "2021-07-31")).set_index("date")
    assert debut.days_since_holiday[pd.Timestamp("2021-07-01")] == 38       # Pentecôte
    seul = build_calendar(pd.DatetimeIndex([pd.Timestamp("2026-07-13")]))   # lundi de pont
    assert seul.is_day_before_holiday[0] == 1 and seul.is_pont[0] == 1
    print("  [ok] fériés connus au-delà des bornes du panel")


def test_meteo_future_masquee():
    from src.weather import mask_future_weather
    dates = pd.date_range("2024-01-01", "2026-06-30")
    p = pd.DataFrame({"store_id": "S01", "date": dates, "rain_mm": 2.0, "temp_anomaly": 1.0})
    cut = pd.Timestamp("2026-06-02")
    p.loc[p.date > cut, ["rain_mm", "temp_anomaly"]] = [50.0, 9.0]   # connu seulement après
    m = mask_future_weather(p, cut)
    fut = m[m.date > cut]
    assert (fut.temp_anomaly == 0).all() and (fut.rain_mm == 2.0).all(), fut.head()
    pd.testing.assert_frame_equal(m[m.date <= cut], p[p.date <= cut])
    print("  [ok] météo postérieure au cutoff remplacée par la normale")


def test_climatologie_sans_anomalie():
    wx = pd.read_csv(config.DATA_REF / "weather.csv", parse_dates=["date"])
    from src.weather import add_climatology_anomaly
    calc = add_climatology_anomaly(wx.drop(columns="temp_anomaly"))
    for t in (wx, calc):
        a = t.loc[t.source == "climatologie", "temp_anomaly"]
        assert len(a) and (a == 0).all(), f"anomalie future jusqu'à {a.abs().max()} °C"
    print("  [ok] météo future = normale, anomalie nulle")


def test_alpha_ne_regarde_pas_le_pli_evalue():
    from src.backtest import ALPHA_DEFAUT, alpha_from_past
    assert alpha_from_past([]) == ALPHA_DEFAUT
    assert abs(alpha_from_past([0.2, 0.4]) - 0.3) < 1e-12
    print("  [ok] α issu des seuls plis précédents")


def test_regles_simples():
    from src.baselines import same_day_last_year, same_weekday_mean
    dates = pd.date_range("2025-01-01", "2026-03-31")
    h = pd.DataFrame({"store_id": "S01", "sku_id": "K", "date": dates,
                      "quantity": dates.day_of_week.astype(float)})
    cut = pd.Timestamp("2026-03-03")
    ev = h[h.date > cut]
    for f in (same_weekday_mean, same_day_last_year):
        assert np.allclose(f(h[h.date <= cut], ev, cut), ev.quantity), f.__name__
    print("  [ok] moyenne 8 semaines et même jour l'an dernier")


# --------------------------------------------------------------------------- #
# 7. Cascade, effectif, écarts : hypothèses et cas limites
# --------------------------------------------------------------------------- #
def _toy_cascade(coefs=None, qty=10.0, start="2026-07-06", n=7):
    dates = pd.date_range(start, periods=n)
    fc = pd.DataFrame({"store_id": "S01", "sku_id": "K", "date": dates,
                       "quantity_pred": qty, "ca_pred": qty * 5.0})
    past = pd.date_range("2026-04-01", "2026-06-30")
    sales = pd.DataFrame({"store_id": "S01", "date": past, "quantity": 20.0})
    traffic = pd.DataFrame({"store_id": "S01", "date": past, "nb_tickets": 10})
    hyp = default_hypotheses(sorted(dates.to_period("M").astype(str).unique()))
    for k, v in (coefs or {}).items():
        hyp[k] = v
    return cascade(fc, sales, traffic, hypotheses=hyp)


def test_cascade_chaque_levier_agit():
    """+10 % sur PV, PA ou transactions => +10 % de CA et sur ce seul levier."""
    ref = cascade_monthly(_toy_cascade())
    for coef, levier in [("coef_pv", "pv"), ("coef_pa", "pa"), ("coef_transactions", "transactions")]:
        m = cascade_monthly(_toy_cascade({coef: 1.10}))
        assert abs(m.ca_net[0] / ref.ca_net[0] - 1.10) < 1e-9, f"{coef} : CA inchangé"
        for col in ("pv", "pa", "transactions"):
            attendu = 1.10 if col == levier else 1.0
            assert abs(m[col][0] / ref[col][0] - attendu) < 1e-9, f"{coef} déforme {col}"
    print("  [ok] chaque hypothèse agit sur le CA et sur son seul levier")


def test_cascade_zero_vente():
    m = cascade_monthly(_toy_cascade(qty=0.0))
    assert np.isfinite(m.select_dtypes("number").to_numpy()).all() and m.ca_net[0] == 0
    print("  [ok] zéro vente : CA nul, aucune division par zéro")


def test_ecarts_mois_vide_et_zero_prevu():
    cols = ["store_id", "sku_id", "date", "q_reel", "q_prev", "p_reel", "p_prev", "is_promo", "is_calendar"]
    ligne = pd.DataFrame([["S01", "K", pd.Timestamp("2026-03-01"), 3.0, 0.0, 5.0, 4.0, 0, 0]], columns=cols)
    out = decompose(ligne)
    assert out.ecart_total[0] == 15 and \
        abs(out.effet_prix[0] + out.effet_volume[0] + out.effet_mix[0] - 15) < 1e-9
    assert decompose(ligne.iloc[:0]).empty
    print("  [ok] écarts : prévu nul et période vide")


def test_etp_jours_feries():
    """Personne un jour de fermeture totale ; heures du dimanche les autres fériés."""
    from src.etp import compute_etp
    days = pd.date_range("2026-04-06", "2026-06-28")
    rows = [("S01", d, h, 100.0, 5) for d in days
            for h in (range(9, 13) if d.day_of_week == 6 else range(9, 20))]
    hourly = pd.DataFrame(rows, columns=["store_id", "date", "hour", "ca", "nb_tickets"])
    stores = pd.DataFrame({"store_id": ["S01"], "is_online": [0]})
    casc = pd.DataFrame({"store_id": "S01", "ca_net": 1.0, "transactions": 1.0,
                         "date": pd.to_datetime(["2026-07-14", "2026-07-15", "2026-12-25"])})
    _, daily, _ = compute_etp(casc, hourly, stores)
    h = daily.set_index("date").heures_personnes
    assert h[pd.Timestamp("2026-07-15")] == 2.0 * 11
    assert h[pd.Timestamp("2026-07-14")] == 2.0 * 4, "férié compté aux heures pleines"
    assert pd.Timestamp("2026-12-25") not in h.index, "effectif prévu magasin fermé"
    print("  [ok] effectif : fermetures et fériés respectés")


def test_uplift_compare_les_memes_magasins():
    """Une promo locale à +50 % est mesurée à +50 %, quelle que soit la taille du magasin."""
    from src.simulation import typology_uplift_reference
    d = pd.date_range("2026-01-01", periods=60)
    petit = pd.DataFrame({"store_id": "S12", "sku_id": "K", "date": d, "quantity": 2.0, "promo_id": None})
    grand = petit.assign(store_id="S01", quantity=20.0)
    petit.loc[petit.date >= d[50], ["quantity", "promo_id"]] = [3.0, "P1"]
    promos = pd.DataFrame({"promo_id": ["P1"], "promo_type": ["ouverture_magasin"], "discount_rate": [0.0]})
    ref = typology_uplift_reference(pd.concat([petit, grand]), promos, None)
    assert abs(ref.uplift_median[0] - 1.5) < 1e-9, ref.uplift_median[0]
    print("  [ok] hausse promo mesurée à magasin égal")


def test_fourchettes_calibrees_sur_la_prevision_livree():
    """Le biais de l'hybride ne doit pas décaler la fourchette de la récursive."""
    import tempfile
    from pathlib import Path
    ancien = config.RESULTS_DIR
    with tempfile.TemporaryDirectory() as tmp:
        config.RESULTS_DIR = Path(tmp)
        try:
            bt = Path(tmp) / "backtest" / "scenario1"
            bt.mkdir(parents=True)
            d = pd.date_range("2026-06-01", periods=28)
            pd.DataFrame({"fold": 1, "store_id": "S01", "sku_id": "K", "date": d,
                          "horizon": range(1, 29), "y_true": 100.0,
                          "pred_rec": 100.0, "pred_hyb": 50.0}).to_parquet(bt / "results.parquet")
            fac = pi.calibrate(1)
        finally:
            config.RESULTS_DIR = ancien
    assert np.allclose(fac[["f10", "f90"]], 1.0), fac
    print("  [ok] fourchettes calibrées sur la branche livrée")


def test_cache_dashboard_ne_melange_pas_les_magasins():
    """id() réattribué par Python : le cache rendait les chiffres d'un autre magasin."""
    import ast
    import types
    src = (config.BASE_DIR / "dashboard_simulation.py").read_text(encoding="utf-8")
    fns = [n for n in ast.parse(src).body
           if isinstance(n, ast.FunctionDef) and n.name in ("_cached", "cascade_monthly_cached")]
    ns = {"st": types.SimpleNamespace(session_state={}), "_cascade_monthly": lambda d: d.store_id.iloc[0]}
    exec(compile(ast.Module(fns, []), "dashboard", "exec"), ns)
    base = pd.DataFrame({"store_id": np.repeat([f"S{i:02d}" for i in range(13)], 5)})
    for i in range(500):
        s = f"S{i % 13:02d}"
        vue = base[base.store_id == s]
        assert ns["cascade_monthly_cached"](vue) == s, "chiffres d'un autre magasin"
        del vue
    print("  [ok] cache du dashboard : jamais les chiffres d'un autre magasin")


def test_campagne_garde_la_hausse_saisie():
    """Changer le type puis saisir +60 % applique +60 %, pas la proposition de l'outil."""
    from streamlit.testing.v1 import AppTest
    from streamlit.util import calc_hash
    fc, _ = _load_forecast_and_tables()
    if fc is None:
        print("  [skip] prévision absente")
        return
    at = AppTest.from_file(str(config.BASE_DIR / "dashboard_simulation.py"), default_timeout=300).run()
    at._page_hash = calc_hash("page_ca")
    at.run()
    next(w for w in at.selectbox if w.label == "Type de promotion").set_value("mise_en_avant").run()
    next(w for w in at.slider if w.label.startswith("Hausse")).set_value(60)
    next(b for b in at.button if b.label.startswith("Appliquer")).click().run()
    assert not at.exception
    ratio = (at.session_state["fc_sim"].quantity_pred.to_numpy() / fc.quantity_pred.to_numpy())
    assert abs(np.nanmax(ratio) - 1.6) < 1e-6, f"hausse appliquée : x{np.nanmax(ratio):.2f}"
    print("  [ok] campagne : la hausse saisie est celle appliquée")


# --------------------------------------------------------------------------- #
# 8. Horizon de 6 mois : recalage, choix de la méthode, chiffres publiés
# --------------------------------------------------------------------------- #
def _toy_semestre():
    jours = pd.date_range("2026-07-01", "2026-09-30")
    f = pd.DataFrame([(s, k, d, prix) for s in ("S01", "S02") for k, prix in (("A", 10.0), ("B", 2.0))
                      for d in jours], columns=["store_id", "sku_id", "date", "unit_price"])
    rng = np.random.default_rng(1)
    return f, rng.uniform(1, 5, len(f)), rng.uniform(1, 5, len(f))


def test_recalage_niveau_et_forme():
    """28 premiers jours intacts ; ensuite, CA du niveau visé par magasin et par mois, avec
    les proportions du modèle."""
    from src.horizon_long import recaler
    f, modele, niveau = _toy_semestre()
    out = recaler(f, modele, niveau, "2026-06-30", 28)
    loin = (f.date > "2026-07-28").to_numpy()
    assert np.allclose(out[~loin], modele[~loin]) and (out[loin] > 0).all()
    d = f.assign(ca=out * f.unit_price, vise=niveau * f.unit_price, r=out / modele,
                 mois=f.date.dt.month)[loin]
    g = d.groupby(["store_id", "mois"])
    assert np.allclose(g.ca.sum(), g.vise.sum()), "niveau mensuel non respecté"
    assert np.allclose(g.r.min(), g.r.max()), "répartition du modèle déformée"
    print("  [ok] recalage : niveau imposé, répartition du modèle conservée")


def test_tendance_sans_regarder_le_futur():
    from src.horizon_long import tendance_magasin
    d = pd.date_range("2023-01-01", "2026-06-30")
    h = pd.DataFrame({"store_id": "S01", "sku_id": "A", "date": d, "quantity": 10.0})
    h.loc[h.date > "2024-12-31", "quantity"] = 11.0          # +10 % sur la dernière année
    h.loc[h.date > "2025-12-31", "quantity"] = 99.0          # futur
    nouveau = h[h.date > "2025-06-01"].assign(sku_id="B")    # produit récent : hors comparaison
    t = tendance_magasin(pd.concat([h, nouveau]), "2025-12-31", 364)
    assert abs(t["S01"] - 1.10) < 0.005, t
    print("  [ok] tendance : à produits comparables, sans donnée postérieure")


def test_methode_retenue_est_la_meilleure_sur_les_semestres_de_choix():
    from src.horizon_long import CHOIX, RETENUE, VERIFICATION, dossier
    # les fenêtres décalées de trois jours se touchent (27/06 - 30/06/2025) : pas plus
    assert pd.Timestamp(max(CHOIX.values())) - pd.Timestamp(min(VERIFICATION)) <= pd.Timedelta(days=3)
    for sc in (1, 2):
        s = pd.read_csv(dossier() / f"synthese_scenario{sc}.csv").set_index("methode")
        assert s.erreur_magasin_semestre_choix.idxmin() == RETENUE
        v = s.erreur_magasin_semestre_verification
        assert v[RETENUE] < v["modele_seul"] and v[RETENUE] < v["an_dernier"]
    print("  [ok] méthode à 6 mois : première sur les semestres de choix, confirmée ensuite")


def _chiffres():
    import json
    return json.loads((config.RESULTS_DIR / "chiffres_cles.json").read_text(encoding="utf-8"))


def test_chiffres_cles_a_jour():
    """Le fichier lu par le tableau de bord et la présentation sort bien des résultats."""
    from src.chiffres import calculer

    def compare(a, b, chemin=""):
        if isinstance(a, dict):
            assert a.keys() == b.keys(), chemin
            for k in a:
                compare(a[k], b[k], f"{chemin}/{k}")
        elif isinstance(a, list):
            for i, (x, y) in enumerate(zip(a, b, strict=True)):
                compare(x, y, f"{chemin}/{i}")
        else:
            ok = abs(a - b) <= 1e-6 * max(1, abs(a)) if isinstance(a, float) else a == b
            assert ok, f"{chemin} : fichier {b}, recalculé {a}"
    compare(calculer(), _chiffres())
    print("  [ok] chiffres clés identiques aux fichiers de résultats")


def test_documents_aux_memes_chiffres():
    """README, méthode, scénario de démonstration et présentation citent les chiffres calculés."""
    import re
    from pptx import Presentation

    def fr(x, n=1, signe=False):
        return f"{x:{'+' if signe else ''}.{n}f}".replace(".", ",").replace("-", "\u2212")

    c, base = _chiffres(), config.BASE_DIR
    six, fiab = c["six_mois"], c["fiabilite_28_jours"]
    at = c["atterrissage"]["scenario1"]
    communs = [fr(at[k] / 1e6, 2) for k in ("prevu", "total")]
    communs += [fr((at["realise"] + at[k]) / 1e6, 2) for k in ("prevu_bas", "prevu_haut")]
    communs += [fr(100 * six["ecart_reseau_moyen"][k]) for k in ("avant", "apres", "an_dernier")]
    communs += [fr(100 * six["erreur_magasin_semestre"][k]) for k in ("apres", "an_dernier")]
    communs += [fr(100 * fiab["base"][k]["magasin_jour"]) for k in ("modele", "moyenne_8_semaines")]
    mesures = [fr(100 * v) for b in fiab.values() for v in (b["modele"]["magasin_jour"],)]
    mesures += [fr(100 * m[k]) for m in fiab["base"].values() for k in ("magasin_jour", "produit_jour")]
    mesures += [fr(100 * m["biais"], 1, True) for m in fiab["base"].values()]
    mesures += [fr(100 * f[k], 1, True) for f in six["fenetres"] for k in ("avant", "apres", "an_dernier")]
    mesures += [fr(100 * v) for k in ("ecart_reseau_moyen", "erreur_magasin_semestre", "erreur_magasin_mois")
                for v in six[k].values()]
    pptx = " ".join(f.text_frame.text for d in Presentation(base / "docs" / "presentation.pptx").slides
                    for f in d.shapes if f.has_text_frame)
    pptx += " ".join(x.text for d in Presentation(base / "docs" / "presentation.pptx").slides
                     for f in d.shapes if f.has_table for l in f.table.rows for x in l.cells)
    lire = lambda n: (base / n).read_text(encoding="utf-8")
    for nom, texte, attendus in [("README.md", lire("README.md"), communs),
                                 ("scenario-demo.md", lire("docs/scenario-demo.md"), communs),
                                 ("presentation.pptx", pptx, communs),
                                 ("methode.md", lire("docs/methode.md"), mesures)]:
        absents = [x for x in attendus if x not in texte]
        assert not absents, f"{nom} : chiffres absents {absents}"
    for md in [base / "README.md", base / "data" / "README.md", *(base / "docs").glob("*.md")]:
        for lien in re.findall(r"\]\(([^)#]+)\)", md.read_text(encoding="utf-8")):
            assert lien.startswith("http") or (md.parent / lien).exists(), f"{md.name} : lien mort {lien}"
    print("  [ok] documents : mêmes chiffres que les résultats, liens valides")


def test_toutes_les_pages_s_ouvrent():
    from streamlit.testing.v1 import AppTest
    from streamlit.util import calc_hash
    pages = ["page_ca", "page_produit", "page_atterrissage", "page_etp", "page_ecarts",
             "page_confiance", "page_explain"]
    at = AppTest.from_file(str(config.BASE_DIR / "dashboard_simulation.py"), default_timeout=300).run()
    assert not at.exception
    for scenario, magasin in [(1, "Tous"), (2, "S12"), (1, config.ONLINE_STORE_ID)]:
        at.radio(key="scenario").set_value(scenario)
        at.selectbox(key="sel_store").set_value(magasin)
        for page in pages:
            at._page_hash = calc_hash(page)
            at.run()
            assert not at.exception, f"{page}, scénario {scenario}, {magasin} : {at.exception}"
    print("  [ok] les 8 pages s'ouvrent (réseau, magasin, Online, deux scénarios)")


def test_donnees_refaites_identiques_sans_reseau():
    """Le générateur relit la météo stockée et retrouve les données fournies."""
    import shutil
    import tempfile
    from pathlib import Path

    from src import generate_data as g

    fournis, resultats = config.DATA_REF.parent, config.RESULTS_DIR
    avant = (config.DATA_REF, config.DATA_TRX, config.RESULTS_DIR, g.build_weather)

    def telechargement(rng):
        raise ConnectionError("météo redemandée")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "referentiel").mkdir()
        shutil.copy(config.DATA_REF / "weather.csv", tmp / "referentiel")
        config.DATA_REF, config.DATA_TRX = tmp / "referentiel", tmp / "transactions"
        config.RESULTS_DIR, g.build_weather = tmp / "results", telechargement
        try:
            try:
                g.main(refresh_weather=True)
                raise AssertionError("--refresh-weather n'a pas redemandé la météo")
            except ConnectionError:
                pass
            g.main()
        finally:
            config.DATA_REF, config.DATA_TRX, config.RESULTS_DIR, g.build_weather = avant
        textes = sorted((fournis / "referentiel").glob("*.csv"))
        tables = sorted((fournis / "transactions").glob("*.parquet"))
        assert len(textes) == 7 and len(tables) == 3
        for f in textes:
            assert (tmp / "referentiel" / f.name).read_text("utf-8") == f.read_text("utf-8"), f.name
        for f in tables:
            pd.testing.assert_frame_equal(pd.read_parquet(tmp / "transactions" / f.name),
                                          pd.read_parquet(f), check_exact=True)
        rapport = "data_quality_report.txt"
        assert (tmp / "results" / rapport).read_text("utf-8") == (resultats / rapport).read_text("utf-8")
    print("  [ok] données refaites sans réseau, identiques aux données fournies")


# --------------------------------------------------------------------------- #
def _main():
    tests = [f for n, f in globals().items() if n.startswith("test_")]
    print(f"=== {len(tests)} tests d'invariants ===")
    failed = 0
    for t in tests:
        try:
            t()
        except Exception as e:
            print(f"  [FAIL] {t.__name__} : {e}")
            failed += 1
    print(f"\n{'TOUS VERTS' if not failed else str(failed) + ' EN ÉCHEC'}")
    return failed


if __name__ == "__main__":
    import sys
    sys.exit(_main())
