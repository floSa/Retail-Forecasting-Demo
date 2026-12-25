"""
Tableau de bord du démonstrateur retail (Streamlit, plusieurs pages).

Enseigne fictive, données synthétiques. La barre latérale (scénario, magasin) s'applique
à toutes les pages. Les chiffres cités dans les textes viennent de
results/chiffres_cles.json (src/chiffres.py), jamais de la main.

Lancement :  uv run streamlit run dashboard_simulation.py
"""
# --------------------------------------------------------------------------- #
# STABILITÉ — NE PAS RETIRER, et garder AVANT l'import de pandas/pyarrow.
#
# Symptôme : le serveur Streamlit mourait sans aucune trace dès qu'on changeait
# de page ; seule la 1ʳᵉ page (Accueil) restait affichable. Ce n'était pas un
# plantage applicatif mais un SEGFAULT du processus.
#
# Diagnostic (`python -X faulthandler`) : toutes les piles pointaient pyarrow
# (lecture parquet, tableaux de chaînes). Cause : l'allocateur mémoire par
# défaut de pyarrow (jemalloc) est instable dans cet environnement (WSL + venv
# avec libgomp préchargé en RTLD_GLOBAL). Bascule sur l'allocateur système :
# 0 segfault sur toutes les pages, testé en boucle.
#
# La variable est lue par pyarrow À SON IMPORT : elle doit donc être posée
# avant. setdefault() laisse la main à un réglage externe éventuel.
import json
import os

os.environ.setdefault("ARROW_DEFAULT_MEMORY_POOL", "system")

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import config
from src.cascade_ca import cascade as _cascade
from src.cascade_ca import cascade_monthly as _cascade_monthly
from src.cascade_ca import default_hypotheses
from src.etp import DEFAULT_PARAMS as ETP_DEFAULTS
from src.etp import compute_etp as _compute_etp
from src import prediction_intervals as pi
from src.simulation import apply_promo_to_forecast, propose_uplift, typology_uplift_reference

# --------------------------------------------------------------------------- #
# Charte graphique
# --------------------------------------------------------------------------- #
PREVU = "#7F79B0"            # barres de prévision : assez claires pour voir la fourchette dessus
NAVY, ORANGE, OK, WARN = "#211948", "#E84E24", "#809C30", "#F99500"
INK, INK_SOFT, MUTED, LINE, BG = "#1A1A1A", "#33404F", "#4B5563", "#E5E5E5", "#F2F2F7"
SHADOW = "0 2px 8px rgba(0,0,0,0.30)"
SB_TEXT = "#FFFFFF"          # texte sur fond navy (sidebar)
SB_SOFT = "#C7C9DB"          # texte secondaire sidebar — lisible sur navy (contraste > 7)
# Variantes assombries POUR LE TEXTE : les couleurs de marque sont trop claires
# pour du petit texte sur fond clair (vert 3,1 et orange 3,4 -> sous le seuil
# WCAG AA de 4,5, mesuré au navigateur). Les teintes vives restent utilisées
# pour les aplats de graphiques, où le contraste ne se juge pas de la même façon.
OK_TEXT = "#5F7524"          # vert lisible : 5,2 sur blanc
ORANGE_TEXT = "#C0391A"      # orange lisible : 4,9 sur gris clair · 5,5 sur blanc


# --------------------------------------------------------------------------- #
# Formatage FRANÇAIS des nombres
# --------------------------------------------------------------------------- #
# Python formate en anglais ("193,934.5") : dans une app française, "193,934 €"
# se lit "193 virgule 934" -> contresens complet. On impose donc partout :
# espace fine insécable pour les milliers, virgule pour les décimales, et une
# unité TOUJOURS explicite (€ / k€ / M€).
NBSP = " "   # espace fine insécable (séparateur de milliers)


def fr(x, dec=0) -> str:
    """Nombre au format français : 193 934 · 5,33 · 1 234,5"""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "—"
    s = f"{x:,.{dec}f}"                      # 193,934.50 (anglais)
    s = s.replace(",", "\x00").replace(".", ",").replace("\x00", NBSP)
    return s.replace("-", "−")


def eur(x, dec=0) -> str:
    """Montant en euros, unité explicite : 934 € · 12,3 k€ · 5,33 M€"""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "—"
    a = abs(x)
    if a >= 1e6:
        return f"{fr(x / 1e6, 2)}{NBSP}M€"
    if a >= 1e3:
        return f"{fr(x / 1e3, 1)}{NBSP}k€"
    return f"{fr(x, dec)}{NBSP}€"


def pct(x, dec=1, signe=False) -> str:
    """Pourcentage français : 25,9 % · +2,7 %"""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "—"
    s = f"{fr(x * 100, dec)}{NBSP}%"
    return f"+{s}" if signe and x >= 0 else s


# Axes Plotly : mêmes conventions (séparateur milliers = espace fine, virgule décimale)
PLOTLY_FR = dict(separators=", ")


MOIS_FR = {1: "janv.", 2: "févr.", 3: "mars", 4: "avr.", 5: "mai", 6: "juin",
           7: "juil.", 8: "août", 9: "sept.", 10: "oct.", 11: "nov.", 12: "déc."}


def mois_fr(periode) -> str:
    """'2026-07' -> 'juil. 2026'. Sans ça, Plotly interprète la chaîne comme une
    date et affiche des mois ANGLAIS ('Jul 2026') dans une interface française."""
    p = pd.Period(str(periode), freq="M")
    return f"{MOIS_FR[p.month]} {p.year}"

st.set_page_config(page_title="Prévision des ventes", layout="wide",
                   initial_sidebar_state="expanded")
