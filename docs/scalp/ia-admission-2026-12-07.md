# IA — admission crypto par crypto et écart à l'objectif de 30 € (mesure préenregistrée, 7 décembre 2026)

Statut : simulation exclusive. Aucune adoption. Le modèle par défaut et la liste des cryptos de `config.py` sont
inchangés.

Feu vert du propriétaire (7 décembre 2026) pour cette mesure, proposée après #232.

## 1. La question

#232 a montré que passer de 8 à 15 cryptos d'un coup divise par quatre le gain par transaction. Cette mesure teste
une autre approche : élargir l'univers **crypto par crypto**.

Pour chaque période de contrôle, l'IA ne trade une crypto que si elle y a gagné pendant les périodes de contrôle
précédentes : somme de ses R sur cette crypto ≥ 0. Une crypto sans historique est admise. La règle n'utilise que des
résultats connus avant la période : elle est causale.

On mesure aussi, pour la première fois, ce que donnent les transactions de l'IA **en euros** sur un portefeuille de
30 €, et à quelle distance cela se situe de l'objectif : +1,50 % par semaine, drawdown d'au plus 10 %.

## 2. Protocole (préenregistré avant le calcul)

Les références sont dans `research/scalp-v1/trials.jsonl`, moteur `ia-admission-v1` :
- code : `6ce00a6` (#233) ;
- préenregistrement : `73ae424` ;
- calcul unique en 32 secondes, sans incident, concordance exacte avec #232.

Les données et les 12 périodes de contrôle de 6 mois (septembre 2020 → août 2026) sont celles de #232.

**Bras.**

| Bras | Rôle |
|---|---|
| `8\|actuel` | Référence |
| `15\|actuel` | Rappel de #232 |
| **`15\|admission`** | Bras jugé |
| `15→8` | Descriptif : modèle appris sur 15 cryptos, transactions sur les 8 actuelles |
| `8\|admission` | Descriptif : la même règle d'admission sur les 8 cryptos actuelles |

**Portefeuille en euros.**
- 3 positions au plus, chacune d'un tiers du capital réalisé, avec un plancher de 10 €. Le portefeuille n'engage
  jamais plus que le capital.
- Gain d'une position = mise × R × distance relative au stop. Frais et glissement sont déjà dans R.
- Le drawdown est mesuré sur le capital réalisé. C'est une borne basse du drawdown réel.

**Règle de décision.** Le verdict est « admission favorable » seulement si `15|admission` fait au moins aussi bien que
`8|actuel` sur les quatre points suivants :
- D1 : probabilité de hasard plus faible ;
- D2 : régularité au moins égale ;
- D3 : R par transaction pas inférieur de plus de 0,02 R ;
- D4 : portefeuille limité à 3 positions au moins égal.

L'objectif reste un repère, jamais un critère de choix.

**Règle écartée, déclarée.** Avant ce préenregistrement, j'ai évalué de tête une règle globale (« ne trader une période
que si la précédente était positive ») sur les résultats déjà connus de `8|actuel`. Cette règle est donc contaminée et
n'est pas testée.

## 3. Résultats

| | 8, actuel | 15, actuel | **15, admission** | 15→8 | 8, admission (descriptif) |
|---|---|---|---|---|---|
| Transactions | 781 | 1 060 | 632 | 679 | 660 |
| Total | +94,4 R | +31,9 R | +36,8 R | +44,9 R | +98,4 R |
| R par transaction | **+0,121** | +0,030 | +0,058 | +0,066 | +0,149 |
| Régularité | **0,45** | 0,12 | 0,19 | 0,22 | 0,53 |
| Pire période | −18,5 R | −29,4 R | −24,6 R | −21,7 R | −15,2 R |
| Probabilité de hasard | 0,146 | 0,053 | **0,042** | 0,123 | 0,111 |
| Portefeuille limité à 3 positions | **+67,6 R** | +57,9 R | +24,5 R | +37,8 R | +70,4 R |
| **30 € après 6 ans** | **66,32 €** | 28,65 € | 27,61 € | 38,16 € | 74,69 € |
| **Rendement par semaine** | **+0,254 %** | −0,015 % | −0,027 % | +0,077 % | +0,292 % |
| **Drawdown maximal** | **54,5 %** | 58,1 % | 58,1 % | 57,2 % | 52,1 % |

### Décision : admission non démontrée

