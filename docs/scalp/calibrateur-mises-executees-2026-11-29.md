# Calibrateur memecoin : les lots valorisés à la mise réellement engagée (29 novembre 2026)

Ordre de reprise du propriétaire du 29 novembre, point 4 : « #214 : vérifier le dernier HEAD et traiter les frais fixes à la taille réellement exécutée, dans un périmètre distinct si nécessaire ».

Simulation exclusivement, sur **chemins synthétiques** : aucun chiffre de ce rapport ne prouve une rentabilité réelle. Aucun défaut n'est changé et aucune politique n'est promue.

## Verdict

**La valorisation à la mise de référence n'est pas neutre.**
- Elle surestime le capital final des portefeuilles de session, jusqu'à 43 % sur une graine.
- Elle change aussi la sélection de la calibration : le multiplicateur retenu passe de 0,25 à 0,5.

L'option « executed » corrige ce défaut sans toucher aux versions enregistrées. Son adoption comme défaut reste à décider : vérification de GPT Work, puis décision du propriétaire.

## 1. Le défaut

Le portefeuille de session (`_portfolio_session`) rejoue chaque lot une seule fois, à la mise de référence `REFERENCE_SIZE` de 1,50 USD, puis met son rendement à l'échelle de la mise réellement engagée. Les trois coûts qui dépendent de la taille sont donc ceux d'un lot de 1,50 USD :
- les frais réseau fixes ;
- l'impact sur le pool ;
- les reliquats des ventes partielles.

**Ordre de grandeur, constaté avant toute correction.** Sur les graines de calibration 11, 12 et 13, sous le contrat « slice » de #214, les mises engagées vont de 0,10 à 2 094 USD (médiane de 4,6 à 11,1 USD). Rejouer chaque lot ouvert à sa propre mise change le P&L de −528,6 USD, −28 883 USD et −70,8 USD.

## 2. La correction : `stake_accounting = "executed"`

- Elle ne s'applique qu'au portefeuille de session ; ailleurs, l'option est refusée.
- **Causale** : à son ouverture, chaque lot est rejoué seul à la mise que le portefeuille vient d'engager (`lot_paths`, même contrat de vente). La décision ne dépend que de la mise, connue à cet instant.
- Les lots partagés sont copiés : le rejeu de référence, commun aux autres variantes, n'est jamais altéré (test).
- Un lot dont le rejeu n'est pas fini est sauté et compté.
- Le défaut reste « reference » : toutes les versions enregistrées sont inchangées, et la suite du calibrateur passe sans échec.
- Libellé de version : `unrecorded-executed-stakes`.

## 3. Mesure préenregistrée

- Code `20a17ca`, préenregistrement `001ebd0` (19 h 01 min 44 s UTC), un seul calcul de 18 minutes.
- Résultats : `research/scalp-v1/calibrateur-mises-executees-v1.json`.
- Les chiffres de la section 1 étaient connus avant le préenregistrement, qui le déclare : E1 et E2 en sont informées.

### Portefeuilles de session (politique CALIBRATED, multiplicateur 1,0, contrat « slice »)

| Graine | Capital final « reference » | Capital final « executed » | Écart | Drawdown max (ref. → exéc.) | Transactions |
|---|---|---|---|---|---|
| 11 | 6 189 USD | 5 946 USD | −3,9 % | 22,3 % → 30,0 % | 463 → 463 |
| 12 | 53 648 USD | 30 671 USD | **−42,8 %** | 23,2 % → 21,5 % | 462 → 463 |
| 13 | 8 346 USD | 8 138 USD | −2,5 % | 34,8 % → 34,9 % | 461 → 461 |

Les capitaux de départ sont de 30 USD. Ces montants viennent de chemins synthétiques qui composent sur des centaines de lots : ils ne disent rien d'un marché réel.

### Calibration complète (grille et graines par défaut)

| | « reference » | « executed » |
|---|---|---|
| Politique retenue | stop −20 %, couverture 1,25 / 20 %, paliers 3-6-10, suiveur 35 % | **identique** |
| Multiplicateur retenu | 0,25 | **0,5** |
| Rendement composé médian | 227,8 | 286,1 |
| Drawdown maximal | 32,9 % | 34,7 % |
| Pire capital sous stress de rug | 0,647 | **0,595** |

## 4. Jugement des attentes déclarées avant calcul

- **E1 confirmée (informée)** : le capital final « executed » est inférieur sur chacune des trois graines.
- **E2 confirmée (informée)** : l'écart le plus grand est sur la graine 12. C'est là que la mise atteint 2 094 USD et que l'impact à la taille réelle pèse le plus.
- **E3 infirmée.**
  - La calibration ne garde pas la candidate de la référence : à politique identique, elle double le multiplicateur.
  - Le rendement composé médian de la candidate retenue augmente, au lieu de diminuer comme prévu.
  - Son drawdown et son pire capital sous stress se dégradent.
- **E4 confirmée** : le défaut et les versions enregistrées sont inchangés.
- **E5, sans attente** : la sélection est modifiée.

**Lecture.** La mise de référence fausse à la fois la valeur des portefeuilles et le choix du multiplicateur. Une cause plausible combine des frais fixes moins lourds aux mises plus grandes et un impact plus lourd aux très grandes. Elle **n'est pas isolée** : aucune décomposition n'a été calculée.

## 5. Suite proposée

1. **Vérification indépendante par GPT Work**, sur le contrat de #214 : causalité de la mise et non-altération du rejeu partagé.
2. **Décision du propriétaire** sur le défaut des futures calibrations : « reference » reproduit l'historique, « executed » mesure ce que le portefeuille paierait. Aucun basculement n'est automatique.
3. Le calibrateur reste un outil sur chemins synthétiques. Ce résultat ne rapproche ni n'éloigne du palier de +1,50 % par semaine, qui se juge sur données réelles et sur le capital total.

## Reproduction (Windows 11, Python 3.12)

```powershell
python -m pytest tests/test_memecoin_calibrator_executed_stakes.py tests/test_memecoin_calibrator_partial_sales.py -q
python -m sentinelle.dmh.memecoin_calibrator mises-executees --sans-calibration --out $env:TEMP\mises-executees.json --trials ""
```

La seconde commande rejoue les portefeuilles des trois graines en moins d'une minute (42 s mesurées). Elle donne les mêmes chiffres que la publication. Sans `--sans-calibration`, elle ajoute les deux calibrations complètes, en environ 18 minutes.
