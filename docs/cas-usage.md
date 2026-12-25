# Le cas d'usage

> Enseigne fictive, données entièrement synthétiques.

## La situation

Une enseigne d'animalerie a 12 magasins et un site internet. Elle suit 60 produits dans 8 familles.
Chaque mois, quatre questions reviennent :

1. Combien chaque magasin va-t-il vendre ?
2. Où finira l'année ?
3. Combien de vendeurs faut-il prévoir ?
4. Quand le réel s'écarte du prévu, pourquoi ?

Sans outil commun, chacun a son tableur. Les chiffres ne se recoupent pas, et personne ne mesure l'erreur.

## Qui s'en sert

| Utilisateur | Ce qu'il cherche | Page |
|---|---|---|
| Direction | L'atterrissage de l'année | Comment finira l'année ? |
| Contrôle de gestion | Les écarts et leurs causes | Écarts prévu / réel |
| Commerce | L'effet d'une promotion | Combien va-t-on vendre ? |
| Responsable de magasin | L'effectif par heure | Besoin en personnel |
| Approvisionnement | Un produit dans un magasin | Zoom produit |

L'outil n'a pas de comptes ni de droits d'accès : chacun voit tout.

## Ce qui rend le retail difficile

- **Le détail est très fin.** À la maille magasin × produit × jour, 46 % des lignes sont à zéro.
- **Une vente n'est pas une demande.** En rupture de stock, on vend peu parce que le rayon est vide. Ces
  journées (1,1 % des lignes) comptent donc moins dans l'apprentissage.
- **Les promotions déforment tout.** Six types existent ici : remise, seuil d'achat, cadeau, mise en avant,
  influenceurs, ouverture de magasin. Elles n'ont pas le même effet.
- **Le chiffre d'affaires se décompose.** Prix moyen × articles par ticket = panier moyen. Panier moyen ×
  nombre de tickets = chiffre d'affaires. Ici, le panier moyen prévu est de 39,36 €.
- **L'effectif ne suit pas seulement les ventes.** Il faut un minimum de personnes, même aux heures creuses.
- **Les magasins ne vivent pas la même histoire.** Le site internet croît, un magasin recule.

## Ce qui n'est pas fait

- Pas de commande automatique ni de calcul de stock.
- Pas de planning nominatif : l'outil donne un besoin en heures et en ETP (équivalent temps plein).
- Pas de coût salarial ni de marge.
- Pas de connexion à une caisse ou à un logiciel de gestion.

## Avec de vraies données

Il faudrait, par ordre d'importance :

1. L'historique des ventes par magasin, produit et jour, sur deux ans au moins.
2. Le calendrier des promotions, passées et prévues.
3. Les ruptures de stock.
4. Les horaires et le nombre de tickets.

La première étape serait de refaire les tests sur le passé. Si la méthode ne bat pas une règle simple, il
ne faut pas la déployer.
