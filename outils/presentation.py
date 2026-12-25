"""Fabrique docs/presentation.pptx. Tous les chiffres viennent de results/chiffres_cles.json.

    uv run --group dev python outils/presentation.py
"""
import json
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

RACINE = Path(__file__).resolve().parent.parent
CAPTURES = RACINE / "docs" / "captures"
C = json.loads((RACINE / "results" / "chiffres_cles.json").read_text(encoding="utf-8"))

MARINE, ORANGE, GRIS, ENCRE = (RGBColor.from_string(h) for h in ("201747", "E84E24", "5B6472", "1B1B2F"))
FOND, BLANC, CLAIR = (RGBColor.from_string(h) for h in ("F2F2F7", "FFFFFF", "8A93A3"))
POLICE = "Calibri"


def fr(x, n=1, signe=False):
    s = f"{x:{'+' if signe else ''},.{n}f}".replace(",", "\u202f").replace(".", ",")
    return s.replace("-", "\u2212")


def pct(x, n=1, signe=False):
    return fr(100 * x, n, signe) + "\u00a0%"


def meur(x):
    return fr(x / 1e6, 2) + "\u00a0M€"


prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
numero = 0


def texte(sl, x, y, w, h, contenu, taille=18, gras=False, couleur=ENCRE, aligne=PP_ALIGN.LEFT,
          ancre=MSO_ANCHOR.TOP, espace=6):
    """`contenu` : une ligne ou une liste ; dans une ligne, **mot** passe en gras."""
    tf = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
    tf.word_wrap, tf.vertical_anchor = True, ancre
    for i, ligne in enumerate([contenu] if isinstance(contenu, str) else contenu):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment, p.space_after = aligne, Pt(espace)
        for j, bout in enumerate(ligne.split("**")):
            r = p.add_run()
            r.text = bout
            r.font.size, r.font.bold, r.font.name = Pt(taille), gras or j % 2 == 1, POLICE
            r.font.color.rgb = couleur
    return tf


def bloc(sl, x, y, w, h, couleur=BLANC, forme=MSO_SHAPE.RECTANGLE):
    s = sl.shapes.add_shape(forme, Inches(x), Inches(y), Inches(w), Inches(h))
    s.fill.solid()
    s.fill.fore_color.rgb = couleur
    s.line.fill.background()
    s.shadow.inherit = False
    return s


def page(titre, notes):
    global numero
    numero += 1
    sl = prs.slides.add_slide(prs.slide_layouts[5])
    sl.background.fill.solid()
    sl.background.fill.fore_color.rgb = FOND
    t = sl.shapes.title
    t.left, t.top, t.width, t.height = Inches(0.6), Inches(0.4), Inches(12.1), Inches(0.9)
    t.text_frame.word_wrap, t.text_frame.vertical_anchor = True, MSO_ANCHOR.MIDDLE
    t.text = titre
    p = t.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    p.font.size, p.font.bold, p.font.name, p.font.color.rgb = Pt(28), True, POLICE, MARINE
    bloc(sl, 0.7, 1.3, 0.9, 0.05, ORANGE)
    sl.notes_slide.notes_text_frame.text = notes
    if numero == 1:
        return sl
    texte(sl, 0.6, 7.0, 10, 0.35, "Enseigne fictive, données entièrement synthétiques", 11, couleur=GRIS)
    texte(sl, 12.0, 7.0, 0.7, 0.35, str(numero), 11, couleur=GRIS, aligne=PP_ALIGN.RIGHT)
    return sl


def carte(sl, x, y, w, titre, valeur, detail, h=1.75):
    bloc(sl, x, y, w, h)
    texte(sl, x + 0.15, y + 0.12, w - 0.3, 0.4, titre, 14, True, GRIS)
    texte(sl, x + 0.15, y + 0.5, w - 0.3, 0.7, valeur, 30, True, MARINE)
    texte(sl, x + 0.15, y + 1.2, w - 0.3, 0.45, detail, 14, couleur=GRIS)


