# IA — abstention par régime de marché (mesure préenregistrée, nuit du 8 au 9 décembre 2026)

Statut : simulation exclusive. Aucune adoption. Le modèle par défaut, la taille des positions et la liste des cryptos
de `config.py` sont inchangés.

Consigne du propriétaire (message enregistré, nuit du 8 au 9 décembre) : reprendre le travail sur le bot, prendre les
décisions nécessaires et rester autonome.

## 1. La question

#232 et #234 l'ont montré : l'IA gagne surtout pendant 3 périodes haussières sur 12. #236 a montré qu'une mise
équilibrée en risque améliore le rapport rendement / drawdown (Calmar 0,286 contre 0,216).

Cette mesure teste une autre idée : **ne pas ouvrir de nouvelle position quand le régime du marché est défavorable**.

Les quatre règles sont celles du registre (C030, #156, `sentinelle/scalp/regimes.py`), reprises **sans changer aucun
paramètre**. Aucune n'a donc été ajustée sur les transactions de l'IA.

| Règle | Pas de nouvelle entrée quand… | Jours concernés (sept. 2020 → août 2026) |
|---|---|---|
| A1 BTC en range | efficacité de Kaufman du BTC sur 30 jours ≤ 0,3 | 73,5 % |
| A2 BTC en tendance baissière | efficacité > 0,3 et BTC sous son niveau d'il y a 30 jours | 10,2 % |
| A3 volatilité haute | volatilité du BTC sur 20 jours dans le tercile haut de son historique connu | 14,9 % |
| A4 corrélation haute et baisse | corrélation des autres cryptos avec le BTC dans le tercile haut, et BTC en baisse sur 30 jours | 22,5 % |

## 2. Protocole (préenregistré avant le calcul)

Les références sont dans `research/scalp-v1/trials.jsonl`, moteur `ia-regimes-v1` :
- code : `d608494` (#237) ;
- préenregistrement : `3490070` ;
- calcul unique en 14 secondes, sans incident, concordance exacte (781 transactions, +94,43 R). Le portefeuille sans
  abstention est identique au bras A1 de #236.

**Transactions et régimes.**
- Les transactions sont celles de l'IA actuelle : 8 cryptos, 4 h, 12 périodes de contrôle de 6 mois.
- Les régimes sont calculés sur la clôture quotidienne (UTC) des 8 cryptos.
- Une décision prise le jour d utilise le régime de la veille.
- Une position ouverte garde ses propres sorties.

**Portefeuille (`R0`).** C'est la mise équilibrée de #236 : 3 positions au plus, chaque transaction risque 1 % du capital.

**Témoin.** Pour chaque règle, le témoin est le même masque décalé d'un an : même part d'abstention, autre calendrier.

**Règle de décision.** Une règle est favorable si les quatre critères sont vrais :
- N1 : Calmar ≥ 1,25 × celui de `R0` ;
- N2 : Calmar supérieur à celui de son témoin ;
- N3 : drawdown ≤ celui de `R0` dans au moins 2 des 3 fenêtres de deux ans ;
- N4 : rendement annuel positif.

Quatre règles sont comparées. Une règle favorable reste une candidate.

## 3. Résultats

| | Transactions | Retirées | R retiré | Par an | Drawdown | **Calmar** | Témoin |
|---|---|---|---|---|---|---|---|
| R0, sans abstention | 568 | — | — | +8,4 % | 29,4 % | 0,286 | — |
| A1 BTC en range | 219 | 62,1 % | +83,1 R | +1,2 % | 16,5 % | 0,075 | 0,378 |
| **A2 BTC en tendance baissière** | 558 | 2,2 % | −9,7 R | **+10,3 %** | **25,5 %** | **0,403** | 0,333 |
| A3 volatilité haute | 494 | 12,7 % | −7,3 R | +8,4 % | 30,4 % | 0,276 | 0,423 |
| A4 corrélation haute et baisse | 535 | 6,4 % | −4,7 R | +9,7 % | 26,3 % | 0,367 | 0,392 |

La colonne « Retirées » donne la part des 781 transactions candidates bloquées par la règle.

**Fenêtres de deux ans** (rendement par an / drawdown) :

| | 2020-09 → 2022-08 | 2022-09 → 2024-08 | 2024-09 → 2026-08 |
|---|---|---|---|
| R0 | +21,0 % / 19,5 % | +1,4 % / 22,3 % | +3,8 % / 16,0 % |
| A2 | +23,9 % / 16,1 % | +3,0 % / 21,3 % | +5,0 % / 16,0 % |

### Décision : abstention par régime favorable pour A2 (BTC en tendance baissière)

A2 remplit les quatre critères :
- N1 : 0,403 ≥ 0,358 ;
- N2 : témoin 0,333 ;
- N3 : 3 fenêtres sur 3, dont une à égalité ;
- N4 : +10,3 % par an.

Elle améliore à la fois le rendement et le drawdown, et ce dans les trois fenêtres. L'effet va dans le même sens avec la
mise actuelle d'un tiers du capital : Calmar 0,216 → 0,381, contre 0,237 pour son témoin.

A1, A3 et A4 ne sont pas favorables.

### Lecture honnête : un indice faible, pas une preuve

1. **L'effet repose sur 17 transactions sur 781** (−9,7 R au total, soit −0,57 R en moyenne, contre +0,12 R pour
   l'ensemble).
2. **Le bruit est grand.** Trois témoins sur quatre, c'est-à-dire des abstentions placées à un autre moment de l'année,
   dépassent aussi le seuil de N1 : 0,378, 0,423 et 0,392. Sur un seul historique, le Calmar varie de ±0,1 selon les
   transactions retirées.
3. **Complément descriptif.** Il a été annoncé dans le jugement et calculé après lui, hors décision. Le script est en
   annexe et les valeurs dans `research/scalp-v1/ia-regimes-v1-descriptif.json`.

   | Hypothèse de hasard | Part au moins aussi bonne que A2 (0,403) |
   |---|---|
   | Le même calendrier d'abstention, décalé de toutes les durées possibles (1 621 décalages) | **14,6 %** (quantiles 5/50/95 % : 0,106 / 0,281 / 0,476) |
   | 17 transactions retirées au hasard (1 000 tirages) | **1,4 %** (0,212 / 0,284 / 0,365) |

   Les transactions bloquées par A2 sont nettement plus mauvaises que des transactions prises au hasard. En revanche, le
   calendrier de A2 ne se distingue pas d'un même calendrier placé ailleurs : environ 1 chance sur 7. Avec quatre règles
   comparées, l'indice est faible.
4. **A1 (range) est nettement défavorable à l'IA.** Les jours de range (73 % des jours) portent +83,1 R des +94,4 R. C'est
   l'inverse de son effet sur le moteur de tendance B0 de #156. L'IA gagne surtout en dehors des tendances franches
   mesurées par l'efficacité de Kaufman.
5. **Aucune règle n'approche le repère d'un bon professionnel** (Calmar 1). Le meilleur résultat, 0,403, en reste loin.

### Attentes déclarées avant le calcul

| Attente | Bilan |
|---|---|
| P1 : concordance ; R0 identique à A1 de #236 | **Juste** |
| P2 : A1 retire 45 à 75 % des transactions ; A2 retire 3 à 15 % | **En partie fausse** : 62,1 % ; mais A2 retire seulement 2,2 % |
| P3 : A1 Calmar entre 0,2 et 0,6 ; A2 change de ± 0,05 | **Fausse** : A1 0,075 ; A2 +0,117 |
| P4 : au moins une règle favorable, environ 35 %, A1 la plus probable | **Réalisée**, mais pour A2, pas A1 |
| P5 : aucune règle n'atteint un Calmar de 1 | **Juste** |

## 4. Ce que cela change

- **Rien n'est adopté.** A2 est une candidate. La confirmer exige des données futures, que l'IA ne pourra pas fournir
  avant août 2027 environ tant que la période réservée reste interdite de lecture (voir #236).
- **Écart à l'objectif.** Même avec A2 et la mise équilibrée, l'IA fait +10,3 % par an pour 25,5 % de drawdown, soit
  environ +0,19 % par semaine. Ramené à 10 % de drawdown, cela donne environ +4 % par an : l'ordre de grandeur reste
  celui de #236, très loin de +1,50 % par semaine.
- **Pour le moteur réel.** Si le propriétaire validait un jour A2, ce serait un filtre d'entrée simple, calculé une fois
  par jour sur le BTC, sans nouvelle source de données.

## 5. Vérification sous Windows 11

```powershell
.venv\Scripts\python -m pytest -q tests/test_ai_regimes.py
.venv\Scripts\python -c "import json; d=json.load(open('research/scalp-v1/ia-regimes-v1.json',encoding='utf-8')); print(d['jugement']['decision']); [print(k[:40], v['transactions'], round(v['rendement_annuel']*100,1), round(v['drawdown_max']*100,1), round(v['calmar'],3)) for k,v in d['mise_equilibree'].items()]"
```

Relancer le calcul (moins d'une minute avec le cache ; un peu plus avec le téléchargement) :

```powershell
.venv\Scripts\python -m sentinelle.ai.regimes_ia --cache data\binance-4h --out $env:TEMP\ia-regimes-v1.json --trials ""
```

## Annexe : script du complément descriptif

À lancer depuis la racine du dépôt (environ 2 minutes) : `python regimes_shift.py data\binance-4h sortie.json`

```python
import json, sys
import httpx, numpy as np, pandas as pd
sys.path.insert(0, ".")
from sentinelle.ai import regimes_ia as R
from sentinelle.ai import multibots as M
from sentinelle.ai.hasard import UNIVERSES, after_redenomination
from sentinelle.ai.stabilite import LAST_MONTH, ORIGINS, _ms, load_series
from sentinelle.ai.trainer import build_dataset
cache = sys.argv[1]
with httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "sentinelle-simulation"}) as c:
    series = {s: after_redenomination(load_series(s, f, LAST_MONTH, cache, c)[0]) for s, f in UNIVERSES["8"].items()}
cand, _ = build_dataset(series, M.TIMEFRAME)
trades = pd.concat([o["ai"] for o in (M.origin_trades(cand, _ms(d)) for d in ORIGINS) if len(o["ai"])], ignore_index=True)
masks = R.daily_masks(R.daily_close(series))
start, end = _ms(M.CONTROL_START), _ms(M.CONTROL_END)
out = {}
for name in ("A2 BTC en tendance baissière", "A4 corrélation haute et BTC en baisse sur 30 jours"):
    m = masks[name]
    base = M.simulate(trades[~R.blocked(trades, m)], start, end, **R.SIZING)["calmar"]
    vals = []
    for k in range(30, len(m) - 30, 2):
        sh = pd.Series(np.roll(m.to_numpy(), k), index=m.index)
        vals.append(M.simulate(trades[~R.blocked(trades, sh)], start, end, **R.SIZING)["calmar"])
    vals = np.array([v if v is not None else np.nan for v in vals])
    out[name] = {"calmar": base, "decalages": int(len(vals)), "part_au_moins_aussi_bon": float(np.nanmean(vals >= base)),
                 "quantiles_5_50_95": [float(x) for x in np.nanquantile(vals, [0.05, 0.5, 0.95])]}
n_drop = int(R.blocked(trades, masks["A2 BTC en tendance baissière"]).sum())
rng = np.random.default_rng(20261209)
vals = []
for _ in range(1000):
    drop = np.zeros(len(trades), bool); drop[rng.choice(len(trades), n_drop, replace=False)] = True
    vals.append(M.simulate(trades[~drop], start, end, **R.SIZING)["calmar"])
vals = np.array(vals)
out["retrait_au_hasard"] = {"transactions_retirees": n_drop, "tirages": 1000, "graine": 20261209,
                            "part_au_moins_aussi_bon": float(np.mean(vals >= out["A2 BTC en tendance baissière"]["calmar"])),
                            "quantiles_5_50_95": [float(x) for x in np.quantile(vals, [0.05, 0.5, 0.95])]}
json.dump(out, open(sys.argv[2], "w"), ensure_ascii=False, indent=1)
```