st.markdown(f"""
<style>
  html, body, [class*="css"] {{ font-family: Arial, sans-serif; }}
  /* Fond posé sur TOUTE la chaîne de conteneurs, pas seulement .stApp : sinon
     le fond BLANC PAR DÉFAUT du navigateur (html/body) peut apparaître pendant
     le scroll — typiquement lors du "rebond élastique" en haut de page (Windows/
     trackpad) ou d'un repaint qui n'a pas encore rattrapé le nouveau scroll —
     et couper le contenu d'une bande blanche. Symptôme rapporté : une bande
     blanche traversant un graphique pendant le scroll, invisible en capture
     statique (elle n'apparaît que pendant le geste de scroll lui-même). */
  html, body {{ background: {BG} !important; }}
  .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"],
  [data-testid="stMainBlockContainer"] {{ background: {BG} !important; }}
  /* Bande blanche fine en haut de CHAQUE page — bug documenté de Streamlit :
     masquer stToolbar (les boutons) ne masque pas le conteneur stHeader
     lui-même, qui reste dans le flux et laisse un liseré blanc résiduel
     (cf. discuss.streamlit.io "Thin white space on top even after hiding
     header"). Chez nous stHeader est TOUJOURS vide (vérifié en inspectant le
     DOM, sidebar ouverte ou repliée) — on peut donc le masquer entièrement
     sans rien perdre. Le bouton de réouverture de la sidebar ne vit pas
     dedans, et de toute façon la sidebar reste forcée visible en permanence
     (règle plus bas) : ce bouton ne s'affiche jamais chez nous. */
  [data-testid="stHeader"] {{ display: none !important; }}
  [data-testid="stToolbar"] {{ display: none; }}
  /* Le contenu principal ET la nav de la sidebar réservaient encore ~96px/60px
     de marge en haut pour laisser la place à l'en-tête qu'on vient de masquer
     -> tout le contenu partait inutilement bas. On ramène à 0,4 cm, un léger
     souffle plutôt qu'un vide. Le bloc stSidebarHeader (bouton de repli +
     emplacement logo) est masqué entièrement : le bouton de repli n'a de toute
     façon plus d'effet, la sidebar étant forcée visible en permanence ci-dessous. */
  [data-testid="stMainBlockContainer"] {{ padding-top: 0.4cm !important; }}
  [data-testid="stSidebarHeader"] {{ display: none !important; }}
  /* "Accueil" (1er lien de nav) démarrait à 2px du haut, quasi collé au bord —
     trop près, on le descend pour aligner avec le titre de la page (15px). */
  [data-testid="stSidebarNav"] {{ padding-top: 13px !important; }}
  [data-testid="stSidebarUserContent"] {{ padding-top: 0.4cm !important; }}
  /* Ce bloc <style> (le nôtre, injecté via st.markdown) est le tout premier
     élément de CHAQUE page — hauteur nulle, mais Streamlit range ses éléments
     en flex column avec un gap de 16px ENTRE CHAQUE ENFANT, y compris après
     un enfant de hauteur nulle. Résultat : 16px de vide en plus avant le titre
     de page, en plus du padding-top ci-dessus (mesuré : 15px + 16px = 31px).
     display:contents essayé d'abord : ÇA NE MARCHE PAS, ça "promeut" l'enfant
     au lieu de l'éliminer -> le gap se reforme un niveau plus bas. display:none
     retire vraiment l'élément du calcul du flex (contribution nulle au gap) ;
     un <style> continue de s'appliquer même avec un parent display:none. */
  [data-testid="stMainBlockContainer"] > div > [data-testid="stElementContainer"]:first-child:has(style) {{
      display: none !important; }}
  /* Bouton pour RÉOUVRIR la sidebar quand elle est repliée (stExpandSidebarButton) :
     son icône est en gris clair (fadedText60) posée sur notre fond clair -> quasi
     invisible, la sidebar semblait impossible à récupérer. On en fait une pastille
     navy bien visible, épinglée en haut à gauche. */
  [data-testid="stExpandSidebarButton"] {{
      display: flex !important; visibility: visible !important; opacity: 1 !important;
      z-index: 1000 !important; background: {NAVY} !important; border-radius: 8px !important;
      box-shadow: {SHADOW} !important; }}
  [data-testid="stExpandSidebarButton"]:hover {{ background: {INK_SOFT} !important; }}
  [data-testid="stExpandSidebarButton"] *,
  [data-testid="stExpandSidebarButton"] svg {{ color: #fff !important; fill: #fff !important; }}
  /* Filet de sécurité : Streamlit mémorise l'état "replié" dans le localStorage du
     navigateur -> la sidebar (qui porte TOUTE la navigation) pouvait rester
     introuvable au rechargement, bloquant l'utilisateur sur la 1re page. On la
     force visible : la navigation ne peut plus être perdue. */
  [data-testid="stSidebar"] {{
      display: block !important; visibility: visible !important;
      transform: none !important; margin-left: 0 !important;
      min-width: 244px !important; width: 244px !important; }}
  [data-testid="stSidebar"][aria-expanded="false"] {{
      display: block !important; transform: none !important; }}
  [data-testid="stSidebarContent"] {{ visibility: visible !important; opacity: 1 !important; }}
  [data-testid="stWidgetLabel"] p {{ color: {INK} !important; font-weight: 700 !important; font-size: 13px !important; }}
  h1,h2,h3 {{ color: {INK}; font-weight: 700; }}
  [data-testid="stSidebar"] {{ background: {NAVY}; }}
  /* --- Texte de la sidebar ---------------------------------------------------
     ATTENTION : ne JAMAIS remettre une règle « [data-testid="stSidebar"] * ».
     C'était la cause racine du bug « blanc sur blanc » : le sélecteur * gagne
     sur l'héritage et repeignait en blanc le texte des champs (dont le fond est
     blanc), rendant la valeur choisie invisible. On passe par l'HÉRITAGE (le
     conteneur donne la couleur, les enfants peuvent la redéfinir librement). */
  [data-testid="stSidebar"] {{ color: {SB_TEXT}; }}
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
  [data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2,
  [data-testid="stSidebar"] h3, [data-testid="stSidebar"] label,
  [data-testid="stSidebar"] [data-testid="stRadioOption"] p {{ color: {SB_TEXT}; }}
  [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {{ color: {SB_TEXT} !important; }}
  /* Captions de la sidebar : la règle globale les mettait en INK_SOFT (#33404F)
     sur navy -> contraste 1,53, illisible. Ici : gris clair lisible (> 7). */
  [data-testid="stSidebar"] [data-testid="stCaptionContainer"],
  [data-testid="stSidebar"] [data-testid="stCaptionContainer"] p,
  [data-testid="stSidebar"] [data-testid="stCaptionContainer"] em,
  [data-testid="stSidebar"] [data-testid="stCaptionContainer"] strong {{
      color: {SB_SOFT} !important; }}
  /* Item de navigation actif : fond plus contrasté que le rgba(…,.25) par défaut */
  [data-testid="stSidebarNavLink"][aria-current="page"],
  [data-testid="stSidebarNavLink"]:hover {{ background: rgba(255,255,255,.16) !important; }}
  .ptitle {{ font-size:22px; font-weight:700; color:{INK}; margin:2px 0 2px; }}
  .psub {{ font-size:13px; color:{INK_SOFT}; margin-bottom:4px; }}
  .rule {{ height:3px; background:{ORANGE}; border-radius:2px; width:60px; margin:6px 0 16px; }}
  .hero {{ background:{NAVY}; border-radius:14px; padding:20px 26px; box-shadow:{SHADOW};
           margin-bottom:14px; }}
  .hero-t {{ color:#fff; font-size:23px; font-weight:700; }}
  .hero-s {{ color:rgba(255,255,255,.82); font-size:13px; margin-top:4px; }}
  .sec {{ font-size:11px; font-weight:700; color:{MUTED}; letter-spacing:.1em; text-transform:uppercase;
          margin:22px 0 12px; padding-bottom:8px; border-bottom:2px solid {ORANGE}; }}
  .kpi {{ background:#fff; border-radius:12px; padding:14px 18px; box-shadow:{SHADOW}; min-height:112px; }}
  .kpi-l {{ font-size:11.5px; color:{MUTED}; font-weight:700; text-transform:uppercase; }}
  .kpi-v {{ font-size:24px; color:{INK}; font-weight:700; margin-top:2px; }}
  .kpi-d {{ font-size:12px; margin-top:2px; }}
  .expl {{ background:#fff; border-radius:12px; padding:14px 18px; box-shadow:{SHADOW};
           color:{INK_SOFT}; font-size:13px; line-height:1.6; margin:2px 0 16px; }}
  .expl b {{ color:{INK}; }}
  .intro {{ background:#fff; border-radius:12px; padding:16px 20px; box-shadow:{SHADOW};
            color:{INK_SOFT}; font-size:13px; line-height:1.65; margin-bottom:12px; }}
  .intro b {{ color:{INK}; }}
  .intro ol {{ margin:8px 0 10px; padding-left:22px; }}
  .intro li {{ margin-bottom:7px; }}
  .intro .lead {{ font-size:14px; color:{INK}; font-weight:700; margin-bottom:6px; }}
  .intro .fine {{ font-size:12px; color:{MUTED}; margin-top:8px;
                  border-top:1px solid {LINE}; padding-top:8px; }}
  [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{
      color:{INK_SOFT} !important; font-size:12.5px !important; opacity:1 !important; }}
  [data-testid="stSidebar"] [data-testid="stTooltipIcon"] svg,
  [data-testid="stSidebar"] [data-testid="stTooltipHoverTarget"] svg {{ stroke:{SB_SOFT} !important; }}
  /* lien vers une page, dans le contenu : doit ressembler à un bouton */
  [data-testid="stMain"] [data-testid="stPageLink"] a {{ background:#fff; border:1px solid {ORANGE_TEXT};
      border-radius:8px; justify-content:center; }}
  [data-testid="stMain"] [data-testid="stPageLink"] a:hover {{ background:{ORANGE_TEXT}; }}
  [data-testid="stMain"] [data-testid="stPageLink"] a p {{ color:{ORANGE_TEXT}; font-weight:700; }}
  [data-testid="stMain"] [data-testid="stPageLink"] a:hover p {{ color:#fff; }}
  /* --- Champs de saisie -------------------------------------------------------
     Structure réelle (vérifiée en inspectant le DOM ; cette version de Streamlit
     n'expose AUCUN data-baseweb, les anciennes règles ne matchaient rien) :
       [data-testid="stSelectbox"]
         ├── <label data-testid="stWidgetLabel">   <- le LIBELLÉ (fond navy)
         └── .react-aria-ComboBox > [role=group] > input[role=combobox]  <- le CHAMP
     On ne peint QUE le champ en blanc : peindre tout le conteneur mettait aussi
     le libellé sur fond blanc (donc blanc sur blanc). */
  [data-testid="stSelectbox"] [role="group"],
  [data-testid="stSelectbox"] input[role="combobox"],
  [data-testid="stMultiSelect"] [role="group"],
  [data-testid="stNumberInput"] input, [data-testid="stTextInput"] input,
  [data-testid="stDateInput"] input {{ background-color: #fff !important; }}
  [data-testid="stSelectbox"] [role="group"],
  [data-testid="stMultiSelect"] [role="group"],
  [data-testid="stNumberInput"] input, [data-testid="stTextInput"] input,
  [data-testid="stDateInput"] input {{ border: 1px solid {LINE} !important; }}
  /* Texte du champ : TOUJOURS sombre (le fond est blanc), y compris dans la
     sidebar navy -> c'est LE correctif du « magasin invisible ». */
  [data-testid="stSelectbox"] input[role="combobox"],
  [data-testid="stMultiSelect"] input,
  [data-testid="stNumberInput"] input, [data-testid="stTextInput"] input,
  [data-testid="stDateInput"] input {{ color: {INK} !important; }}
  /* Chevron du selectbox (svg fill="currentColor") */
  [data-testid="stSelectbox"] button[aria-haspopup="listbox"],
  [data-testid="stMultiSelect"] button {{ color: {INK} !important; background: transparent !important; }}
  /* Menu déroulant : rendu dans un portail HORS de la sidebar -> règles globales */
  [role="listbox"], [role="listbox"] *, [role="option"], [role="option"] * {{
      color: {INK} !important; }}
  [role="listbox"] {{ background-color: #fff !important; }}
  [role="option"][aria-selected="true"], [role="option"]:hover {{
      background-color: {BG} !important; }}
  /* Icône « replier la sidebar » : sur navy -> blanche (elle héritait du sombre
     depuis la suppression de la règle globale). */
  [data-testid="stSidebarCollapseButton"],
  [data-testid="stSidebarCollapseButton"] * {{ color: {SB_TEXT} !important; }}
  /* Sliders : la valeur courante s'affiche dans la couleur primaire (orange)
     JUSTE AU-DESSUS du curseur, lui aussi orange -> texte invisible (contraste
     mesuré : 1,0). On la passe en sombre, et les bornes min/max en gris lisible. */
  /* La valeur se superpose au curseur (orange) : on lui donne sa propre pastille
     blanche -> texte sombre lisible quel que soit ce qu'il y a dessous. */
  [data-testid="stSliderThumbValue"] {{
      color: {INK} !important; font-weight: 700 !important;
      background: #fff !important; padding: 0 5px !important; border-radius: 4px !important;
      border: 1px solid {LINE} !important; }}
  [data-testid="stSliderTickBar"], [data-testid="stSliderTickBar"] * {{
      color: {MUTED} !important; }}
  [data-testid="stForm"] {{
      background: #fff; border-radius: 12px; padding: 18px 20px 6px; box-shadow: {SHADOW}; }}
  [data-testid="stExpander"] {{
      background: #fff; border-radius: 12px; box-shadow: {SHADOW}; border: none; }}
  [data-testid="stExpander"] summary {{ border-radius: 12px; }}
  [data-testid="stElementContainer"]:has([data-testid="stDataFrame"]) {{
      background: #fff; border-radius: 12px; padding: 4px; box-shadow: {SHADOW}; }}
  [data-testid="stFormSubmitButton"] button {{
      background-color: {MUTED} !important; color: #fff !important; border: none !important; }}
  [data-testid="stFormSubmitButton"] button:hover {{ background-color: {INK_SOFT} !important; }}
  /* --- Narration pédagogique (page Accueil) --- */
  .story {{ background:#fff; border-radius:12px; padding:18px 24px; box-shadow:{SHADOW};
            color:{INK_SOFT}; font-size:13.5px; line-height:1.7; margin-bottom:14px; }}
  .story b {{ color:{INK}; }}
  .story .lead {{ font-size:15px; color:{INK}; font-weight:700; margin:2px 0 8px; }}
  .story p {{ margin:0 0 10px; }}
  .journey {{ display:flex; flex-direction:column; gap:10px; margin:8px 0 4px; }}
  .qstep {{ display:flex; gap:14px; align-items:flex-start; background:#fff; border-radius:10px;
            padding:13px 16px; border-left:4px solid {ORANGE}; }}
  .qstep .num {{ flex:0 0 auto; width:27px; height:27px; border-radius:50%; background:{NAVY};
                 color:#fff; font-weight:700; font-size:13px; display:flex; align-items:center;
                 justify-content:center; margin-top:1px; }}
  .qstep .body {{ font-size:13px; color:{INK_SOFT}; line-height:1.6; }}
  .qstep .q {{ font-weight:700; color:{INK}; font-size:14.5px; }}
  .qstep .to {{ color:{ORANGE_TEXT}; font-weight:700; }}
  .method {{ display:flex; gap:12px; margin:8px 0 2px; flex-wrap:wrap; }}
  .mcard {{ flex:1 1 200px; background:{BG}; border-radius:10px; padding:14px 16px; }}
  .mcard .mn {{ color:{ORANGE_TEXT}; font-weight:700; font-size:11px; letter-spacing:.08em;
                text-transform:uppercase; }}
  .mcard .mt {{ font-weight:700; color:{INK}; font-size:13.5px; margin:3px 0 4px; }}
  .mcard .md {{ font-size:12.5px; color:{INK_SOFT}; line-height:1.6; }}
  /* --- Bandeau narratif compact (pages analytiques) --- */
  .narr {{ background:#fff; border-radius:12px; padding:4px 20px; box-shadow:{SHADOW};
           margin:2px 0 16px; border-left:4px solid {ORANGE}; }}
  .narr-row {{ display:flex; gap:14px; padding:11px 0; border-bottom:1px solid {LINE}; }}
  .narr-row:last-child {{ border-bottom:none; }}
  .narr-k {{ flex:0 0 118px; font-size:10.5px; font-weight:700; color:{MUTED};
             text-transform:uppercase; letter-spacing:.07em; padding-top:2px; }}
  .narr-v {{ flex:1; font-size:13px; color:{INK_SOFT}; line-height:1.6; }}
  .narr-v b {{ color:{INK}; }}
  .tab {{ background:#fff; border-radius:12px; padding:8px 18px; box-shadow:{SHADOW}; margin:2px 0 12px;
          overflow-x:auto; }}
  .tab table {{ width:100%; border-collapse:collapse; font-size:13px; color:{INK}; margin:0; }}
  .tab th {{ text-align:right; color:{MUTED}; font-size:11.5px; padding:8px 10px; border:none;
             border-bottom:1px solid {LINE}; }}
  .tab td {{ text-align:right; padding:8px 10px; border:none; border-bottom:1px solid {LINE}; }}
  .tab tr:last-child td {{ border-bottom:none; }}
  .tab th:first-child, .tab td:first-child {{ text-align:left; }}
  .fictif {{ display:inline-block; background:rgba(255,255,255,.14); color:#fff; font-size:11.5px;
             font-weight:700; border-radius:20px; padding:3px 12px; margin-bottom:10px; }}
  .narr-good {{ flex:0 0 118px; font-size:10.5px; font-weight:700; color:{OK_TEXT};
               text-transform:uppercase; letter-spacing:.07em; padding-top:2px; }}
</style>
""", unsafe_allow_html=True)

TYPES_PROMO = {
    "produits": "Remise sur des produits", "seuils": "Remise dès un montant d'achat",
    "ouverture_magasin": "Ouverture de magasin", "influence": "Opération influenceurs",
    "mise_en_avant": "Mise en avant en rayon", "cadeau_seuil": "Cadeau dès un montant d'achat"}
PERIMETRES = {"omnicanal": "Magasins + Online", "magasin": "Magasins", "online": "Online"}

BASE = Path(__file__).resolve().parent
YEAR = pd.Timestamp(config.HIST_END).year


# --------------------------------------------------------------------------- #
# Chargement (mis en cache)
# --------------------------------------------------------------------------- #
# @st.cache_resource et NON @st.cache_data pour toutes les données lourdes :
# cache_data sérialise/désérialise les DataFrame via Arrow à chaque rerun. Avec
# pandas 3 + pyarrow 25, les objets restitués provoquaient des SEGFAULT (crash
# du serveur, sans trace, dès qu'on changeait de page). cache_resource garde
# l'objet Python tel quel — aucune conversion Arrow. Ces tables sont lues et
# jamais modifiées, ce qui est exactement l'usage prévu de cache_resource.
@st.cache_resource
def load_static():
    from src.dataset import load_tables
    t = load_tables()
    ref = typology_uplift_reference(t["sales"], t["promos"], t["scope"])
    return t, ref