def image(sl, nom, x, y, w, h, haut=0.0, bas=1.0):
    """Capture recadrée : on enlève le menu de gauche, on garde la bande [haut, bas]."""
    larg, haute = Image.open(CAPTURES / f"{nom}.png").size
    gauche = 290 / larg
    ratio = larg * (1 - gauche) / (haute * (bas - haut))
    wi = min(w, h * ratio)
    pic = sl.shapes.add_picture(str(CAPTURES / f"{nom}.png"), Inches(x + (w - wi) / 2), Inches(y), Inches(wi))
    pic.crop_left, pic.crop_top, pic.crop_bottom = gauche, haut, 1 - bas
    pic.height = int(pic.width / ratio)
    pic._element.nvPicPr.cNvPr.set("descr", f"Capture de l'application, page {nom}")


def tableau(sl, x, y, w, lignes, largeurs, taille=15, haut=0.45, fort=1):
    t = sl.shapes.add_table(len(lignes), len(lignes[0]), Inches(x), Inches(y), Inches(w),
                            Inches(haut * len(lignes))).table
    for j, l in enumerate(largeurs):
        t.columns[j].width = Inches(l)
    for i, ligne in enumerate(lignes):
        for j, v in enumerate(ligne):
            c = t.cell(i, j)
            c.text, c.vertical_anchor = v, MSO_ANCHOR.MIDDLE
            c.fill.solid()
            c.fill.fore_color.rgb = MARINE if i == 0 else BLANC
            p = c.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if j == 0 else PP_ALIGN.RIGHT
            p.font.size, p.font.name, p.font.bold = Pt(taille), POLICE, i == 0 or i == fort
            p.font.color.rgb = BLANC if i == 0 else ENCRE


six, att, don = C["six_mois"], C["atterrissage"]["scenario1"], C["donnees"]
base, ec = C["fiabilite_28_jours"]["base"], C["ecarts"]
moy, sem, couv = six["ecart_reseau_moyen"], six["erreur_magasin_semestre"], six["couverture"]
tot, dedans = att["total"], round(couv["réseau × semestre"] * len(six["fenetres"]))

# 1 — Titre
sl = page("Prévoir les ventes d'un réseau de magasins",
          "Annoncer tout de suite que l'enseigne est inventée et que les données sont fabriquées.")
sl.background.fill.fore_color.rgb = MARINE
t = sl.shapes.title
t.top, t.height = Inches(2.3), Inches(1.2)
t.text_frame.paragraphs[0].font.size, t.text_frame.paragraphs[0].font.color.rgb = Pt(42), BLANC
sl.shapes[1].top = Inches(3.55)
texte(sl, 0.6, 3.8, 11, 1, "Chiffre d'affaires, promotions, personnel et atterrissage de l'année", 22, couleur=BLANC)
texte(sl, 0.6, 4.7, 11, 0.6, "Démonstrateur. Enseigne fictive, données entièrement synthétiques.", 18, True, BLANC)
texte(sl, 0.6, 6.2, 11, 0.5, "AOSIS Consulting", 14, couleur=BLANC)

# 2 — Problème
sl = page("Fin juin : quatre questions, trop de combinaisons",
          "Rester sur les questions du métier. Ne pas encore parler du modèle.")
for i, (q, d) in enumerate([("Combien va-t-on vendre ?", "Par magasin et par mois, promotions comprises"),
                            ("Où finira l'année ?", "Réalisé + prévu, comparé à l'an dernier"),
                            ("Combien de vendeurs ?", "Par magasin et par heure"),
                            ("Pourquoi cet écart ?", "Prix, volume ou mix de produits")]):
    y = 1.65 + i * 1.02
    bloc(sl, 0.7, y, 7.2, 0.88)
    bloc(sl, 0.7, y, 0.07, 0.88, ORANGE)
    texte(sl, 0.95, y + 0.05, 6.8, 0.4, q, 19, True, MARINE)
    texte(sl, 0.95, y + 0.44, 6.8, 0.4, d, 15, couleur=GRIS)
bloc(sl, 8.4, 1.65, 4.2, 3.94)
texte(sl, 8.65, 1.75, 3.8, 3.7, [
    "**Le périmètre**", f"{don['magasins']} magasins et un site internet", f"{don['produits']} produits d'animalerie",
    "5 ans de ventes par jour", f"{don['campagnes']} campagnes promotionnelles",
    f"{pct(don['part_zero'], 0)} de lignes sans vente", f"{pct(don['part_rupture'])} de lignes en rupture"], 17, espace=8)
texte(sl, 0.7, 5.95, 11.9, 0.8, "Une prévision par produit, par magasin et par jour. Tous les totaux se recoupent.",
      20, True, ORANGE)

