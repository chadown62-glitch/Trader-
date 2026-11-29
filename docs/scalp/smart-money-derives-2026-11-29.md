# H1 — Smart Money des dérivés : les meilleurs traders contre la foule (29 novembre 2026)

Cadre : ordre de reprise du propriétaire du 29 novembre 2026.
- **Premier palier :** +1,50 % géométrique net par semaine sur 30 € fictifs, sur le capital total réserve comprise, avec un drawdown visé de 10 %.
- **Budget de recherche :** deux hypothèses nouvelles au plus, chacune avec une spécification unique et préenregistrée. H1 est la première.
- **Témoins :** R2 rapide (#137, principal), R2 annuel (#145, secondaire) et CASH.

Simulation exclusivement ; aucune promotion.

## Verdict

**Le signal est détectable, mais instable et sans apport.**
- La règle préenregistrée le déclare « avantage établi » : T1 a une p de Holm de 0,036.
- Pourtant, l'intervalle de confiance contient zéro, l'écart est négatif depuis 2025, et l'avance sur le BTC vient surtout d'un trou de données en 2022.
- Le drawdown atteint 42 %, et l'ajout à R2 rapide dégrade le portefeuille.

**H1 n'est pas candidate.**

## 1. Hypothèse, mécanisme et causalité

**Information nouvelle.** Les archives publiques `metrics` des perpétuels BTCUSDT (data.binance.vision) publient deux rapports toutes les 5 minutes. Le registre ne les avait jamais utilisés : C028 n'avait lu que l'open interest.
- Le rapport long/short des **positions** des meilleurs traders, c'est-à-dire les 20 % de comptes à la plus forte marge.
- Le rapport long/short des **comptes** de tous les traders, c'est-à-dire la foule.

**Mécanisme.** La demande informée (Kyle, 1985). Les gros comptes sont mieux informés ou mieux capitalisés. Quand leur position nette diverge de celle de la foule, l'information se diffuse dans le prix, et la foule sert de contrepartie.

**Signal.** S_d = ln(rapport des meilleurs traders) − ln(rapport de la foule), pris au dernier relevé valide du jour d (23 h 55 UTC).

**Spécification unique.**
- Tout le capital va au comptant BTCUSDT, de l'ouverture du jour h à celle de h + 1, si S_{h−1} ≥ quantile 2/3 des S antérieurs (au moins 365 valeurs). Sinon, liquidités.
- Un relevé manquant met la stratégie en liquidités.
- Coûts : 0,125 % par côté, et 0,25 % en stress.

**Causalité.**
- Le relevé de 23 h 55 est connu avant l'ouverture du lendemain.
- Le seuil n'utilise que les jours antérieurs.
- Un test vérifie que bouleverser l'avenir ne change aucune décision passée.

**Données.** Archives déjà en cache, sans aucun téléchargement.
- `metrics` : 2 189 jours, sha256 `fe3d8d83…`.
- BTC journalier : jusqu'au 31 août 2026, sha256 `a75b15fd…`, aucun jour manquant.
- La période réservée n'est pas lue.

**Préenregistrement.** Commit `6450853` (18 h 21 min 29 s UTC), code `da6e85c`. Un seul calcul, de 18 h 21 à 18 h 29 UTC, sous Python 3.13.18 et pandas 3.1.1.

## 2. Témoins

| Témoin | Reproduction |
|---|---|
| R2 rapide (#137, variante suiveuse) | Rejoué par le code publié : +14,442 %, drawdown 8,937 %, 437 transactions, **identique au bit près** |
| R2 annuel (#145, recherche-v1b) | Recalculé dans le même lancement : **concordant** à 0,00002 point près |
| CASH | 0 % |

## 3. Tableau de résultats

| | **H1** (sept. 2021 → août 2026) | H1 à coûts doublés | BTC conservé | CASH | R2 annuel (même fenêtre) | R2 rapide (sept. 2024 → août 2026) | H1 seul (même fenêtre) | R2 rapide + H1 (15 € + 15 €) |
|---|---|---|---|---|---|---|---|---|
| Rendement géométrique net par semaine | **+0,457 %** | +0,357 % | +0,177 % | 0 % | +0,314 % | +0,129 % | +0,044 % | +0,087 % |
| Écart au palier de +1,50 % | **−1,04 point** | −1,14 point | −1,32 point | −1,50 point | −1,19 point | −1,37 point | −1,46 point | −1,41 point |
| Drawdown | **41,8 %** | 47,3 % | 76,6 % | 0 % | 21,3 % | 8,9 % | 40,9 % | 21,1 % aux lundis ; **23,6 %** sur toute la courbe (v1.1) |
| Capital final (30 €) | 98,95 € | 76,26 € | 47,63 € | 30 € | 68,07 € | 34,33 € | 31,41 € | 32,87 € |
| Transactions | 208 ordres (42 % du temps investi) | 208 | 2 | 0 | — | 437 | — | — |
| Coûts payés | 22,44 € | 38,62 € | — | 0 | — | — | — | — |

**Incertitude.** Le test procède par décalages circulaires du signal, de 30 à n − 30 jours, ce qui conserve la structure temporelle des deux séries.

| Test | Statistique | p | p de Holm |
|---|---|---|---|
| T1 : rendement du BTC les jours signalés moins les autres (signal défini, 1 509 jours) | +0,224 point par jour (+0,218 % contre −0,006 %) | 0,036 (51 décalages sur 1 450) | **0,036** |
| T2 : rendement net de la stratégie contre les signaux décalés | — | 0,011 (18 sur 1 765) | **0,022** |
| Intervalle à 95 % de T1, par blocs mobiles de 20 jours | [−0,027 ; +0,495] point | — | **contient 0** |

**Contribution marginale.**
- **Avec R2 rapide (témoin principal) :** −0,04 point par semaine et +12,1 points de drawdown aux lundis, **+14,6 points sur toute la courbe** (v1.1), pour une corrélation de 0,39. C'est **défavorable**.
- **Avec R2 annuel :** +0,08 point par semaine mais +10,9 points de drawdown, pour une corrélation de 0,53. C'est défavorable aussi, car le drawdown augmente.

**Faisabilité à 30 €.**
- Il n'y a qu'un ordre au comptant BTCUSDT par changement de position. L'ordre minimal de Binance est de 5 USDT, et le pas de quantité vaut environ 1 USD : un reliquat de quelques centimes est possible.
- **R2 rapide lui-même** dimensionne ses positions à 0,5 % de risque. À 15 €, ses ordres tombent sous le minimum : la combinaison à 30 € est un montage comptable, non exécutable tel quel.

## 4. Jugement des attentes (préenregistrées)

- **P1 infirmée.** T1 est significatif après Holm (0,036), mais son intervalle par blocs contient 0.
- **P2 confirmée.** Le drawdown atteint 41,8 %.
- **P3 infirmée.** H1 dépasse le BTC conservé (+0,457 % contre +0,177 %). Voir l'avertissement ci-dessous.
- **P4 confirmée.** L'apport à R2 rapide est défavorable.
- **P5 confirmée.** La corrélation avec R2 rapide vaut 0,39.
- **P6 confirmée.** Rien n'atteint +1,50 % par semaine.

**Règle préenregistrée : « avantage établi » (oui), « candidate » (non).**

## 5. Descriptif non préenregistré, décidé après lecture du résultat

Ces calculs ne changent ni la règle ni le verdict, mais ils en changent la lecture.

| Année | Écart T1 (point par jour) | H1 | BTC |
|---|---|---|---|
| 2021 (4 mois) | +0,79 | +13,7 % | −5,3 % |
| 2022 (50 jours avec un signal défini) | +0,81 | −3,0 % | −64,2 % |
| 2023 | +0,42 | +132,7 % | +155,6 % |
| 2024 | +0,19 | +74,3 % | +121,3 % |
| 2025 | **−0,17** | −20,4 % | −6,3 % |
| 2026 (8 mois) | **−0,04** | −7,3 % | −11,4 % |

- **L'écart s'affaiblit chaque année et devient négatif depuis 2025.** Le signal ne tient pas sur la période récente.
- **L'avance sur le BTC vient surtout d'un trou de données.**
  - 315 jours n'ont pas de relevé, dont 314 en 2022 (trous de 25 à 101 jours dans les archives).
  - Ces jours-là, la règle est en liquidités, alors que le BTC perd 48,8 %.
  - **Hors de ces jours, H1 fait +0,557 % par semaine et le BTC conservé +0,528 %.** L'avance du signal se réduit à 0,03 point.

## 6. Ce que cela apprend, et la suite

1. **Le positionnement des meilleurs traders contre la foule contient une information détectable en 2021-2024.** Elle a disparu depuis 2025, et elle ne paie pas son risque : avec 42 % de drawdown, elle ne complète pas R2 rapide.
2. **Le budget de recherche compte encore une hypothèse sur deux.** La seconde doit porter sur une information nouvelle : flux de capitaux, microstructure ou Smart Money sur Solana, ce dernier si Dune est autorisé. Elle ne doit pas répéter H1, X5 ni les essais rejetés du registre.
3. **Blocages véritables.**
   - Pas d'historique Solana signé sans Dune.
   - La période réservée est protégée.
   - Aucune donnée de carnet historique fiable n'existe pour la microstructure (C042).

## 7. Version 1.1 : les poches sur toute la courbe

**Défaut.** La v1.0 comparait les deux poches aux seuls lundis (R2 rapide) ou aux seuls jours (R2 annuel). GPT Work a relevé ce même défaut sur #218 (revue `6104282764`) : un creux entre deux marques n'est pas vu. Une courbe 30 → 18 € le mercredi → 30 € avant le lundi donne 0 % de drawdown aux lundis, contre 40 % sur le chemin. Ce contre-exemple est codé en test ici aussi. Une valeur non finie n'était ni comptée ni bloquante.

**Correction, avant toute revue de cette PR.**
- Les statistiques des poches portent sur l'union des instants observés des deux courbes, bornes comprises.
- Une valeur manquante rend la comparaison indéterminée.
- Le marquage au pas de la v1.0 et le drawdown de fin de semaine sont publiés à part.
- Le signal, les tests et le portefeuille H1 sont inchangés.
- **Procédure.** Code `8e276c5`, préenregistrement `aecbf48` (19 h 34 min 37 s UTC), un seul calcul. La v1.0 est archivée intégralement.

| Drawdown | Marquage v1.0 | Toute la courbe (v1.1) | Fin de semaine |
|---|---|---|---|
| R2 rapide seul | 8,94 % (lundis) | 8,94 % | 8,94 % |
| R2 rapide + H1 (15 € + 15 €) | 21,06 % (lundis) | **23,58 %** (1 567 instants) | 21,06 % |
| R2 annuel seul | 21,27 % (jours) | 21,27 % | 19,61 % |
| R2 annuel + H1 (15 € + 15 €) | 32,13 % (jours) | 32,13 % (2 595 instants) | 30,72 % |

- **Valeurs manquantes : 0.** Les deux comparaisons sont déterminées.
- Face à R2 rapide, l'apport de H1 est de −0,04 point par semaine et de **+14,6 points de drawdown** sur toute la courbe. Face à R2 annuel, il est de +0,08 point et +10,9 points.
- **Attentes S1 à S4 confirmées.** Le verdict est inchangé : aucune candidate.

## Reproduction (Windows 11, Python 3.12)

```powershell
python -m pytest tests/test_scalp_smart_money_derives.py -q
python -m sentinelle.scalp.smart_money_derives --metrics-cache data/scalp-cache --cache data/scalp-cache --rapide-cache data/scalp-cache --out $env:TEMP\h1.json --trials ""
```

La seconde commande lit les archives `metrics` et les cours journaliers du BTC, en les téléchargeant si besoin. Elle rejoue R2 rapide et recalcule R2 annuel (environ 8 minutes), puis affiche les tests, le portefeuille de 30 € et les combinaisons.