@st.cache_resource
def load_pi_factors(scenario: int):
    """Facteurs de fourchette P10/P90 calibrés sur le backtest (ou None)."""
    return pi.load_factors(scenario)


@st.cache_resource
def load_results(scenario: int):
    r = {}
    bt = config.RESULTS_DIR / "backtest" / f"scenario{scenario}"
    fc = config.RESULTS_DIR / "forecast" / f"forecast_daily_scenario{scenario}.parquet"
    r["summary"] = pd.read_csv(bt / "summary.csv") if (bt / "summary.csv").exists() else None
    r["forecast"] = pd.read_parquet(fc) if fc.exists() else None
    if r["forecast"] is not None:
        r["forecast"]["date"] = pd.to_datetime(r["forecast"]["date"])
    ec = config.RESULTS_DIR / "ecarts" / f"ecarts_scenario{scenario}.csv"
    r["ecarts"] = pd.read_csv(ec) if ec.exists() else None
    return r


@st.cache_resource
def load_wape_grains(scenario: int):
    """WAPE de la prévision livrée à trois grains d'agrégation, calculé sur le
    backtest. Le summary.csv ne donne que le grain le plus fin (produit×jour,
    ~69 %), inadapté comme KPI de fiabilité d'une prévision de CA : à ce grain
    l'erreur est du bruit pur. En remontant au grain de pilotage (magasin×jour)
    puis au réseau, les aléas se compensent et l'erreur chute.
    Renvoie None si le backtest détaillé n'est pas disponible."""
    p = config.RESULTS_DIR / "backtest" / f"scenario{scenario}" / "results.parquet"
    if not p.exists():
        return None
    op = config.OPERATIONAL_PRED
    df = pd.read_parquet(p, columns=["store_id", "date", "y_true", op]).rename(columns={op: "pred"})

    def _wape(g):
        denom = g["y_true"].abs().sum()
        return float(g["pred"].sub(g["y_true"]).abs().sum() / denom) if denom else None

    sd = df.groupby(["store_id", "date"], as_index=False).agg(
        y_true=("y_true", "sum"), pred=("pred", "sum"))
    net = df.groupby("date", as_index=False).agg(
        y_true=("y_true", "sum"), pred=("pred", "sum"))
    # WAPE au grain jour, magasin par magasin : permet d'afficher un KPI qui
    # suit le magasin sélectionné dans la sidebar (au lieu d'une valeur réseau
    # figée, qui donne l'impression que le KPI ne réagit pas).
    par_magasin = {s: _wape(g) for s, g in sd.groupby("store_id")}
    return {"produit_jour": _wape(df), "magasin_jour": _wape(sd),
            "reseau": _wape(net), "par_magasin": par_magasin}


# Cache manuel léger (clé = id() des objets stables + signature bon marché des
# hypothèses) : évite de recalculer la cascade (143 k lignes) et l'ETP (jointure
# sur 130 k lignes) à chaque interaction, sans hacher tout le contenu comme le
# ferait st.cache_data.
def _hyp_signature(hyp_df):
    return None if hyp_df is None else tuple(map(tuple, hyp_df.itertuples(index=False)))


def _cached(name, inputs, extra, compute):
    """Le résultat est rangé AVEC ses tables d'entrée : tant qu'il est en cache,
    Python ne peut pas réattribuer leur id() à une autre table (sinon un magasin
    pouvait recevoir les chiffres d'un autre)."""
    cache = st.session_state.setdefault(name, {})
    key = tuple(id(x) for x in inputs) + (extra,)
    if key not in cache:
        if len(cache) >= 20:
            cache.clear()
        cache[key] = (inputs, compute())
    return cache[key][1]


def cascade_cached(forecast_df, sales_df, traffic_df, hyp_df):
    return _cached("_casc_cache", (forecast_df, sales_df, traffic_df), _hyp_signature(hyp_df),
                   lambda: _cascade(forecast_df, sales_df, traffic_df, hypotheses=hyp_df))


def cascade_monthly_cached(casc_df):
    return _cached("_cascm_cache", (casc_df,), None, lambda: _cascade_monthly(casc_df))


def compute_etp_cached(casc_df, hourly_df, stores_df, params_tuple):
    return _cached("_etp_cache", (casc_df, hourly_df, stores_df), params_tuple,
                   lambda: _compute_etp(casc_df, hourly_df, stores_df, params=dict(params_tuple)))


@st.cache_resource
def load_chiffres() -> dict:
    return json.loads((config.RESULTS_DIR / "chiffres_cles.json").read_text(encoding="utf-8"))


TABLES, UPLIFT_REF = load_static()
CHIFFRES = load_chiffres()
STORES = TABLES["stores"]
# Simple dict (et non STORES.set_index(...).store_name) : avec pandas 3 les
# colonnes texte sont adossées à Arrow, et un set_index sur un objet restitué
# par le cache Streamlit provoquait un SEGFAULT de pyarrow — le serveur mourait
# à chaque changement de page (seul l'Accueil, qui n'y touche pas, s'affichait).
# .tolist() ramène des objets Python natifs : plus aucune opération Arrow ici.
STORE_NAME = dict(zip(STORES["store_id"].tolist(), STORES["store_name"].tolist()))


# --------------------------------------------------------------------------- #
# Contexte partagé entre pages (scénario + magasin + hypothèses + promo simulée)
# --------------------------------------------------------------------------- #
def store_label(s):
    if s == config.ONLINE_STORE_ID:
        return "Canal Online"
    return "Réseau entier" if s == "Tous" else f"{s} — {STORE_NAME.get(s, s)}"


def get_context(require_forecast=True):
    """Charge les résultats du scénario courant et calcule la cascade CA en
    tenant compte des hypothèses et de la campagne promo éventuellement saisies
    (page « Combien va-t-on vendre ? »). Renvoie un dict, ou None si la prévision
    n'a pas encore été générée."""
    scenario = st.session_state.get("scenario", 1)
    sel_store = st.session_state.get("sel_store", "Tous")
    RES = load_results(scenario)
    if require_forecast and RES["forecast"] is None:
        return {"scenario": scenario, "sel_store": sel_store, "RES": RES, "missing": True}

    ctx = {"scenario": scenario, "sel_store": sel_store, "RES": RES, "missing": False}
    if RES["forecast"] is None:
        return ctx

    months = sorted(RES["forecast"]["date"].dt.to_period("M").astype(str).unique())
    if "hyp" not in st.session_state or list(st.session_state.hyp.month) != months:
        st.session_state.hyp = default_hypotheses(months)
    hyp = st.session_state.hyp

    # campagne promo : utilisée seulement si elle a été construite pour CE scénario
    fc = RES["forecast"]
    if st.session_state.get("fc_sim") is not None and st.session_state.get("fc_sim_scenario") == scenario:
        fc = st.session_state.fc_sim

    casc = cascade_cached(fc, TABLES["sales"], TABLES["traffic"], hyp)
    casc_base = cascade_cached(RES["forecast"], TABLES["sales"], TABLES["traffic"], None)
    if sel_store != "Tous":
        casc_view = casc[casc.store_id == sel_store]
        casc_base_view = casc_base[casc_base.store_id == sel_store]
    else:
        casc_view, casc_base_view = casc, casc_base

    ctx.update(hyp=hyp, fc=fc, casc=casc, casc_view=casc_view, casc_base_view=casc_base_view,
               months=months)
    return ctx


def page_header(title, subtitle):
    st.markdown(f'<div class="ptitle">{title}</div>'
                f'<div class="psub">{subtitle}</div><div class="rule"></div>',
                unsafe_allow_html=True)


def kpi(col, libelle, valeur, detail="", couleur=None):
    col.markdown(f'<div class="kpi"><div class="kpi-l">{libelle}</div>'
                 f'<div class="kpi-v">{valeur}</div>'
                 f'<div class="kpi-d" style="color:{couleur or MUTED}">{detail}</div></div>',
                 unsafe_allow_html=True)


def echelle(valeurs):
    """(diviseur, unité, libellé d'axe) : milliers d'euros sous 0,5 M€, millions au-delà."""
    return ((1e6, "M€", "CA net du mois (millions d'euros)") if max(valeurs) >= 5e5
            else (1e3, "k€", "CA net du mois (milliers d'euros)"))


def section(titre):
    st.markdown(f'<div class="sec">{titre}</div>', unsafe_allow_html=True)


def tableau(entetes, lignes, texte=(0,)):
    """Petit tableau HTML : chiffres à droite, colonnes `texte` à gauche."""
    def rang(cellules, balise):
        return "<tr>" + "".join(f'<{balise} style="text-align:{"left" if i in texte else "right"}">{c}</{balise}>'
                                for i, c in enumerate(cellules)) + "</tr>"
    h, b = rang(entetes, "th"), "".join(rang(l, "td") for l in lignes)
    st.markdown(f'<div class="tab"><table>{h}{b}</table></div>', unsafe_allow_html=True)


def story_block(question, method, read, good):
    """Bandeau narratif homogène en tête de page analytique : rappelle la question
    métier, la méthode, la clé de lecture et ce qu'un bon résultat montre — pour
    qu'un lecteur non initié sache toujours quoi regarder."""
    st.markdown(
        f'<div class="narr">'
        f'<div class="narr-row"><span class="narr-k">La question</span>'
        f'<span class="narr-v">{question}</span></div>'
        f'<div class="narr-row"><span class="narr-k">Notre méthode</span>'
        f'<span class="narr-v">{method}</span></div>'
        f'<div class="narr-row"><span class="narr-k">Comment lire</span>'
        f'<span class="narr-v">{read}</span></div>'
        f'<div class="narr-row"><span class="narr-good">Bon signe</span>'
        f'<span class="narr-v">{good}</span></div>'
        f'</div>', unsafe_allow_html=True)


def forecast_missing_stop(ctx):
    st.error(f"La prévision du scénario {ctx['scenario']} n'a pas encore été générée. "
             f"Lancer dans un terminal :  `uv run python -m src.forecast --scenario {ctx['scenario']}` "
             f"(ou `uv run python main.py` pour tout produire).")
    st.stop()


def ca_band_by_month(casc_df, factors):
    """Fourchette P10/P90 du CA mensuel, calibrée sur le backtest (ou None si
    les facteurs ne sont pas disponibles)."""
    if factors is None or casc_df is None or len(casc_df) == 0:
        return None
    sd = pi.store_day_bounds(casc_df, factors, value="ca_net")
    rho, rho_m = pi.rho_de(factors)
    rows = [(m, *pi.aggregate_band(g, rho=rho, rho_magasins=rho_m)) for m, g in sd.groupby("month")]
    return pd.DataFrame(rows, columns=["month", "point", "lo", "hi"])


def ca_band_total(casc_df, factors):
    """Fourchette P10/P90 du CA total prévu (ou None)."""
    if factors is None or casc_df is None or len(casc_df) == 0:
        return None
    rho, rho_m = pi.rho_de(factors)
    return pi.aggregate_band(pi.store_day_bounds(casc_df, factors, value="ca_net"),
                             rho=rho, rho_magasins=rho_m)


