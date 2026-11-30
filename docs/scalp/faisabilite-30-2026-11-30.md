# Faisabilité du moteur à 30 € : les deux témoins rejoués ordre par ordre (30 novembre 2026)

Ordre du propriétaire du 30 novembre, point 4 : « Résoudre la faisabilité du moteur à 30 € avec tous les coûts et contraintes de lots. »

Cette étude est **une mesure, pas une hypothèse**. Les règles des témoins ne changent pas, aucun paramètre n'est réglé, et rien n'est retenu d'après le résultat. Simulation exclusivement.

## Verdict

**Le moteur, tel qu'il est publié, n'est pas exécutable correctement à 30 €.**
- **R2 rapide (#137), témoin principal : aucune position possible.** À 30 €, son plafond de 30 % par position vaut 9,94 USDC, sous le plancher de 10 de son propre pupitre. Il n'ouvre donc aucune position et reste en dollars : −5 % en euros du seul fait du change. Il lui faut environ 50 € pour passer la moitié de ses transactions et 100 € pour presque toutes.
- **R2 annuel (#145), témoin secondaire : la moitié de son rendement perdue.** Le plancher du projet de 10 € par achat bloque 59 % de ses achats. Son rendement tombe de +0,409 % à **+0,217 % par semaine**, avec 25,8 % de drawdown. Le minimum de la plateforme seul (5 USDT) ne coûte que 0,025 point.
- **Le palier reste hors d'atteinte.** Le meilleur scénario exécutable à 30 € fait +0,384 % par semaine, avec 23 % de drawdown.

## 1. Méthode

**Compte unique de 30 €**, converti en dollars au change EURUSDT de la veille (archives Binance, déjà utilisées par `sentinelle/costs/plan.py`). Les conversions d'entrée et de sortie coûtent 0,1 % chacune, et les valeurs sont publiées en euros.

**R2 rapide.**
- Le pupitre publié (`desk.run`, profil prudent, règles SUIVEUSE, filtre des meneuses) est rejoué tel quel, du 2 septembre 2024 au 31 août 2026.
- Les capitaux de 50, 100 et 1 000 € sont rejoués à titre descriptif.

**R2 annuel.** Les réglages choisis chaque année par la sélection publiée (`recherche.survie`, univers à la date, R2, fenêtre « toutes ») sont rejoués jour par jour, ordre par ordre.
- **Entrées, sorties et stops.** La logique est celle de `core.run`. Sans contrainte, le compte reproduit `core.run` au centime près (test).
- **Changement de réglage au 1er janvier.** Tout est vendu, puis le nouveau réglage repart de zéro (4 changements).
- **Frein de 15 %.** La moitié de chaque position est vendue, puis rachetée à la fin du frein (16 freins). Le déclenchement suit la règle publiée, et le frein reconstitué est contrôlé contre la série publiée au 1e-12 près.
- **Poche de fonds (années à 50 % de crypto).** Elle est soit fractionnable (S0 à S2), soit inexécutable et laissée en liquidités (S3).

| Scénario | Contraintes |
|---|---|
| S0 | aucune (quantités continues) |
| S1 | minimum, pas et quantité minimale Binance des ordres au marché (relevé du 24 novembre 2026, `faisabilite-petit-capital-v1.json`) ; frais pris sur l'actif reçu ; reliquats |
| S2 | S1 + plancher du projet de 10 € par achat (#215) |
| S3 | S2 + fonds inexécutables |

**Procédure.**
- Préenregistrement `afe1324` (F1 à F7), puis v1.1 `ef36bba` (G1 à G6). Chaque version a donné un seul calcul complet.
- **Deux incidents sont déclarés** dans `trials.jsonl` :
  - un premier lancement s'est arrêté avant tout résultat, faute de change avant la cotation d'EURUSDT en janvier 2020 ;
  - le premier calcul de la v1.1 a produit des valorisations NaN (un reliquat sans cours). Ses ordres avaient été vus ; ils sont publiés dans la ligne d'incident.

**Défaut de la v1.0, déclaré après le calcul.** Un reliquat invendable (une position sortie sous le minimum de 5 USDT) n'était jamais revendu, même redevenu vendable. Il était exclu de la valeur jusqu'au rachat du même actif.
- En S1, cela gelait l'essentiel du compte en 2020 : drawdown de 64 %.
- Des reliquats de BTC achetés en 2020 étaient ensuite revalorisés jusqu'à 54 € : capital final de 227 €.
- **Correction de la v1.1** : un reliquat est revendu dès qu'il respecte le pas et le minimum, et seuls les reliquats vendables comptent dans la valeur.
- La v1.0 est rejouable (`--version 1.0`) et archivée. S0, S2, S3 et R2 rapide sont identiques dans les deux versions.

## 2. R2 rapide (#137) : il ne trade pas à 30 €

| Capital | Transactions (437 à 1 000 €) | Refus « capital insuffisant » | Semaine géométrique en euros | Drawdown en euros | Capital final |
|---|---|---|---|---|---|
| **30 €** (33,12 USDC) | **0** | 652 | −0,049 % | 5,1 % | 28,48 € |
| 50 € | 230 | 326 | −0,027 % | 16,5 % | 48,59 € |
| 100 € | 434 | 8 | +0,087 % | 15,7 % | 109,68 € |
| 1 000 € | 437 | 0 | +0,078 % | 15,9 % | 1 086,30 € |

- **Le plafond de 30 % par position** vaut 9,94 USDC à 30 €. Le pupitre refuse tout ordre sous 10. Le plafond atteint 10 USDC à partir de 30.19 € (33,33 USDC) : le compte de 30 € est juste sous ce seuil. Au-delà, l'ordre dimensionné au risque (0,5 % du capital divisé par la distance au stop) reste souvent sous 10 : 230 transactions sur 437 à 50 €.
- **Le change pèse autant que la stratégie.** Publié en dollars, R2 rapide fait +0,129 % par semaine avec 8,9 % de drawdown. En euros, à 1 000 €, il fait +0,078 % avec **15,9 %** de drawdown, parce que le dollar a perdu sur l'euro pendant la fenêtre.

## 3. R2 annuel (#145) : la moitié des achats bloqués par le plancher de 10 €

Réglages publiés, rejoués tels quels :

| Année | Réglage |
|---|---|
| 2020 | élan 28 j, 2 places, volatilité 0,3, crypto 100 % |
| 2021 | élan 7 j, 1 place, tendance 50, volatilité 0,3, crypto 50 % |
| 2022-2023 | élan 7 j, 2 places, tendance 100, volatilité 0,3, crypto 100 %, frein 15 % |
| 2024 | élan 14 j, 1 place, tendance 50, volatilité 0,5, crypto 50 %, frein 15 % |
| 2025-2026 | élan 7 j, 3 places, tendance 50, volatilité 0,3, crypto 100 %, frein 15 % |

**Résultats à 30 €, du 1er janvier 2020 au 31 août 2026 (360 semaines) :**

| | Semaine géométrique | Écart au palier | Drawdown | Capital final | Achats exécutés | Refus sous 5 USDT | Refus sous 10 € | Frais | Reliquats (fin / max) |
|---|---|---|---|---|---|---|---|---|---|
| Courbe publiée (multipliée) | +0,424 % | −1,08 pt | 21,3 % | 137,56 € | — | — | — | — | — |
| S0 sans contrainte | +0,409 % | −1,09 pt | 24,0 % | 130,63 € | 371 | 0 | 0 | 12,38 € | 0 |
| S1 règles de la plateforme | +0,384 % | −1,12 pt | 23,4 % | 119,27 € | 346 | 133 | — | 11,18 € | 2,05 / 8,11 € |
| **S2 + plancher de 10 €** | **+0,217 %** | **−1,28 pt** | **25,8 %** | **65,40 €** | **153** | 395 | 859 | 5,08 € | 1,26 / 2,57 € |
| S3 + fonds inexécutables | +0,155 % | −1,34 pt | 25,6 % | 52,38 € | 116 | 468 | 959 | 3,65 € | 0,83 / 1,78 € |
| S2 à coûts doublés | +0,209 % | −1,29 pt | 26,2 % | 63,57 € | — | — | — | — | — |
| CASH | 0 % | −1,50 pt | 0 % | 30 € | 0 | — | — | 0 | — |

**Décomposition de l'écart à la courbe publiée.**
- **Convention du rejeu ordre par ordre** (S0 sans change contre la courbe publiée) : +0,405 % contre +0,424 %, soit −0,019 point.
- **Change** (S0 en euros contre S0 sans change) : +0,004 point, mais **+2,4 points de drawdown**.
- **Minimum de la plateforme** (S1 contre S0) : −0,025 point, avec 15 ventes impossibles et 8 € de reliquats au plus.
- **Plancher du projet** (S2 contre S1) : **−0,167 point**. C'est la contrainte décisive.
- **Fonds inexécutables** (S3 contre S2) : −0,062 point.

**Pourquoi.** Avec 2 ou 3 places et un ciblage de volatilité à 0,3, un achat de R2 annuel vaut 3 à 8 € à 30 € de capital. Le frein le divise encore par deux.

**Le plancher cesse de compter vers 100 €** (scénario S2) :

| Capital | Semaine géométrique | Drawdown | Achats exécutés (sur 371) |
|---|---|---|---|
| 30 € | +0,217 % | 25,8 % | 153 |
| 50 € | +0,353 % | 22,2 % | 302 |
| 100 € | +0,414 % | 24,0 % | 365 |
| 1 000 € | +0,409 % | 24,0 % | 371 |

## 4. Jugement des attentes déclarées avant calcul

**v1.0 (F1 à F7).**
- F1, F2, F3, F5, F6 et F7 sont confirmées.
- **F4 est infirmée** : S1 ne perdait que 16 % des achats, alors que 25 % étaient attendus. Ce chiffre était de toute façon entaché du défaut des reliquats.

**v1.1 (G1 à G6) : toutes confirmées.**
- Le drawdown de S1 passe sous 40 % (23,4 %) et son capital final sous 226,70 € (119,27 €).
- S0 et R2 rapide sont identiques au bit près.
- S2 exécute 41 % des achats de S0.
- Aucun scénario n'atteint le palier avec un drawdown d'au plus 10 %.

## 5. Ce qui rendrait le moteur faisable à 30 €

Aucune de ces options n'est appliquée. Chacune change une règle du projet ou des témoins : elle relève de votre décision, puis d'une évaluation séparée et préenregistrée.

1. **Plancher par achat ramené au minimum de la plateforme (5 USDT)** pour R2 annuel.
   - Effet mesuré à 30 € : +0,384 % par semaine au lieu de +0,217 %, avec un drawdown inchangé (23,4 %).
   - Coût : des reliquats d'au plus 8 € et 15 ventes impossibles.
   - C'est une règle du projet (#215) : votre décision.
2. **Capital d'au moins 100 €.** À ce niveau, R2 annuel et R2 rapide s'exécutent presque entièrement. Cela ne change pas l'objectif de 30 €, mais situe le seuil.
3. **Moins de positions simultanées à 30 €** (une seule place). Chaque ordre dépasserait alors 10 €. C'est une variante des règles à évaluer séparément, sans la choisir sur cet historique.
4. **Paires en euros** (BTCEUR, ETHEUR…) pour supprimer le risque de change. En euros, le drawdown de R2 rapide double (15,9 % contre 8,9 %), et celui de R2 annuel prend 2,4 points. C'est une variante d'exécution, à mesurer avec les spreads des paires en euros.

**Ce que cela ne change pas.** Même exécutable, aucun témoin n'approche +1,50 % par semaine. La faisabilité est une condition nécessaire, pas une source de rendement.

## 6. Limites déclarées

- **Règles de marché.** Ce sont celles du relevé du 24 novembre 2026 : il n'existe aucun historique public des filtres.
- **Paires USDC de R2 rapide.** Elles reprennent les règles de la paire USDT de même base.
- **Change.** USDC et USDT sont tenus à parité, et EURUSDT tient lieu d'EUR/USD. Avant la cotation d'EURUSDT, au début de janvier 2020, c'est la première clôture publiée qui sert.
- **Petits soldes.** La conversion des petits soldes en BNB proposée par la plateforme n'est pas modélisée. Les reliquats sous le minimum sont donc une borne prudente.
- **Points de marque.** R2 rapide ne marque ses positions qu'aux sorties. R2 annuel n'a qu'une marque par jour.
- **Rééquilibrage.** La poche de fonds n'est rééquilibrée qu'aux changements de réglage. Les deux années à 50 % commencent toutes deux par un changement : 0 rééquilibrage manquant.
- **Période réservée.** Elle (1er septembre → 22 novembre 2026) n'est pas lue.

## Reproduction (Windows 11, Python 3.12)

```powershell
python -m pytest tests/test_scalp_faisabilite_30.py -q
python -m sentinelle.scalp.faisabilite_30 --cache data/scalp-cache --rapide-cache data/scalp-cache --out $env:TEMP\faisabilite-30.json --trials ""
```

**Seconde commande.** Elle recalcule la sélection publiée de R2 annuel (environ 8 minutes), lit les archives EURUSDT (en les téléchargeant si besoin) et rejoue les deux témoins. Elle affiche ensuite les scénarios et les capitaux. Avec `--version 1.0`, elle rejoue la v1.0, y compris son défaut des reliquats.