# 3 — Atterrissage
sl = page(f"L'année finirait à {meur(tot)}, soit {pct(tot / att['an_dernier'] - 1, 1, True)} sur un an",
          "Le réalisé est acquis. Seul le second semestre est incertain.")
r = att["realise"]
carte(sl, 0.7, 1.6, 2.85, "Déjà réalisé", meur(r), "janvier à juin")
carte(sl, 3.75, 1.6, 2.85, "Prévu", meur(att["prevu"]), "juillet à décembre")
carte(sl, 6.8, 1.6, 2.85, "Total de l'année", meur(tot),
      f"entre {fr((r + att['prevu_bas']) / 1e6, 2)} et {meur(r + att['prevu_haut'])}")
carte(sl, 9.85, 1.6, 2.85, "Année précédente", meur(att["an_dernier"]), "pour comparer")
image(sl, "atterrissage", 0.7, 3.5, 12, 3.4, 0.55, 0.97)

# 4 — Application
sl = page("Le métier teste une hypothèse et voit le résultat",
          "Passer ici sur l'application : docs/scenario-demo.md donne le parcours de 5 minutes.")
image(sl, "ca", 0.6, 1.7, 7.6, 5.2, 0.263, 0.69)
texte(sl, 8.5, 1.7, 4.3, 5, [
    "**Prix, articles, tickets**", "On les règle mois par mois.", "**Promotion**",
    "L'outil propose une hausse, on la corrige.", "**Panier moyen**",
    f"{fr(C['panier_moyen'], 2)} € prévus par ticket.", "**Personnel**",
    f"{fr(C['personnel']['etp_reseau'], 0)} temps pleins en moyenne pour les magasins."], 18, espace=8)

# 5 — Fiabilité 28 jours
sl = page("À 28 jours, le modèle bat les règles simples",
          "Quatre périodes passées, de mars à juin 2026. Le modèle n'a vu que les données d'avant.")
noms = [("modele", "Modèle"), ("moyenne_8_semaines", "Moyenne des 8 dernières semaines"),
        ("an_dernier", "Même jour l'an dernier"), ("semaine_precedente", "Semaine précédente")]
tableau(sl, 0.7, 1.7, 11.9, [["Erreur (plus c'est bas, mieux c'est)", "Par magasin et par jour",
                             "Par produit et par jour"]] +
        [[n, pct(base[k]["magasin_jour"]), pct(base[k]["produit_jour"])] for k, n in noms], [5.9, 3, 3], 18, 0.6)
texte(sl, 0.7, 5.1, 11.9, 1.6, [
    "**Erreur** : somme des écarts entre prévu et réel, rapportée aux ventes (WAPE).",
    "Par produit et par jour, le hasard domine : on vend souvent zéro ou un article.",
    f"Sur les mêmes périodes, le réel est {pct(abs(ec['ecart_total'] / ec['ca_prev']))} sous le chiffre d'affaires prévu."], 18)

# 6 — Six mois
sl = page(f"À 6 mois, l'écart moyen passe de {pct(moy['avant'])} à {pct(moy['apres'])}",
          "Dire la limite sans attendre la question : au total du réseau, l'an dernier fait aussi bien, voire mieux.")
cd = CategoryChartData(number_format="0.0")
cd.categories = [f"{f['debut'][8:]}/{f['debut'][5:7]}/{f['debut'][2:4]} au {f['fin'][8:]}/{f['fin'][5:7]}/{f['fin'][2:4]}"
                 for f in six["fenetres"]]
for cle, n in [("avant", "Modèle seul"), ("apres", "Méthode livrée"), ("an_dernier", "Reprise de l'an dernier")]:
    cd.add_series(n, [round(f[cle] * 100, 1) for f in six["fenetres"]])
ch = sl.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.6), Inches(1.9), Inches(7.6), Inches(4.8), cd).chart
ch.font.size, ch.font.name = Pt(13), POLICE
ch.has_legend, ch.legend.position, ch.legend.include_in_layout = True, XL_LEGEND_POSITION.BOTTOM, False
ch.value_axis.visible, ch.value_axis.has_major_gridlines = False, False
ch.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
ch.plots[0].gap_width = 60
for s, coul in zip(ch.plots[0].series, (ORANGE, MARINE, CLAIR)):
    s.format.fill.solid()
    s.format.fill.fore_color.rgb = coul
    s.invert_if_negative = False
    dl = s.data_labels
    dl.show_value, dl.number_format, dl.number_format_is_linked = True, '+0.0;\u22120.0;0.0', False
    dl.position, dl.font.size = XL_LABEL_POSITION.OUTSIDE_END, Pt(12)
