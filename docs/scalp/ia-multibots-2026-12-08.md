# IA — plusieurs bots équilibrés en risque contre un bot unique (mesure préenregistrée, 8 décembre 2026)

Statut : simulation exclusive. Aucune adoption. Le modèle par défaut, la taille des positions et la liste des cryptos
de `config.py` sont inchangés.

Consigne du propriétaire (8 décembre 2026) : « Fais le mieux », avec un entretien filmé d'un concepteur de bots de
trading. Ce qu'il en ressort :
- aucun bot ne garantit une performance quotidienne ;
- un seul bot ne suffit pas : il en faut plusieurs, chacun adapté à un type de marché (baissier, volatil, calme,
  cassure, contrarien, tendance), avec des risques équilibrés ;
- gagner 10 à 15 % par an place parmi les 10 % des meilleurs traders.

## 1. La question

#234 a montré que le verrou de l'objectif est le **drawdown**. Avec des positions d'un tiers du capital, l'IA actuelle
fait +0,25 % par semaine, mais le portefeuille perd jusqu'à 54 % depuis son plus haut.

Cette mesure teste l'idée de l'entretien, appliquée aux transactions de l'IA actuelle. On répartit les transactions en
cinq bots, un par stratégie, et chaque position risque 1 % du capital. Le rapport rendement / drawdown s'améliore-t-il
nettement par rapport au bot unique actuel ?

## 2. Protocole (préenregistré avant le calcul)

Les références sont dans `research/scalp-v1/trials.jsonl`, moteur `ia-multibots-v1` :
- code : `1d7cc62` (#235) ;
- préenregistrement : `1e3dd00` ;
- calcul unique en 14 secondes, sans incident, concordance exacte avec #232 et #234 (781 transactions, +94,43 R).

**Bras.** Tous les bras partent des mêmes transactions de l'IA actuelle : 8 cryptos, 4 h, 12 périodes de contrôle de
6 mois, de septembre 2020 à août 2026.

| Bras | Positions | Mise |
|---|---|---|
| A0 : bot unique actuel | 3 au plus | 1/3 du capital |
| A1 : bot unique équilibré en risque | 3 au plus | 1 % du capital ÷ distance relative au stop |
| **A2 : cinq bots équilibrés en risque** (jugé) | 1 par stratégie, 5 au plus | 1 % du capital ÷ distance relative au stop |

A1 sépare l'effet de l'équilibrage du risque de celui de la séparation en bots. Il est publié, mais n'entre pas dans la
décision.

**Portefeuille.**
- Le capital initial vaut 1, sans plancher.
- Quand plusieurs décisions tombent en même temps, la meilleure espérance passe d'abord.
- Le portefeuille n'engage jamais plus que le capital réalisé.
- Gain d'une position = mise × R × distance relative au stop. Frais et glissement sont déjà dans R.
- Le drawdown est mesuré sur le capital réalisé, en comptant ensemble les sorties simultanées.

**Mesures.**
- Rendements annuel et hebdomadaire géométriques, de septembre 2020 à septembre 2026.
- Drawdown maximal.
- **Ratio de Calmar** = rendement annuel ÷ drawdown maximal.
- Mise médiane, et capital minimal pour que la mise médiane atteigne 10 €.

**Repères (hors décision).** Ce sont des ratios de Calmar :
- objectif : +1,50 % par semaine, soit +117 % par an, avec 10 % de drawdown, d'où un Calmar d'environ **11,7** ;
- bon professionnel selon l'entretien : 10 à 15 % par an avec 10 % de drawdown, d'où un Calmar de **1 à 1,5**.

**Règle de décision.** « Plusieurs bots favorables » seulement si les deux critères sont remplis :
- M1 : Calmar de A2 ≥ 1,25 × Calmar de A0, avec un Calmar de A0 positif ;
- M2 : rendement annuel de A2 positif.

Sinon, la décision est « avantage de plusieurs bots non démontré ».

## 3. Résultats

| | A0 : bot unique actuel | A1 : bot unique équilibré | **A2 : cinq bots équilibrés** |
|---|---|---|---|
| Transactions | 570 | 568 | 345 |
| Capital final (pour 1) | 1,95 | 1,62 | 1,37 |
| Rendement par semaine | +0,214 % | +0,155 % | +0,100 % |
| Rendement par an | +11,8 % | +8,4 % | +5,4 % |
| Drawdown maximal | 54,5 % | 29,4 % | **19,3 %** |
| **Calmar** | 0,216 | **0,286** | 0,279 |
| Mise médiane | 33 % du capital | 22 % | 22 % |
| Capital minimal pour une mise médiane de 10 € | 30 € | 46 € | 45 € |

### Décision : plusieurs bots favorables, de justesse

- M1 : **oui**, de justesse. Le Calmar de A2 vaut 0,279 contre 0,216 pour A0, soit 1,29 fois plus, pour un seuil de
  1,25. Il fallait au moins 0,270.
- M2 : **oui**, +5,4 % par an.

### Lecture honnête

1. **Le gain vient de l'équilibrage du risque, pas de la séparation en bots.** Le bot unique équilibré (A1, Calmar
   0,286) fait aussi bien que les cinq bots (A2, 0,279). La séparation réduit surtout le nombre de transactions,
   de 568 à 345.
