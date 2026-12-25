# Le guide de lecture des écrans

> Enseigne fictive, données entièrement synthétiques.

## Trois notions à connaître

**L'erreur (WAPE).** On fait prévoir une période déjà connue, puis on compare. Le WAPE est la somme des écarts,
rapportée aux ventes. C'est un taux d'erreur : plus il est bas, mieux c'est. Une erreur de 15,5 % ne veut pas
dire « fiable à 15,5 % ».

**La fourchette (P10–P90).** Deux bornes entre lesquelles le réel doit tomber environ 8 fois sur 10. Elle tient
par magasin. Elle est trop étroite pour le total du réseau.

**Le scénario.** Le scénario 1 est celui à utiliser. Le scénario 2 ajoute la météo : c'est un essai qui n'a pas
amélioré la prévision.

## Les filtres, à gauche

- **Scénario de prévision** : 1 (base) ou 2 (essai avec météo).
- **Magasin analysé** : le réseau entier, un magasin, ou le canal Online (le site internet).

Ils s'appliquent aux pages de prévision, de personnel et d'écarts.

## Combien va-t-on vendre ?

![Combien va-t-on vendre](captures/ca.png)

| Élément | Lecture |
|---|---|
| CA net prévu | Chiffre d'affaires du second semestre, remises déduites |
| Tickets prévus | Nombre de passages en caisse, et panier moyen |
| Erreur | Taux d'erreur mesuré à 28 jours |
| Barres et traits verticaux | Montant du mois et sa fourchette |
| Tableau des promotions | Campagnes déjà comprises dans la prévision |

**Simuler.** Deux essais possibles, en bas de page :

- *Hypothèses par mois.* 1,00 ne change rien ; 1,05 ajoute 5 %. On règle le prix, les articles par ticket, les
  tickets et l'inflation.
- *Campagne.* On choisit un type, des dates et des familles. L'outil propose une hausse, que l'on peut corriger.

Une ligne orange rappelle alors la prévision d'origine. « Mise en avant » et « cadeau » n'ont été joués qu'en
décembre : la hausse proposée est trop forte, il faut la baisser.

## Zoom produit

![Zoom produit](captures/produit.png)

La courbe verte est le réel, la courbe foncée la prévision. Les bandes claires sont les promotions. La prévision
est plus lisse que le réel : elle donne une moyenne attendue, pas le hasard de chaque jour.

- **Jours sans vente** : part des journées à zéro, par magasin.
- **Ruptures de stock** : une « journée-magasin » est un magasin en rupture pendant une journée.

## Comment finira l'année ?

![Atterrissage](captures/atterrissage.png)

L'**atterrissage** est le réalisé plus le prévu. Les barres vertes sont acquises. Les barres violettes sont
prévues. Les tirets orange donnent le même mois de l'an dernier.

## Besoin en personnel

![Personnel](captures/etp.png)

Un **ETP** (équivalent temps plein) est une personne à temps complet. Les quatre réglages du haut sont des
hypothèses à valider avec le métier. Le canal Online n'apparaît pas : il n'a pas de vendeurs en magasin.

## Écarts prévu / réel

![Écarts](captures/ecarts.png)

- **Prix** : a-t-on vendu plus cher ou moins cher que prévu ?
- **Volume** : a-t-on vendu plus ou moins d'articles ?
- **Mix** : a-t-on vendu davantage de produits chers ou bon marché ?

Les trois s'additionnent exactement. L'effet prix est nul ici, car les prix futurs sont connus dans ces données.

## Peut-on s'y fier ?

![Fiabilité](captures/confiance.png)

La page montre les tests sur le passé, à 28 jours puis à 6 mois. Un écart proche de zéro est bon. Un écart positif
veut dire que l'on a prévu trop haut.

## Ce qui pilote la prévision

![Poids des informations](captures/explain.png)

Plus la barre est longue, plus le modèle s'appuie sur l'information. Cela ne dit pas ce qui « cause » les ventes.
