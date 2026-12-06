# IA — stabilité des résultats : calibration « stable » (mesure préenregistrée, 6 décembre 2026)

Statut : simulation exclusive. Aucune promotion. La calibration par défaut (« platt ») est inchangée.

Demande du propriétaire (6 décembre 2026, soir) : « améliore et stabilise les résultats ».

## 1. Le problème à corriger

#227 et #228 ont montré que l'IA traduit son score en probabilité (calibration de Platt) à partir d'**une seule
période** de quelques mois. Si, sur cette période, le modèle classe les situations à l'envers, la calibration retient
une pente négative. Ensuite, elle **retourne** le modèle pour toute la suite.

## 2. La calibration « stable » (#229, option)

1. Elle s'ajuste sur **toutes** les prédictions hors échantillon disponibles avant la sélection du seuil : les plis
   de validation et la période de calibration. Elle couvre donc plusieurs régimes de marché au lieu d'un seul.
2. Elle **ne retourne jamais** le modèle. Une pente nulle ou négative signifie que le modèle ne classait pas mieux que
   le hasard, et les probabilités sont alors ramenées au taux de gain moyen.

Le modèle brut est le même dans les deux cas. Seule la conversion du score en probabilité change, et avec elle le
seuil, les transactions retenues et le verdict.

## 3. Protocole (préenregistré avant le calcul)

Les références sont dans `research/scalp-v1/trials.jsonl`, moteur `ia-stabilite-v1` :
- préenregistrement : `97d73f7` ;
- incident et correction : `173f9e1` ;
- code : `b111fb6`, puis `a552b86` (v1.1).

Deux épreuves :

- **Banc d'essai synthétique.** On cache soi-même une règle, puis on mesure quelle part l'IA en retrouve. Le banc
  compte 6 règles : simple, combinaison, courbe, signal faible, changement de règle et bruit pur. Chaque règle est
  jouée à 2 tailles (1 500 et 4 000 situations) avec 5 graines, soit 60 épreuves par variante.
- **Marché réel.** 8 cryptos USDT (BTC, ETH, BNB, ADA, XRP, LINK, DOGE, SOL), en bougies de 4 h. Les archives
  publiques Binance sont vérifiées par somme de contrôle et s'arrêtent en août 2026 : la période réservée n'est pas
  lue. On simule 12 entraînements successifs. Chacun est contrôlé sur les 6 mois suivants, sans chevauchement, de
  septembre 2020 à août 2026.

Règle de décision : le verdict est « stabilisation démontrée » seulement si les quatre conditions sont remplies.

| Condition | Exigence |
|---|---|
| C1 | Erreur de calibration (Brier) moyenne inférieure ou égale |
| C2 | Dispersion des résultats par période inférieure ou égale **et** pire période au moins aussi bonne |
| C3 | Total en R pas inférieur de plus de 0,02 R par transaction |
| C4 | Banc d'essai sans perte d'apprentissage, sans fausse découverte supplémentaire, adaptation conservée |

**Incident.** Le premier lancement s'est arrêté sans résultat. Aucune stratégie de tendance n'a émis de signal de mars
à septembre 2022 (marché baissier), et la période de contrôle correspondante était vide. Correction v1.1 : une telle
période compte 0 R pour les deux variantes. L'incident a été déclaré avant la relance unique.

## 4. Résultats

### Marché réel (12 périodes de 6 mois, septembre 2020 → août 2026)

| | Calibration actuelle | Calibration « stable » | Tous les signaux, sans IA |
|---|---|---|---|
| Erreur de calibration (Brier, plus bas = mieux) | 0,2410 | **0,2369** (meilleure sur 7 périodes sur 11) | — |
| Transactions | 781 | 695 | 1 951 |
| Total | **+94,4 R** | +80,7 R | −39,4 R |
| Par transaction | +0,121 R | +0,116 R | −0,020 R |
| Dispersion par période (écart-type) | **17,5 R** | 18,8 R | 32,3 R |
| Pire période | −18,5 R | **−17,8 R** | −60,4 R |
| Périodes positives | 7 / 12 | 7 / 12 | 6 / 12 |
| Verdicts « validé » | 3 | 1 | — |