# --------------------------------------------------------------------------- #
# PAGE — Accueil
# --------------------------------------------------------------------------- #
def page_guide():
    c, six = CHIFFRES, CHIFFRES["six_mois"]
    att, don = c["atterrissage"]["scenario1"], c["donnees"]
    fiab = c["fiabilite_28_jours"]["base"]
    st.markdown(f"""
    <div class="hero">
      <div class="fictif">Enseigne fictive · données entièrement synthétiques</div>
      <div class="hero-t">Piloter les ventes d'un réseau de magasins</div>
      <div class="hero-s">Nous sommes fin juin {YEAR}. Le premier semestre est connu. La direction demande&nbsp;:
      où finira l'année, avec quelles promotions et combien de vendeurs&nbsp;? {don["magasins"]} magasins,
      un site internet et {don["produits"]} produits d'animalerie&nbsp;: trop de combinaisons pour l'intuition.
      Cet outil prévoit les ventes, les traduit en euros puis en personnel, et dit de combien il se trompe.</div>
    </div>
    """, unsafe_allow_html=True)

    k1, k2, k3 = st.columns(3)
    kpi(k1, f"Chiffre d'affaires {YEAR} attendu", eur(att["total"]),
        f'{pct(att["total"] / att["an_dernier"] - 1, 1, True)} par rapport à {YEAR - 1}')
    kpi(k2, "Erreur par magasin et par jour", pct(fiab["modele"]["magasin_jour"]),
        f'{pct(fiab["moyenne_8_semaines"]["magasin_jour"])} pour la meilleure règle simple')
    kpi(k3, "Écart à 6 mois, réseau entier", pct(six["ecart_reseau_moyen"]["apres"]),
        f'{pct(six["ecart_reseau_moyen"]["avant"])} avant correction · 4 essais sur le passé')

    section("Parcours conseillé — 5 minutes")
    etapes = [
        (P_CA, "1 min", "Combien va-t-on vendre&nbsp;?",
         "Le chiffre d'affaires des 6 prochains mois et les promotions prévues. Ouvrez «&nbsp;Simuler&nbsp;» "
         "et changez une hypothèse&nbsp;: la prévision se recalcule."),
        (P_PRODUIT, "1 min", "Zoom produit",
         "Le niveau de détail réel de l'outil&nbsp;: un produit, un magasin, un jour. "
         "Promotions et ruptures de stock y sont visibles."),
        (P_ATTERRISSAGE, "1 min", "Comment finira l'année&nbsp;?",
         "Le réalisé plus le prévu, avec une fourchette et la comparaison à l'an dernier."),
        (P_ETP, "45 s", "Besoin en personnel",
         "Les ventes prévues deviennent un effectif par magasin et par heure."),
        (P_ECARTS, "30 s", "Écarts prévu / réel",
         "Prix, volume, mix&nbsp;: pourquoi le réel s'est écarté du prévu."),
        (P_CONFIANCE, "45 s", "Peut-on s'y fier&nbsp;?",
         "Les tests sur le passé, ce qui a été corrigé, et l'essai météo qui n'a pas payé."),
    ]
    for i, (page, duree, titre, texte) in enumerate(etapes, 1):
        a, b = st.columns([4.6, 1.4], vertical_alignment="center")
        a.markdown(f'<div class="qstep"><div class="num">{i}</div>'
                   f'<div class="body"><span class="q">{titre}</span> <span class="to">· {duree}</span><br>'
                   f'{texte}</div></div>', unsafe_allow_html=True)
        b.page_link(page, label="Ouvrir la page")

    section("Repères")
    with st.expander("Le vocabulaire en une minute"):
        st.markdown("""
- **Chiffre d'affaires net** : ce qui est encaissé, remises déduites.
- **Panier moyen** : prix moyen d'un article × nombre d'articles par ticket.
- **Atterrissage** : réalisé + prévu, donc le résultat probable de l'année.
- **ETP** (équivalent temps plein) : 1 = une personne à temps complet.
- **WAPE** (erreur absolue pondérée) : somme des écarts entre prévu et réel, rapportée aux ventes.
  Plus c'est bas, mieux c'est.
- **Fourchette P10–P90** : deux bornes entre lesquelles le réel doit tomber environ 8 fois sur 10.
- **Mix** : la part des produits chers et bon marché dans les ventes.
""")
    with st.expander("D'où viennent les données"):
        st.markdown(f"""
**Tout est fabriqué par un programme**, sauf la météo passée des villes (source publique Open-Meteo).
Les montants n'ont aucune valeur commerciale.

- {don["magasins"]} magasins dans de vraies villes françaises, plus un canal Online ; la taille de la ville
  fixe celle du magasin.
- {don["produits"]} produits en {don["familles"]} familles, 5 ans de ventes quotidiennes
  ({fr(don["lignes"])} lignes), {don["campagnes"]} campagnes promotionnelles.
- {pct(don["part_zero"], 0)} de journées sans vente pour un produit donné, {pct(don["part_rupture"])} de
  journées en rupture de stock.
- Des comportements connus y ont été placés (samedi, saisons, fêtes, promotions, inflation) :
  on peut donc vérifier que le modèle les retrouve. L'effet de la météo a été **accentué** exprès.
""")