- D1, probabilité de hasard : **oui**, 0,042 contre 0,146.
- D2, régularité : **non**, 0,19 contre 0,45.
- D3, R par transaction : **non**, 0,058 contre 0,121.
- D4, portefeuille limité à 3 positions : **non**, 24,5 R contre 67,6 R.

La règle d'admission exclut en moyenne 7 cryptos sur 15 après la première période. Mais une crypto exclue l'est
souvent trop tard, et une crypto admise sur un historique positif ne le reste pas forcément. Le résultat de chaque
crypto change trop d'une période à l'autre pour qu'un historique de quelques périodes le prédise.

Gain total de l'IA par crypto, sur les 8 actuelles (`8|actuel`) :

| ETH | SOL | BNB | BTC | DOGE | ADA | LINK | XRP |
|---|---|---|---|---|---|---|---|
| +34,7 R | +31,5 R | +20,9 R | +11,9 R | +5,5 R | +2,7 R | +1,5 R | −14,3 R |

Sur les 7 cryptos ajoutées (`15|actuel`), seule TRX est positive (+14,7 R). Apprendre sur 15 cryptos dégrade même les 8
actuelles (`15→8` : 0,066 R par transaction contre 0,121).

### Bras descriptif `8|admission`

C'est le meilleur des cinq bras sur presque toutes les mesures. Mais il a été choisi parmi cinq, et la règle de la
directive du 30 novembre interdit de le retenir sur ce seul résultat historique. C'est une hypothèse à confirmer sur
des données futures, pas un résultat.

### Attentes déclarées avant le calcul

| Attente | Bilan |
|---|---|
| P1 : concordance avec #232 | **Juste** |
| P2 : 2 à 5 cryptos exclues en moyenne ; R par transaction entre 0,03 et 0,121 | **En partie fausse** : 7,2 cryptos exclues ; 0,058 R |
| P3 : admission non démontrée | **Juste** |
| P4 : aucun bras n'atteint l'objectif ; 8 actuel entre 0 et +0,4 % par semaine | **Juste** (+0,254 %) ; le drawdown n'avait pas été prédit |

## 4. Écart à l'objectif (le point le plus important)

Avec des positions d'un tiers du capital, l'IA actuelle a fait passer 30 € à 66 € en 6 ans, soit **+0,25 % par
semaine**. Mais le portefeuille est descendu de **54 %** depuis son plus haut. L'objectif est de +1,50 % par semaine,
avec 10 % de drawdown au plus.

Calcul descriptif fait après le jugement, hors décision : `8|actuel`, mise égale à une fraction fixe du capital, sans
plancher.

| Mise par position | Rendement par semaine | Drawdown maximal |
|---|---|---|
| 1/3 du capital (10 € au départ) | +0,211 % | 54,8 % |
| 1/6 (5 €) | +0,129 % | 31,3 % |
| 1/10 (3 €) | +0,083 % | 19,8 % |
| 1/20 (1,50 €) | **+0,044 %** | **10,3 %** |

La distance au stop médiane est de 4,6 % du prix.

Pour tenir la limite de 10 % de drawdown, il faudrait des positions d'environ 1,50 €. C'est sous le plancher de 10 € et
sous le minimum d'ordre de Binance. Le rendement tomberait alors à environ +0,04 % par semaine, soit **environ 34 fois
moins que l'objectif**.

L'écart ne vient pas du nombre de cryptos, ni de la part de hasard. Il vient de l'**avantage par transaction** : environ
+0,12 R, soit +0,5 % du montant engagé, pour un risque de 4,6 %. Cet avantage est réel en marché haussier et nul
ailleurs. Aucune taille de position ne peut transformer cet avantage en +1,50 % par semaine avec 10 % de drawdown.

## 5. Vérification sous Windows 11

```powershell
.venv\Scripts\python -m pytest -q tests/test_ai_admission.py
.venv\Scripts\python -c "import json; d=json.load(open('research/scalp-v1/ia-admission-v1.json',encoding='utf-8')); print(d['jugement']); [print(k, v['euros']['capital_final'], round(v['euros']['rendement_hebdomadaire']*100,3), round(v['euros']['drawdown_max']*100,1)) for k,v in d['bras'].items()]"
```

Relancer le calcul (environ 1 minute avec le cache ; un peu plus avec le téléchargement) :

```powershell
.venv\Scripts\python -m sentinelle.ai.admission --cache data\binance-4h --out $env:TEMP\ia-admission-v1.json --trials ""
```