2. **Les cinq « bots » ne sont pas complémentaires.** L'IA ne prend presque que des transactions de tendance :

   | Stratégie | Transactions | Total | R par transaction |
   |---|---|---|---|
   | Cassure de tendance | 618 | +77,8 R | +0,126 |
   | Suivi de tendance | 105 | +6,2 R | +0,059 |
   | Momentum | 48 | +11,0 R | +0,229 |
   | Retour à la moyenne | 9 | +0,4 R | +0,049 |
   | Repli | 1 | −1,1 R | — |

   Toutes ces stratégies sont acheteuses sur des cryptos très corrélées. Aucune ne gagne en marché baissier. La
   diversification par type de marché décrite dans l'entretien supposerait de la vente à découvert, interdite par la
   loi du dépôt, ou d'autres marchés, ce qui demanderait une nouvelle source de données non autorisée.
3. **Un seul historique.** Le Calmar dépend surtout du pire épisode, et la marge sur le seuil est faible (0,279 pour
   0,270).
4. **Tous les bras restent loin des repères** : 0,22 à 0,29, contre 1 à 1,5 pour un bon professionnel et 11,7 pour
   l'objectif.

### Attentes déclarées avant le calcul

| Attente | Bilan |
|---|---|
| P1 : concordance, 781 transactions, +94,43 R | **Juste** |
| P2 : Calmar de A0 environ 0,21 | **Juste** (0,216) |
| P3 : Calmar de A1 entre 0,15 et 0,35 | **Juste** (0,286) |
| P4 : A2 a moins de transactions, le suivi de tendance domine, Calmar entre 0,1 et 0,4, « non démontré » plus probable (environ 65 %) | **En partie fausse** : moins de transactions (345) et Calmar dans l'intervalle (0,279), mais c'est la cassure de tendance qui domine, et la décision est favorable |
| P5 : aucun bras n'atteint un Calmar de 1 | **Juste** |

## 4. Écart à l'objectif et contraintes pratiques

**Taille de risque pour 10 % de drawdown.** Ce calcul est descriptif, fait après le jugement et hors décision. Il
utilise la même fonction `simulate`, en changeant seulement le risque par position.

| Bras | Risque par position | Rendement par semaine | Rendement par an | Drawdown | Calmar | Capital minimal (mise médiane 10 €) |
|---|---|---|---|---|---|---|
| A1 | 1 % | +0,155 % | +8,4 % | 29,4 % | 0,29 | 46 € |
| A1 | 0,33 % | +0,068 % | +3,6 % | 10,7 % | 0,34 | 136 € |
| A2 | 1 % | +0,100 % | +5,4 % | 19,3 % | 0,28 | 45 € |
| A2 | 0,5 % | +0,053 % | +2,8 % | 10,4 % | 0,27 | 89 € |

Pour respecter la limite de 10 % de drawdown, l'IA actuelle, même équilibrée en risque, ferait environ +3 % par an,
soit +0,05 à +0,07 % par semaine. C'est **22 à 28 fois moins que l'objectif**, et il faudrait 90 à 140 € de capital pour
que les mises atteignent le plancher de 10 €.

**Ce que l'entretien confirme.**
- En rendement brut, l'IA actuelle (+11,8 % par an) se situe dans la fourchette « 10 % des meilleurs », mais avec 5 fois
  trop de drawdown.
- L'objectif de +1,50 % par semaine correspond à +117 % par an, soit **8 à 12 fois le rendement d'un très bon trader**,
  avec un drawdown aussi faible. Aucune mesure de ce dépôt n'en approche.

**Contraintes pratiques.**
- **30 € ne suffisent pas pour équilibrer le risque.** À 1 % de risque, la mise médiane vaut 22 % du capital, soit 6,60 €,
  sous le plancher de 10 €. Il faut au moins 45 € environ, et 90 à 140 € pour 10 % de drawdown.
- **Pas d'observation prospective propre de l'IA avant août 2027 environ.** Les variables de l'IA demandent 200 jours
  plus 300 barres de 4 h d'historique. Tant que la période réservée (1er septembre → 22 novembre 2026) reste interdite de
  lecture, la première décision dont l'historique l'évite tombe vers août 2027. Lever cette interdiction après la clôture
  de la confirmation prospective (PR #55) relève de la décision du propriétaire.

**Décisions qui reviennent au propriétaire.** Cette mesure n'en tranche aucune :
- réviser l'objectif vers un repère réaliste, par exemple un Calmar d'au moins 1, soit 10 % par an avec 10 % de drawdown ;
- adopter la mise équilibrée en risque, seulement avec un capital suffisant ;
- la dernière place d'hypothèse (SM1, données Dune) ;
- la levée de la période réservée.

## 5. Vérification sous Windows 11

```powershell
.venv\Scripts\python -m pytest -q tests/test_ai_multibots.py
.venv\Scripts\python -c "import json; d=json.load(open('research/scalp-v1/ia-multibots-v1.json',encoding='utf-8')); print(d['jugement']); [print(k, v['transactions'], round(v['rendement_annuel']*100,1), round(v['drawdown_max']*100,1), round(v['calmar'],3)) for k,v in d['bras'].items()]"
```

Relancer le calcul (moins d'une minute avec le cache ; un peu plus avec le téléchargement) :

```powershell
.venv\Scripts\python -m sentinelle.ai.multibots --cache data\binance-4h --out $env:TEMP\ia-multibots-v1.json --trials ""
```