# --------------------------------------------------------------------------- #
# PAGE — Combien va-t-on vendre ? (prévision & CA + hypothèses/promo)
# --------------------------------------------------------------------------- #
def page_ca():
    ctx = get_context()
    page_header("Combien va-t-on vendre&nbsp;?",
                f"Chiffre d'affaires attendu sur le 2ᵉ semestre {YEAR} — "
                f"{store_label(ctx['sel_store'])} · scénario {ctx['scenario']}")
    if ctx["missing"]:
        forecast_missing_stop(ctx)

    story_block(
        question="Combien chaque magasin va-t-il vendre sur le 2ᵉ semestre, et combien cela "
                 "représente-t-il en chiffre d'affaires&nbsp;?",
        method="On prévoit les quantités par produit, magasin et jour, puis on calcule "
               "<b>prix moyen × articles par ticket = panier moyen</b>, multiplié par le nombre de "
               "tickets. Vous pouvez tester vos hypothèses ou une promotion plus bas.",
        read="Les <b>barres</b> donnent le chiffre d'affaires (CA) net du mois, les <b>traits verticaux</b> "
             "la fourchette P10–P90. L'<b>erreur moyenne</b> est un taux d'erreur&nbsp;: plus il est bas, "
             "mieux c'est. Après un essai, une <b>ligne orange</b> rappelle la prévision d'origine.",
        good="Un profil mensuel cohérent avec la saison, et une erreur sous celle d'une règle simple "
             "(voir «&nbsp;Peut-on s'y fier&nbsp;?&nbsp;»).")

    cv, cbv = ctx["casc_view"], ctx["casc_base_view"]
    ca_scn, ca_ref = cv.ca_net.sum(), cbv.ca_net.sum()
    delta = ca_scn / ca_ref - 1 if ca_ref else 0
    ajuste = abs(delta) > 1e-9        # l'utilisateur a-t-il modifié quelque chose ?
    # KPI fiabilité : on affiche le WAPE au grain de PILOTAGE (magasin×jour),
    # celui qui décrit vraiment la fiabilité d'une prévision de CA. Le grain
    # produit×jour (~69 %) est du bruit pur et effraie à tort ; on le garde en
    # sous-titre pour rester transparent. Fallback sur le summary si le backtest
    # détaillé n'est pas là.
    err_main, err_sub, err_lbl = "—", "", "Erreur par magasin et par jour"
    grains = load_wape_grains(ctx["scenario"])
    if grains is not None and grains["magasin_jour"] is not None:
        sel = ctx["sel_store"]
        if sel != "Tous" and grains["par_magasin"].get(sel) is not None:
            # magasin précis : WAPE de CE magasin (grain jour), avec le réseau en repère
            err_lbl = f"Erreur par jour — {sel}"
            err_main = pct(grains["par_magasin"][sel])
            err_sub = f"{pct(grains['magasin_jour'])} en moyenne sur le réseau"
        else:
            # réseau entier : grain de pilotage, avec réseau/jour et produit-jour en repères
            err_main = pct(grains["magasin_jour"])
            err_sub = f"{pct(grains['produit_jour'])} par produit et par jour"
    elif ctx["RES"]["summary"] is not None:
        s = ctx["RES"]["summary"]
        wh = s.loc[s.modele == "recursive", "WAPE"].iloc[0]
        wn = s.loc[s.modele == "naive_saiso", "WAPE"].iloc[0]
        err_main = pct(wh)
        err_sub = f"vs {pct(wn)} pour une prévision naïve"

    k1, k2, k3, k4 = st.columns(4)
    # KPI 1 — le chiffre principal
    k1.markdown(f'<div class="kpi"><div class="kpi-l">CA net prévu — S2 {YEAR}</div>'
                f'<div class="kpi-v">{eur(ca_scn)}</div>'
                f'<div class="kpi-d" style="color:{OK_TEXT if delta >= 0 else ORANGE_TEXT}">'
                + (f'{pct(delta, 1, signe=True)} vs sans ajustement' if ajuste
                   else f'<span style="color:{MUTED}">aucun ajustement appliqué</span>')
                + '</div></div>', unsafe_allow_html=True)
    # KPI 2 — n'a de sens QUE si l'utilisateur a ajusté ; sinon c'est le même
    # chiffre affiché deux fois (source de confusion signalée en démo).
    if ajuste:
        k2.markdown(f'<div class="kpi"><div class="kpi-l">Sans vos ajustements</div>'
                    f'<div class="kpi-v">{eur(ca_ref)}</div>'
                    f'<div class="kpi-d" style="color:{MUTED}">prévision brute de l\'outil</div></div>',
                    unsafe_allow_html=True)
    else:
        tr = cv.transactions.sum()
        k2.markdown(f'<div class="kpi"><div class="kpi-l">Tickets prévus</div>'
                    f'<div class="kpi-v">{fr(tr / 1e3, 0)}{NBSP}k</div>'
                    f'<div class="kpi-d" style="color:{MUTED}">panier moyen '
                    f'{eur(ca_scn / max(tr, 1), 2)}</div></div>', unsafe_allow_html=True)
    # KPI 3 — ATTENTION : le WAPE est une ERREUR. L'ancien libellé « Fiabilité :
    # 69,4 % » se lisait « fiable à 69 % » alors que c'est l'inverse.
    k3.markdown(f'<div class="kpi"><div class="kpi-l">{err_lbl}</div>'
                f'<div class="kpi-v">{err_main}</div>'
                f'<div class="kpi-d" style="color:{MUTED}">WAPE · '
                f'{err_sub}</div></div>', unsafe_allow_html=True)
    factors = load_pi_factors(ctx["scenario"])
    band = ca_band_by_month(cv, factors)
    total_band = ca_band_total(cv, factors)
    if total_band is not None:
        _, tlo, thi = total_band
        k4.markdown(f'<div class="kpi"><div class="kpi-l">Fourchette S2 (P10–P90)</div>'
                    f'<div class="kpi-v">{eur(tlo)} – {eur(thi)}</div>'
                    f'<div class="kpi-d" style="color:{MUTED}">cible : 8 fois sur 10</div></div>', unsafe_allow_html=True)
    else:
        k4.markdown(f'<div class="kpi"><div class="kpi-l">Fourchette S2 (P10–P90)</div>'
                    f'<div class="kpi-v">—</div>'
                    f'<div class="kpi-d" style="color:{MUTED}">non calibrée</div></div>',
                    unsafe_allow_html=True)

    st.markdown('<div class="sec">Chiffre d\'affaires net prévu, mois par mois</div>',
                unsafe_allow_html=True)
    mm = cascade_monthly_cached(cv)
    mm_base = cascade_monthly_cached(cbv)
    ser = mm.groupby("month").ca_net.sum()
    # Axe en MILLIONS d'euros : un axe en euros bruts affichait « 1200000 »,
    # illisible. On trace donc en M€ et on remet le montant exact au survol.
    xs = [mois_fr(m) for m in ser.index]
    div, unite, axe = echelle(ser.values)
    mfig = go.Figure()
    mfig.add_bar(x=xs, y=ser.values / div, name="CA net prévu (trait : fourchette P10–P90)",
                 marker_color=PREVU,
                 error_y=None if band is None else dict(
                     type="data", symmetric=False, array=((band.hi - band.point) / div).values,
                     arrayminus=((band.point - band.lo) / div).values, color=INK, thickness=2, width=7),
                 customdata=[eur(v) for v in ser.values],
                 hovertemplate="<b>%{x}</b><br>CA net prévu : %{customdata}<extra></extra>")
    # La courbe « sans ajustement » n'est tracée QUE si l'utilisateur a ajusté
    # quelque chose : sinon elle se superpose exactement aux barres (deux séries
    # identiques = confusion inutile).
    if ajuste:
        base = mm_base.groupby("month").ca_net.sum()
        mfig.add_scatter(x=[mois_fr(m) for m in base.index], y=base.values / div,
                         name="Sans vos ajustements", mode="lines+markers",
                         line=dict(color=ORANGE, width=3),
                         customdata=[eur(v) for v in base.values],
                         hovertemplate="<b>%{x}</b><br>Sans ajustement : %{customdata}"
                                       "<extra></extra>")
    mfig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), plot_bgcolor="#fff",
                       paper_bgcolor="rgba(0,0,0,0)",
                       legend=dict(orientation="h", y=-0.18), **PLOTLY_FR)
    mfig.update_yaxes(title_text=axe, tickformat=",.1f" if unite == "M€" else ",.0f",
                      ticksuffix=f" {unite}", gridcolor=LINE, zeroline=False)
    mfig.update_xaxes(title_text="", type="category")
    st.plotly_chart(mfig, width="stretch", config={"displayModeBar": False})
    if band is not None:
        st.caption("Barres : CA net prévu. Traits verticaux : fourchette P10–P90, réglée sur des semestres "
                   "passés. Elle tient par magasin, moins bien pour le réseau entier "
                   "(voir « Peut-on s'y fier ? »).")

    section("Promotions déjà prévues sur la période")
    pr = TABLES["promos"]
    pr = pr[(pr.date_end > pd.Timestamp(config.HIST_END)) & (pr.date_start <= pd.Timestamp(config.FORECAST_END))]
    nb = TABLES["scope"].groupby("promo_id").sku_id.nunique()
    if ctx["sel_store"] != "Tous":
        exclu = "magasin" if ctx["sel_store"] == config.ONLINE_STORE_ID else "online"
        pr = pr[pr.perimeter != exclu]
    tableau(["Campagne", "Type", "Du", "Au", "Où", "Remise", "Produits"],
            [[r.campaign_name, TYPES_PROMO[r.promo_type], f"{r.date_start:%d/%m}", f"{r.date_end:%d/%m}",
              PERIMETRES[r.perimeter], pct(r.discount_rate, 0) if r.discount_rate else "—",
              int(nb[r.promo_id]) if r.promo_id in nb.index else "tous"]
             for r in pr.sort_values("date_start").itertuples()], texte=(0, 1, 4))
    st.caption("Ces campagnes sont connues du modèle : elles sont déjà dans la prévision.")

    # ------ contrôles facultatifs, repliés par défaut pour garder la page nette ------
    with st.expander("**Simuler : « et si… ? » — tester des hypothèses ou une promotion "
                     "(facultatif)**"):
        st.markdown('<div class="expl" style="box-shadow:none;padding:0 0 10px">'
                    'Ces deux encadrés servent à <b>tester un scénario</b>. Tant que vous n\'y touchez '
                    'pas, l\'outil affiche sa prévision brute. Dès que vous modifiez quelque chose, '
                    '<b>la prévision, l\'atterrissage et le besoin en personnel se recalculent</b>, et une <b>ligne orange</b> apparaît sur le graphique pour '
                    'rappeler la prévision d\'origine.</div>', unsafe_allow_html=True)
        hcol, pcol = st.columns([1.15, 1])
        with hcol:
            st.markdown("**A · Ajuster les hypothèses, mois par mois**")
            st.caption("Chaque valeur est un **multiplicateur** : 1,00 = inchangé · 1,02 = +2 % · "
                       "0,95 = −5 %. **Prix** = prix de vente moyen, **Articles** = articles par ticket. "
                       "« Δ inflation » = points d'inflation ajoutés ou retirés par rapport à la "
                       "trajectoire déjà intégrée aux prix (0 = on ne touche à rien).")
            # Le tableau de départ reste le même tant que la page est affichée : lui redonner
            # la version modifiée le recréait à chaque saisie et perdait une saisie sur deux.
            cle = f"hyp_editor_{st.session_state.get('hyp_version', 0)}"
            if cle not in st.session_state or "hyp_depart" not in st.session_state:
                st.session_state.hyp_depart = st.session_state.hyp.copy()
            hyp = st.data_editor(
                st.session_state.hyp_depart, key=cle, hide_index=True, width="stretch",
                column_config={
                    "month": st.column_config.TextColumn("Mois", disabled=True),
                    "coef_pv": st.column_config.NumberColumn(
                        "Prix ×", min_value=0.5, max_value=1.5, step=0.01,
                        help="Multiplicateur du prix de vente moyen."),
                    "coef_pa": st.column_config.NumberColumn(
                        "Articles ×", min_value=0.5, max_value=1.5, step=0.01,
                        help="Multiplicateur du nombre d'articles par ticket."),
                    "coef_transactions": st.column_config.NumberColumn(
                        "Tickets ×", min_value=0.5, max_value=1.5, step=0.01,
                        help="Multiplicateur du nombre de tickets (la fréquentation)."),
                    "inflation_delta_pct": st.column_config.NumberColumn(
                        "Δ inflation %", min_value=-5.0, max_value=5.0, step=0.1,
                        help="Écart d'inflation en points, en plus ou en moins."),
                })
            if not hyp.equals(st.session_state.hyp):
                st.session_state.hyp = hyp
                st.rerun()        # les chiffres du haut de page sont calculés avant ce tableau
            if st.button("Revenir aux hypothèses de départ"):
                st.session_state.hyp = default_hypotheses(ctx["months"])
                st.session_state.hyp_version = st.session_state.get("hyp_version", 0) + 1
                st.rerun()
        with pcol:
            st.markdown("**B · Simuler une campagne promotionnelle**")
            st.caption("Décrivez la campagne : l'outil propose une hausse des ventes déduite de "
                       "l'historique des promos similaires, que vous pouvez corriger. "
                       "Rien n'est appliqué tant que vous n'avez pas cliqué sur le bouton.")
            # Type et remise HORS du formulaire : ils fixent la hausse proposée. Dedans,
            # la proposition n'était recalculée qu'à la validation et écrasait la
            # valeur saisie par l'utilisateur.
            p_type = st.selectbox("Type de promotion", config.PROMO_TYPES, format_func=TYPES_PROMO.get,
                                 help="Chaque type a un effet différent : une remise crée un pic "
                                      "puis un creux, une opération influenceur culmine vers "
                                      "le 10e jour, etc.")
            # Sliders en POURCENTAGES ENTIERS : en flottants, Streamlit
            # affichait « 0.20 » / « 1.47 » (décimales anglaises, et valeur
            # illisible car écrite en orange sur le curseur orange). Un entier
            # « 20 % » est à la fois lisible et plus parlant qu'un multiplicateur.
            p_disc_pct = st.slider(
                "Niveau de remise (%)", 0, 50, 20, 5, disabled=p_type != "produits",
                help="Utilisé seulement par « Remise sur des produits » : 20 = 20 % de remise.")
            p_disc = p_disc_pct / 100
            with st.form("promo_form"):
                p_name = st.text_input("Nom de la campagne", "Ma campagne test",
                                       help="Sert uniquement à vous repérer.")
                f3, f4 = st.columns(2)
                p_start = f3.date_input("Début", pd.Timestamp(f"{YEAR}-10-01"),
                                        min_value=pd.Timestamp(config.HIST_END) + pd.Timedelta(days=1),
                                        max_value=pd.Timestamp(config.FORECAST_END),
                                        format="DD/MM/YYYY", help="Premier jour de la campagne.")
                p_end = f4.date_input("Fin", pd.Timestamp(f"{YEAR}-10-14"),
                                      min_value=pd.Timestamp(config.HIST_END) + pd.Timedelta(days=1),
                                      max_value=pd.Timestamp(config.FORECAST_END),
                                      format="DD/MM/YYYY", help="Dernier jour de la campagne.")
                p_perim = st.selectbox("Périmètre", list(PERIMETRES), format_func=PERIMETRES.get,
                                       help="Où la campagne s'applique.")
                p_cat = st.multiselect("Familles de produits ciblées",
                                       sorted(TABLES["products"].product_family.unique()),
                                       default=["Chien"],
                                       help="La campagne ne touchera que ces familles. Sans effet pour "
                                            "les remises et cadeaux dès un montant d'achat et les "
                                            "ouvertures, qui portent sur tous les produits.")
                proposed = propose_uplift(UPLIFT_REF, p_type, p_disc)
                prop_pct = int(round((float(proposed) - 1) * 100))
                p_uplift_pct = st.slider(
                    "Hausse des ventes attendue (%)", -20, 200, prop_pct, 5,
                    help="Combien de ventes en plus la campagne apporte sur le périmètre ciblé. "
                         "50 = +50 % de ventes. L'outil pré-remplit cette valeur d'après "
                         "l'historique des promos du même type ; corrigez-la si besoin.")
                p_uplift = 1 + p_uplift_pct / 100
                st.caption(f"Proposition de l'outil pour ce type de promo : "
                           f"**{'+' if prop_pct >= 0 else ''}{prop_pct}{NBSP}%** de ventes "
                           f"(médiane observée dans l'historique)."
                           + (" À corriger à la baisse : ce type n'a été joué qu'en décembre, la hausse "
                              "mesurée contient celle de Noël." if p_type in ("mise_en_avant", "cadeau_seuil")
                              else ""))
                p_apply = st.form_submit_button("Appliquer la campagne à la prévision")
        if p_apply:
            skus = TABLES["products"].loc[
                TABLES["products"].product_family.isin(p_cat), "sku_id"].tolist()
            st.session_state.fc_sim = apply_promo_to_forecast(
                ctx["RES"]["forecast"], promo_type=p_type, date_start=p_start, date_end=p_end,
                perimeter=p_perim, sku_ids=skus, uplift=p_uplift,
                discount_rate=p_disc if p_type == "produits" else 0.0)
            st.session_state.fc_sim_scenario = ctx["scenario"]
            st.session_state.promo_name = p_name
            st.rerun()
        if st.session_state.get("fc_sim") is not None and \
                st.session_state.get("fc_sim_scenario") == ctx["scenario"]:
            c1b, c2b = st.columns([3, 1])
            c1b.success(f"Campagne « {st.session_state.get('promo_name', '')} » appliquée.")
            if c2b.button("Retirer la campagne"):
                st.session_state.fc_sim = None
                st.rerun()


