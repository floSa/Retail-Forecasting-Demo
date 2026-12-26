# Le scénario de démonstration

> Enseigne fictive, données entièrement synthétiques. À dire dès la première phrase.

Durée : 5 minutes, puis les questions.

## Avant de commencer

- Lancer `uv run streamlit run dashboard_simulation.py` et ouvrir <http://localhost:8501>.
- Ouvrir chaque page une fois : les calculs sont ensuite gardés en mémoire.
- Vérifier les filtres : scénario 1, réseau entier.

## Le parcours

### 1. Accueil — 15 secondes

**Montrer** le bandeau et les trois chiffres.

**Dire** : « L'enseigne est inventée, les données aussi. Nous sommes fin juin 2026. La direction veut savoir où
finira l'année et combien de vendeurs prévoir. »

### 2. Combien va-t-on vendre ? — 1 minute

**Montrer** les barres, puis le tableau des promotions. Ouvrir « Simuler », mettre les tickets de septembre à
1,05 et valider avec Entrée.

**Dire** : « L'outil attend 5,40 millions d'euros au second semestre. Les promotions prévues sont déjà dedans. Je
teste 5 % de clients en plus en septembre : le total se recalcule tout de suite. »

Cliquer ensuite sur « Revenir aux hypothèses de départ ».

### 3. Zoom produit — 1 minute

**Montrer** un produit, passer de « Jour » à « Semaine », pointer une bande de promotion.

**Dire** : « Tout part d'ici : un produit, un magasin, un jour. Une rupture de stock n'est pas une absence de
demande. Le modèle écoute donc moins ces journées. »

### 4. Comment finira l'année ? — 1 minute

**Montrer** le total, puis les tirets orange de l'an dernier.

**Dire** : « On additionne le réalisé et le prévu : 10,49 millions, soit 3,0 % de plus que l'an dernier. La
fourchette va de 10,31 à 10,69. »

### 5. Besoin en personnel — 45 secondes

**Montrer** l'effectif par magasin, puis le profil par heure. Changer les ventes par heure de vendeur.

**Dire** : « les ventes deviennent un effectif, un peu moins de 50 temps pleins pour le réseau. Les normes sont des
hypothèses : ce sont les vôtres qu'il faudrait mettre. »

### 6. Écarts prévu / réel — 30 secondes

**Montrer** les trois barres.

**Dire** : « De mars à juin, le réel est 2,9 % sous le prévu. C'est le volume, pas le mix : on avait prévu trop
haut. »

### 7. Peut-on s'y fier ? — 45 secondes

**Montrer** le graphique avant / après.

**Dire** : « À six mois, le premier modèle se trompait de 9,6 % en moyenne. Nous l'avons vu en le rejouant sur le
passé. Une fois corrigé, l'écart est de 2,4 %. La météo, elle, n'a rien apporté : nous l'avons écartée. »

## Les questions probables

**Est-ce que cela bat une règle simple ?**
À 28 jours, oui : 15,5 % d'erreur par magasin et par jour, contre 18,8 % pour la moyenne des 8 dernières
semaines. À 6 mois, au total du réseau, reprendre l'an dernier fait aussi bien, voire mieux (2,1 % contre
2,4 %). Le gain est par magasin : 3,3 % contre 4,9 %.

**Pourquoi 70,7 % d'erreur par produit ?**
Un produit se vend souvent zéro ou une fois par jour dans un magasin. À ce niveau, le hasard domine. Les erreurs
se compensent quand on additionne.

**Pouvez-vous garantir la fourchette ?**
Non. Par magasin, elle tient environ 8 fois sur 10. Pour le semestre entier du réseau, le réel n'y est tombé que
2 fois sur 4.

**Vos tests sont-ils vraiment indépendants ?**
Pas totalement. La méthode a été choisie sur quatre semestres plus anciens. Mais nous connaissions déjà une
partie des résultats des deux derniers. Le détail est dans [la méthode](methode.md).

**Et avec nos données ?**
Rien n'est garanti. Il faut refaire les mêmes tests sur votre historique. C'est la première étape d'un projet.

**Pourquoi pas la météo ?**
On ne connaît pas la pluie dans trois semaines. Un nouvel essai aurait du sens pour les tout prochains jours,
avec de vraies prévisions météo.

**Est-ce prêt pour la production ?**
Non. Il manque la connexion aux données, les droits d'accès, le suivi de l'erreur dans le temps et un
réentraînement régulier.

**Que se passe-t-il pour un nouveau produit ?**
Le modèle s'appuie sur sa famille et son prix. Quatre produits de la démonstration ont été lancés en cours de
route. Pour un nouveau magasin, rien n'a été testé.

**Est-ce que cela commande la marchandise ?**
Non. L'outil prévoit la demande. Le calcul de stock et de commande n'est pas fait.