texte(sl, 0.6, 1.5, 7.6, 0.4, "Écart de chiffre d'affaires du réseau, en %", 15, True, GRIS)
texte(sl, 8.5, 1.6, 4.3, 5.2, [
    "**Le défaut** : seul, le modèle dérive au fil des mois.",
    "**La correction** : le niveau vient de l'an dernier et de la tendance du magasin.",
    f"**Par magasin** : {pct(sem['apres'])} d'erreur sur le semestre, contre {pct(sem['avant'])} avant et "
    f"{pct(sem['an_dernier'])} pour l'an dernier.",
    f"**La limite** : au total du réseau, reprendre l'an dernier fait aussi bien, voire mieux ({pct(moy['an_dernier'])})."],
    18, espace=12)

# 7 — Ce que l'on sait et ne sait pas
met, par = C["fiabilite_28_jours"]["meteo"], C["fiabilite_28_jours"]["meteo_parfaite"]
sl = page("Ce qui n'est pas prouvé, et ce qui n'a pas marché",
          "La météo est un essai écarté. Le premier résultat était faussé par une météo connue après coup.")
for x, titre, lignes in [
    (0.7, "La météo n'est pas retenue", [
        f"Sans météo : {pct(base['modele']['magasin_jour'])} d'erreur par magasin et par jour.",
        f"Avec la météo connue au moment de prévoir : {pct(met['modele']['magasin_jour'])}.",
        f"Avec une météo parfaitement devinée : {pct(par['modele']['magasin_jour'])}. C'est théorique.",
        "À retenter pour les tout prochains jours, avec de vraies prévisions météo."]),
    (6.8, "Les limites", [
        "Les données sont fabriquées : la méthode est montrée, pas un gain réel.",
        "Deux semestres de vérification, dont une partie des résultats était déjà connue.",
        f"Fourchette du réseau trop étroite : le semestre réel y tombe {dedans} fois sur {len(six['fenetres'])}.",
        "Pas de calcul de stock, de marge ni de masse salariale."])]:
    bloc(sl, x, 1.7, 5.8, 4.9)
    bloc(sl, x, 1.7, 5.8, 0.07, ORANGE)
    texte(sl, x + 0.25, 1.9, 5.3, 0.5, titre, 21, True, MARINE)
    texte(sl, x + 0.25, 2.6, 5.3, 3.9, lignes, 18, espace=12)

# 8 — Suite
sl = page("Avec de vraies données : tester d'abord, déployer ensuite",
          "Terminer sur la première étape : elle est courte et permet de s'arrêter si le résultat est mauvais.")
for i, (q, d) in enumerate([
    ("Réunir les données", "Ventes par jour, promotions, ruptures, horaires. Deux ans au moins."),
    ("Rejouer le passé", "Mêmes tests, mêmes règles simples en face. Si rien n'est gagné, on s'arrête."),
    ("Essayer dans quelques magasins", "Comparer chaque semaine le prévu et le réel."),
    ("Mettre en service", "Connexion aux données, droits d'accès, suivi de l'erreur.")]):
    y = 1.7 + i * 1.22
    bloc(sl, 0.7, y, 11.9, 1.05)
    ro = bloc(sl, 0.95, y + 0.22, 0.6, 0.6, MARINE, MSO_SHAPE.OVAL)
    ro.text_frame.text = str(i + 1)
    pp = ro.text_frame.paragraphs[0]
    pp.alignment, pp.font.size, pp.font.bold, pp.font.color.rgb = PP_ALIGN.CENTER, Pt(18), True, BLANC
    texte(sl, 1.8, y + 0.1, 10.5, 0.4, q, 20, True, MARINE)
    texte(sl, 1.8, y + 0.53, 10.5, 0.4, d, 16, couleur=GRIS)

m = prs.core_properties
m.title, m.author, m.last_modified_by = "Prévision des ventes d'un réseau de magasins", "AOSIS Consulting", ""
m.subject, m.keywords, m.comments = "Démonstrateur, enseigne fictive", "", "Données entièrement synthétiques"
prs.save(RACINE / "docs" / "presentation.pptx")
print("docs/presentation.pptx écrit")