# --------------------------------------------------------------------------- #
# PAGE — Zoom produit (le grain réel : magasin × produit × jour)
# --------------------------------------------------------------------------- #
def page_produit():
    ctx = get_context()
    page_header("Zoom produit", f"Un produit, jour par jour · {store_label(ctx['sel_store'])} · "
                                f"scénario {ctx['scenario']}")
    if ctx["missing"]:
        forecast_missing_stop(ctx)
    prod, hist_end = TABLES["products"], pd.Timestamp(config.HIST_END)
    a, b, c = st.columns([1.2, 2, 1.2])
    fam = a.selectbox("Famille", sorted(prod.product_family.unique()), index=2)
    choix = prod[prod.product_family == fam]
    noms = dict(zip(choix.sku_id.tolist(), choix.sku_label.tolist()))
    sku = b.selectbox("Produit", list(noms), format_func=noms.get)
    pas = c.radio("Afficher par", ["Jour", "Semaine"], horizontal=True)

    v = TABLES["sales"]
    v = v[v.sku_id == sku]
    f = ctx["fc"]
    f = f[f.sku_id == sku]
    if ctx["sel_store"] != "Tous":
        v, f = v[v.store_id == ctx["sel_store"]], f[f.store_id == ctx["sel_store"]]
    an = v[v.date > hist_end - pd.Timedelta(days=364)]
    rup = an[an.is_rupture == 1]
    s2_n1 = v[(v.date > hist_end - pd.DateOffset(years=1)) & (v.date <= pd.Timestamp(f"{YEAR - 1}-12-31"))]

    k1, k2, k3, k4 = st.columns(4)
    q, q1 = f.quantity_pred.sum(), s2_n1.quantity.sum()
    kpi(k1, f"Quantité prévue — S2 {YEAR}", fr(q),
        f"{pct(q / q1 - 1, 1, True)} par rapport au S2 {YEAR - 1}" if q1 else "pas de référence l'an dernier")
    kpi(k2, f"CA prévu — S2 {YEAR}", eur(f.ca_pred.sum()), f"prix moyen {eur(f.ca_pred.sum() / max(q, 1e-9), 2)}")
    kpi(k3, "Jours sans vente", pct((an.quantity == 0).mean(), 0),
        "par magasin, 12 derniers mois")
    kpi(k4, "Ruptures de stock", fr(len(rup)),
        f"journées-magasin sur 12 mois ({pct(len(rup) / max(len(an), 1))})")

    section("Ventes réelles, puis prévision")
    nb_j = 90 if pas == "Jour" else 364
    h = v[v.date > hist_end - pd.Timedelta(days=nb_j)].groupby("date").agg(
        q=("quantity", "sum"), rup=("is_rupture", "max"))
    p = f.groupby("date").quantity_pred.sum()
    if pas == "Semaine":
        # semaines complètes seulement : une semaine coupée ressemblerait à une chute
        entiere = lambda s: s.resample("W-SUN").sum()[s.resample("W-SUN").count() == 7]
        reel_y, prev_y = entiere(h.q), entiere(p)
    else:
        reel_y, prev_y = h.q, p
    fig = go.Figure()
    fig.add_scatter(x=reel_y.index, y=reel_y.values, name="Réel", mode="lines", line=dict(color=OK, width=2),
                    hovertemplate="%{x|%d/%m/%Y}<br>Vendu : %{y:,.0f}<extra></extra>")
    fig.add_scatter(x=prev_y.index, y=prev_y.values, name="Prévision", mode="lines",
                    line=dict(color=NAVY, width=2),
                    hovertemplate="%{x|%d/%m/%Y}<br>Prévu : %{y:,.1f}<extra></extra>")
    if pas == "Jour" and h.rup.any():
        r = h[h.rup == 1]
        fig.add_scatter(x=r.index, y=r.q, name="Rupture dans au moins un magasin", mode="markers",
                        marker=dict(color=ORANGE, size=8, symbol="x"),
                        hovertemplate="%{x|%d/%m/%Y}<br>Rupture de stock<extra></extra>")
    # campagnes qui touchent ce produit sur la période affichée
    pr, sc = TABLES["promos"], TABLES["scope"]
    cibles = set(sc[sc.sku_id == sku].promo_id)
    exclu = {"Tous": None, config.ONLINE_STORE_ID: "magasin"}.get(ctx["sel_store"], "online")
    vues = []
    for r in pr.sort_values("date_start").itertuples():
        touche = r.promo_id in cibles or r.promo_type in ("seuils", "cadeau_seuil")
        if touche and r.perimeter != exclu and r.date_end >= reel_y.index.min() and r.date_start <= prev_y.index.max():
            vues.append(r.campaign_name)
            fig.add_vrect(x0=r.date_start, x1=r.date_end + pd.Timedelta(days=1), fillcolor=WARN, opacity=0.16,
                          line_width=0, layer="below")
    if vues:
        fig.add_scatter(x=[None], y=[None], mode="markers", name="Promotion",
                        marker=dict(color=WARN, opacity=0.4, size=12, symbol="square"))
    fig.update_layout(height=390, margin=dict(l=60, r=10, t=20, b=10), plot_bgcolor="#fff",
                      paper_bgcolor="rgba(0,0,0,0)", legend=dict(orientation="h", y=-0.14), **PLOTLY_FR)
    fig.update_yaxes(title_text=f"Articles vendus par {pas.lower()}", gridcolor=LINE, zeroline=False,
                     rangemode="tozero")
    mois = pd.date_range(reel_y.index.min(), prev_y.index.max(), freq="MS")
    mois = mois[::2] if len(mois) > 14 else mois
    fig.update_xaxes(tickvals=mois, ticktext=[mois_fr(m.strftime("%Y-%m")) for m in mois])
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    if vues:
        st.caption("Promotions sur la période : " + ", ".join(vues) + ".")
    st.markdown(f"""<div class="expl"><b>Pourquoi les ruptures comptent.</b> Un jour de rupture, les ventes ne
    disent pas la demande. Le modèle garde ces jours mais les écoute moins&nbsp;: poids 0,5 si l'on a vendu un
    peu, 0,1 si l'on n'a rien vendu, au lieu de 1. La prévision est ainsi moins tirée vers le bas par les ruptures passées.
    <br><b>Limite.</b> À ce niveau de détail, le hasard domine&nbsp;: l'erreur moyenne est de
    {pct(CHIFFRES["fiabilite_28_jours"]["base"]["modele"]["produit_jour"], 0)} par produit et par jour. La courbe
    prévue est une moyenne attendue, plus lisse que la réalité.</div>""", unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# PAGE — Comment finira l'année ? (atterrissage)
# --------------------------------------------------------------------------- #
def page_atterrissage():
    ctx, six = get_context(), CHIFFRES["six_mois"]
    page_header(f"Comment va finir l'année&nbsp;? — atterrissage {YEAR}",
                f"{store_label(ctx['sel_store'])} · scénario {ctx['scenario']}")
    if ctx["missing"]:
        forecast_missing_stop(ctx)

    story_block(
        question="Si l'on prolonge la tendance, où l'année entière va-t-elle atterrir en chiffre "
                 "d'affaires&nbsp;?",
        method="On additionne le <b>réel déjà encaissé</b> (janv.–juin) et le <b>prévu</b> (juil.–déc.). "
               "Le modèle fixe la prévision des 28 premiers jours. Ensuite il répartit les ventes par "
               "produit et par jour, mais le <b>niveau</b> vient de l'an dernier, corrigé de la tendance "
               "de chaque magasin.",
        read="Barres <b>vertes</b>&nbsp;: réel. Barres <b>violettes</b>&nbsp;: prévision, avec sa fourchette "
             "P10–P90 (les traits verticaux). Les <b>tirets orange</b> donnent le même mois l'an dernier.",
        good=f"Un total proche de l'an dernier corrigé de la tendance. Rejouée quatre fois sur le passé, "
             f"cette méthode s'est écartée du réel de {pct(six['ecart_reseau_moyen']['apres'])} en moyenne, "
             f"contre {pct(six['ecart_reseau_moyen']['avant'])} pour le modèle seul.")

    mm = cascade_monthly_cached(ctx["casc_view"])
    sales = TABLES["sales"]
    reel = sales[sales.date.dt.year == YEAR]
    if ctx["sel_store"] != "Tous":
        reel = reel[reel.store_id == ctx["sel_store"]]
    reel_m = reel.assign(month=reel.date.dt.to_period("M").astype(str)).groupby("month").revenue.sum()
    prev_m = mm.groupby("month").ca_net.sum()
    n1 = sales[sales.date.dt.year == YEAR - 1]
    if ctx["sel_store"] != "Tous":
        n1 = n1[n1.store_id == ctx["sel_store"]]
    n1_m = n1.groupby(n1.date.dt.month).revenue.sum()

    total = reel_m.sum() + prev_m.sum()
    # fourchette : seule la partie prévue (juil–déc) est incertaine ; le réel est acquis.
    factors = load_pi_factors(ctx["scenario"])
    band_total = ca_band_total(ctx["casc_view"], factors)
    k1, k2, k3, k4 = st.columns(4)
    kpi(k4, f"Par rapport à {YEAR - 1}", pct(total / n1_m.sum() - 1, 1, signe=True),
        f"{YEAR - 1} : {eur(n1_m.sum())}")
    if band_total is not None:
        _, plo, phi = band_total
        k1.markdown(f'<div class="kpi"><div class="kpi-l">Atterrissage {YEAR}</div>'
                    f'<div class="kpi-v">{eur(total)}</div>'
                    f'<div class="kpi-d" style="color:{MUTED}">fourchette&nbsp;: '
                    f'{eur(reel_m.sum() + plo)} – {eur(reel_m.sum() + phi)}</div></div>',
                    unsafe_allow_html=True)
    else:
        k1.markdown(f'<div class="kpi"><div class="kpi-l">Atterrissage {YEAR}</div>'
                    f'<div class="kpi-v">{eur(total)}</div>'
                    f'<div class="kpi-d" style="color:{MUTED}">année entière estimée</div></div>',
                    unsafe_allow_html=True)
    k2.markdown(f'<div class="kpi"><div class="kpi-l">Déjà réalisé (janv–juin)</div>'
                f'<div class="kpi-v">{eur(reel_m.sum())}</div>'
                f'<div class="kpi-d" style="color:{OK_TEXT}">observé — chiffre acquis</div></div>',
                unsafe_allow_html=True)
    if band_total is not None:
        _, plo, phi = band_total
        k3.markdown(f'<div class="kpi"><div class="kpi-l">Reste à faire (juil–déc)</div>'
                    f'<div class="kpi-v">{eur(prev_m.sum())}</div>'
                    f'<div class="kpi-d" style="color:{MUTED}">prévu · fourchette '
                    f'{eur(plo)} – {eur(phi)}</div></div>', unsafe_allow_html=True)
    else:
        k3.markdown(f'<div class="kpi"><div class="kpi-l">Reste à faire (juil–déc)</div>'
                    f'<div class="kpi-v">{eur(prev_m.sum())}</div>'
                    f'<div class="kpi-d" style="color:{MUTED}">prévu</div></div>',
                    unsafe_allow_html=True)

    st.markdown('<div class="sec">Mois par mois — ce qui est acquis, puis ce qui est prévu</div>',
                unsafe_allow_html=True)
    div, unite, axe = echelle(list(reel_m.values) + list(prev_m.values))
    afig = go.Figure()
    afig.add_bar(x=[mois_fr(m) for m in reel_m.index], y=reel_m.values / div,
                 name="Réel encaissé (janv–juin)", marker_color=OK,
                 customdata=[eur(v) for v in reel_m.values],
                 hovertemplate="<b>%{x}</b><br>Réel encaissé : %{customdata}<extra></extra>")
    afig.add_bar(x=[mois_fr(m) for m in prev_m.index], y=prev_m.values / div,
                 name="Prévision (juil–déc)", marker_color=PREVU,
                 customdata=[eur(v) for v in prev_m.values],
                 hovertemplate="<b>%{x}</b><br>Prévu : %{customdata}<extra></extra>")
    afig.add_scatter(x=[mois_fr(m) for m in list(reel_m.index) + list(prev_m.index)],
                     y=[n1_m.get(pd.Period(m).month, 0) / div for m in list(reel_m.index) + list(prev_m.index)],
                     name=f"Même mois {YEAR - 1}", mode="markers",
                     marker=dict(symbol="line-ew", size=34, line=dict(color="#FF9500", width=4)),
                     hovertemplate="<b>%{x}</b><br>L'an dernier : %{y:,.2f} " + unite + "<extra></extra>")
    # Moustaches d'incertitude sur les mois prévus. Le marqueur porteur est
    # invisible (size=1, opacity=0) : on le sort donc de la légende, où il
    # apparaissait comme une entrée vide et incompréhensible.
    band = ca_band_by_month(ctx["casc_view"], factors)
    if band is not None:
        bm = band.set_index("month").reindex(prev_m.index)
        afig.add_scatter(x=[mois_fr(m) for m in prev_m.index], y=prev_m.values / div,
                         mode="markers", marker=dict(color=NAVY, size=1, opacity=0),
                         error_y=dict(type="data", symmetric=False,
                                      array=((bm.hi - bm.point) / div).values,
                                      arrayminus=((bm.point - bm.lo) / div).values,
                                      color=INK, thickness=2, width=7),
                         showlegend=False, hoverinfo="skip")
    afig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), plot_bgcolor="#fff",
                       paper_bgcolor="rgba(0,0,0,0)",
                       legend=dict(orientation="h", y=-0.18), **PLOTLY_FR)
    afig.update_yaxes(title_text=axe, tickformat=",.1f" if unite == "M€" else ",.0f",
                      ticksuffix=f" {unite}", gridcolor=LINE, zeroline=False)
    afig.update_xaxes(type="category")
    st.plotly_chart(afig, width="stretch", config={"displayModeBar": False})
    st.caption("Le réel est acquis : la fourchette ne porte que sur les mois à venir.")


