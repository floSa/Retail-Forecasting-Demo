"""Captures d'écran des 8 pages, pour la documentation.

Une fois, installer le navigateur : uv run --group dev playwright install chromium
Lancer l'application, puis :
    uv run --group dev python outils/captures.py [http://localhost:8501]
La variable CHROMIUM peut donner le chemin d'un navigateur déjà installé.
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

SORTIE = Path(__file__).resolve().parent.parent / "docs" / "captures"
NOMS = ["accueil", "ca", "produit", "atterrissage", "etp", "ecarts", "confiance", "explain"]
HAUTEUR = """() => { const c = [...document.querySelectorAll('[data-testid=stMainBlockContainer]')].at(-1);
    return Math.max(720, ...[...c.querySelectorAll('[data-testid=stElementContainer]')]
        .filter(e => !e.closest('details:not([open])')).map(e => e.getBoundingClientRect().bottom)) + 24; }"""

with sync_playwright() as p:
    nav = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
    page = nav.new_page(viewport={"width": 1400, "height": 2200})
    page.goto(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501")
    page.wait_for_selector(".hero", timeout=60_000)
    liens = page.locator('[data-testid="stSidebarNavLink"]')
    for i, nom in enumerate(NOMS):
        liens.nth(i).click()
        page.wait_for_timeout(4000)
        if page.locator('[data-testid="stException"]').count():
            sys.exit(f"Erreur affichée sur la page {nom}")
        page.screenshot(path=SORTIE / f"{nom}.png",
                        clip={"x": 0, "y": 0, "width": 1400, "height": page.evaluate(HAUTEUR)})
        print(nom)
    nav.close()