Sur ces données réelles, aucune pente n'est négative : la calibration actuelle n'inverse jamais le modèle. La version
« stable » donne des pentes plus faibles (0,12 à 0,47, contre 0,18 à 1,13). Ses probabilités sont donc moins
tranchées et mieux calibrées, mais le tri des transactions change sans rendre les résultats plus réguliers.

### Banc d'essai synthétique

| | Actuelle | « Stable » |
|---|---|---|
| Part des règles cachées retrouvée | 0,842 | **0,868** |
| Signal faible, 1 500 situations | 0,395 (2 inversions sur 5) | **0,607** (aucune inversion) |
| Changement de règle | 0 | 0 |
| Fausses découvertes sur du bruit | 0 | 0 |
| Inversions | 6 | **0** |

Les autres règles donnent des résultats identiques entre les deux variantes.

## 5. Jugement

| Condition | Remplie ? | Détail |
|---|---|---|
| C1 | oui | −0,0042 |
| C2 | **non** | pire période meilleure, mais dispersion plus forte : 18,8 R contre 17,5 R |
| C3 | oui | +80,7 R contre un plancher de +78,8 R, de peu |
| C4 | oui | |

**Décision : stabilisation non démontrée.** La calibration actuelle reste le défaut, et la version « stable » reste
une option.

Attentes déclarées avant le calcul : deux justes (P2, P5) et trois fausses.

| Attente | Résultat | Détail |
|---|---|---|
| P1 : au moins 2 inversions sur le marché réel | fausse | aucune |
| P3 : écart de Brier inférieur à 0,003 | fausse | 0,0042 |
| P4 : écart de score inférieur ou égal à 0,02 sur le banc | fausse | +0,027 |

## 6. Ce qui stabilise vraiment les résultats aujourd'hui

C'est le **filtre de l'IA** lui-même, quelle que soit la calibration. Sur les mêmes 12 périodes :
- il garde 781 des 1 951 signaux ;
- il fait passer le total de −39,4 R à +94,4 R ;
- il divise la dispersion par près de deux (17,5 R contre 32,3 R) ;
- il ramène la pire période de −60,4 R à −18,5 R.

Ce constat est **descriptif**. Ces 8 cryptos ont servi à choisir la recette de l'IA jusqu'en février 2025. Les 3
périodes postérieures (mars 2025 → août 2026) vont dans le même sens : +29,8 R contre +13,4 R pour tous les signaux.
Elles sont cependant trop peu nombreuses pour une preuve.

## 7. Suites proposées (décision du propriétaire, revue de GPT Work)

1. Garder la calibration actuelle par défaut. La version « stable » reste disponible : elle protège contre
   l'inversion, utile surtout quand le signal est faible et l'historique court, comme sur les 14 paires USDC de #227.
2. Pour stabiliser les résultats en argent fictif, s'appuyer sur ce que le filtre de l'IA apporte déjà et le vérifier
   **en observation prospective**, après le 22 novembre 2026, plutôt que de multiplier les variantes sur le passé.
3. Ne pas relancer cette mesure avec d'autres réglages : ce serait choisir après coup.

## 8. Reproduction (Windows 11, Python 3.12)

```bat
.\.venv\Scripts\python.exe -m pytest tests\test_ai_calibration_stable.py tests\test_ai_calibration_diagnostic.py -v
.\.venv\Scripts\python.exe -m sentinelle.ai.stabilite --cache data\binance-4h --out %TEMP%\ia-stabilite-v1.json --trials ""
```

La seconde commande télécharge les archives publiques de 4 h manquantes, avec vérification des sommes de contrôle.
Elle n'écrit rien dans le registre et doit redonner les chiffres de `research/scalp-v1/ia-stabilite-v1.json`, à
l'arrondi flottant près selon la plateforme.