# --------------------------------------------------------------------------- #
# PAGE — Besoin en personnel (ETP)
# --------------------------------------------------------------------------- #
def page_etp():
    ctx = get_context()
    page_header("De combien de vendeurs a-t-on besoin&nbsp;?",
                f"Effectif estimé par magasin (2ᵉ semestre {YEAR}) · scénario {ctx['scenario']}")
    if ctx["missing"]:
        forecast_missing_stop(ctx)

    story_block(
        question="Combien de vendeurs faut-il, magasin par magasin, pour absorber l'activité "
                 "prévue&nbsp;?",
        method="On convertit le CA et la fréquentation attendus, heure par heure, en charge de "
               "travail, à l'aide de <b>normes de productivité</b> (CA/heure, tickets/heure) et des "
               "horaires d'ouverture. Résultat en <b>ETP</b> (1 = un temps complet). Les normes "
               "ci-dessous sont ajustables.",
        read="Le graphique du haut compare l'effectif moyen entre magasins&nbsp;; celui du bas montre "
             "la répartition sur une journée type, pour dimensionner les plannings.",
        good="Un classement des magasins cohérent avec leur taille, et une courbe journalière qui "
             "suit les heures d'affluence (le canal Online est exclu — pas de magasin physique).")

    st.markdown('<div class="sec">Les règles de calcul — modifiez-les pour voir l\'impact</div>',
                unsafe_allow_html=True)
    st.caption("Ces 4 valeurs sont des **hypothèses de travail**, à caler avec le métier. "
               "Chaque modification recalcule immédiatement les deux graphiques ci-dessous.")
    e1, e2, e3, e4 = st.columns(4)
    p_ca = e1.number_input(
        "CA par heure-vendeur (€)", 100.0, 500.0,
        float(ETP_DEFAULTS["prod_ca_per_hour"]), 10.0, format="%.0f",
        help="Combien d'euros de chiffre d'affaires un vendeur peut absorber en une heure. "
             "Plus la valeur est haute, moins il faut de vendeurs.")
    p_tk = e2.number_input(
        "Tickets par heure-vendeur", 5.0, 30.0,
        float(ETP_DEFAULTS["tickets_per_hour"]), 1.0, format="%.0f",
        help="Combien de passages en caisse un vendeur traite en une heure. "
             "C'est la 2ᵉ contrainte : on retient le besoin le plus élevé des deux.")
    p_min = e3.number_input(
        "Effectif minimum par heure", 1.0, 5.0,
        float(ETP_DEFAULTS["min_staff"]), 0.5, format="%.1f",
        help="Plancher de sécurité : nombre de personnes présentes même quand le magasin est vide.")
    p_hm = e4.number_input(
        "Heures par mois pour 1 ETP", 100.0, 200.0,
        float(ETP_DEFAULTS["hours_per_month"]), 1.0, format="%.2f",
        help="Durée mensuelle d'un temps plein (35 h/semaine = 151,67 h/mois). "
             "Sert à convertir des heures de travail en nombre de personnes.")

    params = (("prod_ca_per_hour", p_ca), ("tickets_per_hour", p_tk),
              ("min_staff", p_min), ("hours_per_month", p_hm))
    etp_hourly, _, etp_monthly = compute_etp_cached(ctx["casc"], TABLES["hourly"], STORES, params)
    etp_avg = etp_monthly.groupby("store_id").etp.mean().sort_values(ascending=False)

    st.markdown('<div class="sec">Effectif moyen nécessaire, par magasin</div>', unsafe_allow_html=True)
    efig = go.Figure(go.Bar(
        x=[STORE_NAME.get(s, s) for s in etp_avg.index], y=etp_avg.values,
        marker_color=NAVY, text=[fr(v, 1) for v in etp_avg.values], textposition="outside",
        customdata=[[s, fr(v, 1)] for s, v in zip(etp_avg.index, etp_avg.values)],
        hovertemplate="<b>%{x}</b> (%{customdata[0]})<br>"
                      "%{customdata[1]} personnes à temps plein<extra></extra>"))
    # marge gauche explicite : le titre d'axe était tronqué (« … par m »)
    efig.update_layout(height=360, margin=dict(l=70, r=10, t=30, b=80), plot_bgcolor="#fff",
                       paper_bgcolor="rgba(0,0,0,0)", **PLOTLY_FR)
    efig.update_yaxes(title_text="ETP moyen par mois", gridcolor=LINE, zeroline=False)
    efig.update_xaxes(tickangle=-40)
    st.plotly_chart(efig, width="stretch", config={"displayModeBar": False})
    st.caption(f"Total du réseau : **{fr(etp_avg.sum(), 1)} ETP** en moyenne par mois. Un **ETP** = un salarié à temps plein. « {fr(etp_avg.iloc[0], 1)} » pour "
               f"le 1ᵉʳ magasin signifie qu'il faut l'équivalent de {fr(etp_avg.iloc[0], 1)} personnes "
               "à temps plein en moyenne sur le semestre. Le canal Online est absent : pas de "
               "magasin physique.")

    etp_store = ctx["sel_store"] if ctx["sel_store"] != "Tous" else etp_avg.index[0]
    auto = ctx["sel_store"] == "Tous"
    st.markdown(f'<div class="sec">Une journée type (samedi) — {store_label(etp_store)}</div>',
                unsafe_allow_html=True)
    st.caption(("Aucun magasin n'étant sélectionné, on montre ici **le plus gros du réseau**. "
                "Choisissez un magasin dans le menu de gauche pour voir le sien. " if auto else "")
               + "Le samedi est le jour le plus chargé : c'est lui qui dimensionne le planning.")
    day_prof = (etp_hourly[etp_hourly.store_id == etp_store]
                .assign(dow=lambda d: pd.to_datetime(d.date).dt.day_of_week)
                .query("dow == 5").groupby("hour").staff.mean())
    pfig = go.Figure(go.Scatter(
        x=[f"{int(h)} h" for h in day_prof.index], y=day_prof.values, fill="tozeroy",
        line=dict(color=ORANGE, width=3), mode="lines+markers",
        customdata=[fr(v, 1) for v in day_prof.values],
        hovertemplate="<b>%{x}</b><br>%{customdata} personnes en rayon<extra></extra>"))
    pfig.update_layout(height=280, margin=dict(l=60, r=10, t=20, b=40), plot_bgcolor="#fff",
                       paper_bgcolor="rgba(0,0,0,0)", **PLOTLY_FR)
    pfig.update_xaxes(title_text="Heure de la journée", type="category")
    pfig.update_yaxes(title_text="Personnes en rayon", gridcolor=LINE, zeroline=False)
    st.plotly_chart(pfig, width="stretch", config={"displayModeBar": False})
    st.caption("Lecture — hauteur = nombre de personnes à avoir en rayon à cette heure-là. "
               "La forme de la courbe vient de la fréquentation et du CA par heure.")


# --------------------------------------------------------------------------- #
# PAGE — Écarts prévu / réel
# --------------------------------------------------------------------------- #
def page_ecarts():
    ctx = get_context(require_forecast=False)
    page_header("S'est-on trompé, et pourquoi&nbsp;?",
                f"{pd.Timestamp(config.HIST_END) - pd.Timedelta(days=config.BACKTEST_N_FOLDS * config.BACKTEST_HORIZON_DAYS - 1):%d/%m/%Y}"
                f" → {pd.Timestamp(config.HIST_END):%d/%m/%Y}, prévu par tranches de "
                f"{config.BACKTEST_HORIZON_DAYS} jours · "
                f"{store_label(ctx['sel_store'])} · scénario {ctx['scenario']}")

    story_block(
        question="Quand le réel s'écarte du prévu, d'où vient la différence — et est-ce inquiétant&nbsp;?",
        method="Sur les mois passés, on décompose l'écart de CA en trois causes indépendantes&nbsp;: "
               "<b>le prix</b> (vendu plus ou moins cher), <b>le volume</b> (plus ou moins d'unités), "
               "<b>le mix</b> (produits plus ou moins chers que d'habitude). L'écart de quantités "
               "(volume + mix) est ensuite reventilé entre promotions, calendrier et reste.",
        read="La page se lit en 3 temps&nbsp;: <b>1</b> le constat (prévu, réel, écart), "
             "<b>2</b> les 3 causes de l'écart (vert = a fait gagner du CA, orange = a fait perdre), "
             "<b>3</b> le détail de l'effet quantités (volume + mix).",
        good="Des écarts qui s'expliquent par des causes identifiables (une promo, un jour férié) "
             "plutôt que par un gros « autre » inexpliqué.")

    if ctx["RES"]["ecarts"] is None:
        st.info(f"Décomposition non calculée. Lancer :  `uv run python -m src.ecarts --scenario {ctx['scenario']}`")
        return
    ec = ctx["RES"]["ecarts"]
    if ctx["sel_store"] != "Tous":
        ec = ec[ec.store_id == ctx["sel_store"]]
    if ec.empty:
        st.info("Aucune donnée d'écart pour ce périmètre.")
        return
    agg = ec[["ca_prev", "effet_prix", "effet_volume", "effet_mix"]].sum()
    drivers = ec[["dont_promo", "dont_calendaire", "dont_autre"]].sum()
    ca_prev = float(agg.ca_prev)
    ecart = float(agg.effet_prix + agg.effet_volume + agg.effet_mix)
    ca_reel = ca_prev + ecart

    # --- 1. Les TOTAUX en KPI ------------------------------------------------- #
    # Ils étaient auparavant dans le même graphique que les écarts : des barres de
    # ~3 M€ à côté d'effets de ~40 k€ écrasaient totalement ces derniers (invisibles).
    # On sépare : les totaux ici, les écarts dans leur propre graphique ci-dessous.
    st.markdown('<div class="sec">1 · Le constat — prévu contre réel</div>', unsafe_allow_html=True)
    t1, t2, t3 = st.columns(3)
    t1.markdown(f'<div class="kpi"><div class="kpi-l">CA prévu</div>'
                f'<div class="kpi-v">{eur(ca_prev)}</div>'
                f'<div class="kpi-d" style="color:{MUTED}">ce que l\'outil annonçait</div></div>',
                unsafe_allow_html=True)
    t2.markdown(f'<div class="kpi"><div class="kpi-l">CA réel</div>'
                f'<div class="kpi-v">{eur(ca_reel)}</div>'
                f'<div class="kpi-d" style="color:{OK_TEXT}">ce qui a été encaissé</div></div>',
                unsafe_allow_html=True)
    t3.markdown(f'<div class="kpi"><div class="kpi-l">Écart total</div>'
                f'<div class="kpi-v" style="color:{OK_TEXT if ecart >= 0 else ORANGE_TEXT}">'
                f'{"+" if ecart >= 0 else "−"}{eur(abs(ecart))}</div>'
                f'<div class="kpi-d" style="color:{MUTED}">soit '
                f'{pct(ecart / ca_prev if ca_prev else 0, 1, signe=True)} du CA prévu</div></div>',
                unsafe_allow_html=True)

    # --- 2. D'où vient l'écart : graphique dédié, à l'échelle des écarts ------ #
    st.markdown('<div class="sec">2 · D\'où vient cet écart&nbsp;?</div>', unsafe_allow_html=True)
    causes = [("Prix", float(agg.effet_prix), "Vendu plus ou moins cher que prévu"),
              ("Volume", float(agg.effet_volume), "Plus ou moins d'unités vendues"),
              ("Mix", float(agg.effet_mix), "Produits plus ou moins chers que d'habitude")]
    cfig = go.Figure(go.Bar(
        x=[c[0] for c in causes], y=[c[1] / 1e3 for c in causes],
        marker_color=[OK if c[1] >= 0 else ORANGE for c in causes],
        text=["0 €" if round(c[1]) == 0 else f"{'+' if c[1] > 0 else '−'}{eur(abs(c[1]))}" for c in causes],
        textposition="outside",
        customdata=[[c[2], f"{'+' if c[1] >= 0 else '−'}{eur(abs(c[1]))}"] for c in causes],
        hovertemplate="<b>%{x}</b><br>%{customdata[0]}<br>%{customdata[1]}<extra></extra>"))
    cfig.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="#fff",
                       paper_bgcolor="rgba(0,0,0,0)", **PLOTLY_FR)
    cfig.update_yaxes(title_text="Contribution à l'écart (milliers d'euros)", tickformat=",.0f",
                      ticksuffix=" k€", gridcolor=LINE, zeroline=True,
                      zerolinecolor=MUTED, zerolinewidth=1)
    st.plotly_chart(cfig, width="stretch", config={"displayModeBar": False})
    st.caption("Ces trois causes s'additionnent **exactement** pour reconstituer l'écart total "
               "ci-dessus. Barre **verte** = la cause a fait gagner du CA ; **orange** = elle en a "
               "fait perdre. L'effet **prix** est nul ici : dans ces données, les prix futurs et les "
               "remises sont connus à l'avance.")

    # --- 3. Le détail de l'effet quantités (volume + mix) --------------------- #
    st.markdown('<div class="sec">3 · Et dans les quantités, qu\'est-ce qui joue&nbsp;?</div>',
                unsafe_allow_html=True)
    qte = float(agg.effet_volume + agg.effet_mix)
    st.caption(f"L'effet quantités, volume + mix ({'+' if qte >= 0 else '−'}{eur(abs(qte))}), "
               "se répartit entre ces trois postes.")
    d1, d2, d3 = st.columns(3)
    for col, (lab, v, aide) in zip(
            (d1, d2, d3),
            [("Effet promotions", float(drivers.dont_promo), "opérations commerciales"),
             ("Effet calendaire", float(drivers.dont_calendaire), "fériés, veilles et ponts, hors promo"),
             ("Autre", float(drivers.dont_autre), "saison, tendance, météo, aléa")]):
        col.markdown(f'<div class="kpi"><div class="kpi-l">{lab}</div>'
                     f'<div class="kpi-v" style="color:{OK_TEXT if v >= 0 else ORANGE_TEXT}">'
                     f'{"+" if v >= 0 else "−"}{eur(abs(v))}</div>'
                     f'<div class="kpi-d" style="color:{MUTED}">{aide}</div>'
                     f'</div>', unsafe_allow_html=True)
    if qte and abs(drivers.dont_autre) > abs(qte) / 2:
        st.markdown(f"""<div class="expl" style="margin-top:14px">Ici, «&nbsp;Autre&nbsp;» domine&nbsp;: l'écart vient
        surtout d'un niveau général prévu trop {"haut" if qte < 0 else "bas"}, pas d'une promotion ni d'un jour
        férié.</div>""", unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# PAGE — Peut-on s'y fier ? (tests sur le passé, horizon long, météo)
# --------------------------------------------------------------------------- #
def page_confiance():
    fiab, six = CHIFFRES["fiabilite_28_jours"], CHIFFRES["six_mois"]
    page_header("Peut-on s'y fier&nbsp;?", "Ce que l'outil aurait donné sur des périodes déjà connues")
    story_block(
        question="De combien la prévision se trompe-t-elle, et fait-elle mieux qu'une règle simple&nbsp;?",
        method="On cache une période connue, on la fait prévoir avec les seules informations d'avant, puis "
               "on compare. C'est ce qu'on appelle un <b>backtest</b>.",
        read="L'<b>erreur (WAPE)</b> est la somme des écarts rapportée aux ventes. L'<b>écart</b> est "
             "la différence de total&nbsp;: positif, on a prévu trop haut.",
        good="Une erreur sous celle des règles simples, et des écarts proches de zéro.")

    section(f"1 · À 28 jours — {config.BACKTEST_N_FOLDS} périodes, de mars à juin {YEAR}")
    noms = [("modele", "Modèle (scénario 1)"), ("moyenne_8_semaines", "Moyenne des 8 dernières semaines"),
            ("an_dernier", "Même jour l'an dernier"), ("semaine_precedente", "Semaine précédente")]
    tableau(["Méthode", "Erreur par magasin et par jour", "Erreur par produit et par jour", "Écart de volume"],
            [[f"<b>{n}</b>" if k == "modele" else n, pct(fiab["base"][k]["magasin_jour"]),
              pct(fiab["base"][k]["produit_jour"]), pct(fiab["base"][k]["biais"], 1, True)] for k, n in noms])

    section("2 · À 6 mois — deux semestres passés, chacun rejoué avec deux jours de départ")
    x = [f"{pd.Timestamp(f['debut']):%d/%m/%y} → {pd.Timestamp(f['fin']):%d/%m/%y}" for f in six["fenetres"]]
    fig = go.Figure()
    for cle, nom, coul in [("avant", "Modèle seul (avant)", ORANGE), ("apres", "Méthode livrée (après)", NAVY),
                           ("an_dernier", "Reprise de l'an dernier", "#8A93A3")]:
        y = [f[cle] * 100 for f in six["fenetres"]]
        fig.add_bar(x=x, y=y, name=nom, marker_color=coul, text=[f"{'+' if v >= 0 else ''}{fr(v, 1)}" for v in y],
                    textposition="outside", hovertemplate="%{x}<br>%{y:.1f} %<extra>" + nom + "</extra>")
    fig.update_layout(height=340, margin=dict(l=60, r=10, t=30, b=10), plot_bgcolor="#fff", barmode="group",
                      paper_bgcolor="rgba(0,0,0,0)", legend=dict(orientation="h", y=-0.16), **PLOTLY_FR)
    fig.update_yaxes(title_text="Écart de CA du réseau (%)", ticksuffix=" %", gridcolor=LINE, zeroline=True,
                     zerolinecolor=MUTED, range=[-9, 20])
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    e, m = six["erreur_magasin_semestre"], six["ecart_reseau_moyen"]
    st.markdown(f"""<div class="expl"><b>Ce qui n'allait pas.</b> Au-delà de quelques semaines, le modèle se
    nourrit de ses propres prévisions et dérive. Trois jours de décalage au départ suffisent à changer son résultat.
    <br><b>La correction.</b> Le niveau vient de l'an dernier × la tendance du magasin&nbsp;; le modèle ne garde que
    la répartition par produit et par jour. La méthode a été choisie sur quatre semestres plus anciens.
    <br><b>Le résultat.</b> Écart moyen du réseau&nbsp;: {pct(m["apres"])} contre {pct(m["avant"])}. Par magasin sur
    le semestre&nbsp;: {pct(e["apres"])} d'erreur contre {pct(e["avant"])}.
    <br><b>La limite.</b> Au total du réseau, reprendre simplement l'an dernier fait aussi bien, voire mieux
    ({pct(m["an_dernier"])}). Le gain est magasin par magasin ({pct(e["an_dernier"])} pour cette reprise). Deux
    semestres, cela reste peu, et leurs résultats étaient déjà en partie connus au moment du choix.</div>""", unsafe_allow_html=True)
    c = six["couverture"]
    st.caption(f"Fourchette P10–P90 sur ces mêmes semestres (cible : 80 %) : le réel y tombe "
               f"{pct(c['magasin × mois'], 0)} du temps par magasin et par mois, "
               f"{pct(c['réseau × mois'], 0)} pour le réseau et par mois. Sur le semestre entier du réseau, "
               f"seulement {pct(c['réseau × semestre'], 0)} des {len(six['fenetres'])} essais : à ce niveau, "
               "elle est trop étroite.")

    section("3 · La météo — un essai qui n'a pas payé")
    lig = [("Sans météo (scénario 1)", fiab["base"]), ("Avec la météo connue au moment de prévoir (scénario 2)",
            fiab["meteo"]), ("Avec une météo parfaitement devinée (théorique)", fiab["meteo_parfaite"])]
    tableau(["Prévision à 28 jours", "Erreur par magasin et par jour", "Écart de volume"],
            [[n, pct(f["modele"]["magasin_jour"]), pct(f["modele"]["biais"], 1, True)] for n, f in lig])
    st.markdown("""<div class="expl">La météo joue bien sur les ventes simulées, mais personne ne connaît la pluie
    dans trois semaines. Avec la seule information disponible, la météo normale de la saison, la prévision est
    <b>moins bonne</b>. Le premier essai semblait gagnant parce qu'il utilisait la météo réelle, connue après coup.
    <b>Décision&nbsp;: la météo n'est pas retenue.</b> Elle reste visible dans le scénario 2, et mériterait un nouvel
    essai pour les tout prochains jours, avec de vraies prévisions météo.</div>""", unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# PAGE — Ce qui pilote la prévision (explicabilité)
# --------------------------------------------------------------------------- #
def page_explain():
    page_header("Ce qui pilote la prévision",
                "Poids de chaque information dans les décisions du modèle")

    story_block(
        question="Sur quelles informations le modèle s'appuie-t-il vraiment pour prévoir&nbsp;?",
        method="On mesure, pour chaque information fournie au modèle, sa contribution à ses décisions, "
               "puis on regroupe par grande famille (historique, calendrier, prix, météo…).",
        read="À gauche, les 10 informations les plus influentes&nbsp;; à droite, le total par famille. "
             "Plus la barre est longue, plus l'information pèse.",
        good="Une hiérarchie plausible pour du retail&nbsp;: l'historique récent et la saisonnalité "
             "dominent, le prix et les promotions complètent, et aucune information absurde n'est en tête.")

    imp_path = config.RESULTS_DIR / "explain" / "feature_importance.csv"
    fam_path = config.RESULTS_DIR / "explain" / "by_family.csv"
    if not imp_path.exists():
        st.info("Explicabilité non calculée. Lancer :  `uv run python -m src.explain --scenario 2`")
        return
    imp = pd.read_csv(imp_path)
    fam = pd.read_csv(fam_path)
    g1, g2 = st.columns([1.5, 1])
    with g1:
        st.markdown('<div class="sec">Les 10 informations les plus influentes</div>', unsafe_allow_html=True)
        top = imp.head(10).iloc[::-1]
        ifig = go.Figure(go.Bar(x=top.importance_pct, y=top.libelle, orientation="h",
                                marker_color=NAVY,
                                text=[f"{fr(v, 1)}{NBSP}%" for v in top.importance_pct],
                                textposition="outside",
                                hovertemplate="<b>%{y}</b><br>%{x:.1f} % du poids<extra></extra>"))
        ifig.update_layout(height=380, margin=dict(l=10, r=40, t=20, b=40), plot_bgcolor="#fff",
                           paper_bgcolor="rgba(0,0,0,0)", **PLOTLY_FR)
        ifig.update_xaxes(title_text="Part du poids dans les décisions (%)", gridcolor=LINE,
                          range=[0, float(top.importance_pct.max()) * 1.18])
        st.plotly_chart(ifig, width="stretch", config={"displayModeBar": False})
    with g2:
        st.markdown('<div class="sec">Par famille</div>', unsafe_allow_html=True)
        ff = fam.iloc[::-1]
        # 1 décimale : arrondir à l'entier affichait « Météo : 0 » (pour 0,4 %),
        # ce qui contredisait le texte disant que la météo apporte un complément.
        ffig = go.Figure(go.Bar(x=ff.importance_pct, y=ff.famille, orientation="h",
                                marker_color=ORANGE,
                                text=[f"{fr(v, 1)}{NBSP}%" for v in ff.importance_pct],
                                textposition="outside",
                                hovertemplate="<b>%{y}</b><br>%{x:.1f} % du poids<extra></extra>"))
        ffig.update_layout(height=380, margin=dict(l=10, r=45, t=20, b=40), plot_bgcolor="#fff",
                           paper_bgcolor="rgba(0,0,0,0)", **PLOTLY_FR)
        ffig.update_xaxes(title_text="Part du poids (%)", gridcolor=LINE, range=[0, float(ff.importance_pct.max()) * 1.28])
        st.plotly_chart(ffig, width="stretch", config={"displayModeBar": False})
    st.caption("Lecture — ces poids disent **sur quoi le modèle s'appuie**, pas ce qui « cause » les "
               "ventes. Diagnostic calculé sur le scénario 2 (météo incluse), sur les 5 ans "
               "d'historique.")


# --------------------------------------------------------------------------- #
# Barre latérale (persistante) + navigation
# --------------------------------------------------------------------------- #
P_CA = st.Page(page_ca, title="Combien va-t-on vendre ?")
P_PRODUIT = st.Page(page_produit, title="Zoom produit")
P_ATTERRISSAGE = st.Page(page_atterrissage, title="Comment finira l'année ?")
P_ETP = st.Page(page_etp, title="Besoin en personnel")
P_ECARTS = st.Page(page_ecarts, title="Écarts prévu / réel")
P_CONFIANCE = st.Page(page_confiance, title="Peut-on s'y fier ?")
P_EXPLAIN = st.Page(page_explain, title="Ce qui pilote la prévision")
pages = st.navigation([st.Page(page_guide, title="Accueil", default=True), P_CA, P_PRODUIT, P_ATTERRISSAGE,
                       P_ETP, P_ECARTS, P_CONFIANCE, P_EXPLAIN])

with st.sidebar:
    st.markdown("### Filtres")
    st.caption("Ils s'appliquent aux pages de prévision, d'effectif et d'écarts.")
    st.radio(
        "Scénario de prévision", [1, 2], key="scenario",
        format_func=lambda s: ("1 — Base (calendrier + promos)" if s == 1
                               else "2 — Essai avec météo"),
        help="Quelles informations le modèle a le droit d'utiliser. "
             "Scénario 1 : historique, calendrier et promotions. "
             "Scénario 2 : avec la météo en plus ; moins fiable, car la météo à venir est inconnue.")
    st.selectbox(
        "Magasin analysé", ["Tous"] + STORES.store_id.tolist(), key="sel_store",
        format_func=store_label,
        help="« Réseau entier » additionne les 12 magasins et le canal Online. "
             "Choisissez un magasin pour ne voir que le sien.")
    st.markdown("<br>", unsafe_allow_html=True)
    st.caption("**Enseigne fictive, données synthétiques** : chiffres fabriqués pour la démonstration.")

pages.run()
