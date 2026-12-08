# 30, 50 ou 70 € de départ, gains réinvestis : le bot est-il « toujours rentable » ? (mesure descriptive, 9 décembre 2026)

Statut : simulation exclusive. Aucun réglage modifié, aucune décision d'argent réel.

## 1. La question

Message enregistré du propriétaire, nuit du 8 au 9 décembre :

> « Le budget sera de 70 € si tu peux me garantir que l'IA sera toujours rentable ; si elle reste trop volatile, je ne
> mettrai pas plus de 50 € ; puis les intérêts sont replacés (intérêts composés). »

On rejoue le **bot fictif réglé par défaut** avec 30, 50 puis 70 € de départ. Tout le reste est identique à
`ia-bot-v1` : mêmes modèles, même moteur, mêmes 12 périodes de contrôle de 6 mois (septembre 2020 → août 2026).

Les gains sont réinvestis : le bot risque une part du capital **du moment**, et le capital final d'une période est le
capital de départ de la suivante.

**Définition fixée avant le calcul.** « Toujours rentable » veut dire : **aucune** fenêtre glissante de 52 semaines
terminée en perte, sur la courbe de capital relevée chaque semaine.

**Protocole.** Les références sont dans `research/scalp-v1/trials.jsonl`, moteur `ia-capital-v1` :
- code : `977f66e` (#243) ;
- préenregistrement : `9867827`, avec les attentes K0 à K5 ;
- calcul unique, environ 4 minutes, sans incident.

## 2. Résultats

| Départ | Capital final (6 ans) | Par an | Perte maximale depuis un plus haut | Calmar | Arrêts de sécurité |
|---|---|---|---|---|---|
| 30 € | 35,96 € | +3,07 % | 16,8 % (6,04 €) | 0,18 | 1 |
| **50 €** | **75,63 €** | **+7,14 %** | **11,4 % (7,82 €)** | **0,62** | **0** |
| 70 € | 104,88 € | +6,97 % | 9,8 % (9,41 €) | 0,71 | 0 |

**Régularité.**

| Départ | Périodes de 6 mois en perte | Fenêtres de 6 mois en perte | Fenêtres d'un an en perte | Pire année | Meilleure année |
|---|---|---|---|---|---|
| 30 € | 5 sur 12 | 40 % | **42 %** | −9,9 % | +30,0 % |
| 50 € | 5 sur 12 | 37 % | **47 %** | −7,6 % | +37,9 % |
| 70 € | 5 sur 12 | 38 % | **42 %** | −6,7 % | +36,1 % |

**Ordres refusés car trop petits pour la plateforme** (minimum 5 USDT) : 312 à 30 €, 36 à 50 €, 11 à 70 €.

**Capital au fil des périodes, départ à 50 €.**

| Période | Capital |
|---|---|
| sept. 2020 → févr. 2021 | 50,00 → 59,61 € |
| mars → août 2021 | 59,61 → 67,02 € |
| sept. 2021 → févr. 2022 | 67,02 → 63,64 € |
| mars → août 2022 | 63,64 € (aucune transaction : marché baissier) |
| sept. 2022 → févr. 2023 | 63,64 → 62,84 € |
| mars → août 2023 | 62,84 → 61,56 € |
| sept. 2023 → févr. 2024 | 61,56 → 74,19 € |
| mars 2024 → août 2026 (5 périodes) | 74,19 → 75,63 € |

### Attentes déclarées avant le calcul

| Attente | Bilan |
|---|---|
| K0 : 30 € reproduit `ia-bot-v1` | **Juste** |
| K1 : moins de refus pour ordre trop petit à 50 puis à 70 € | **Juste** : 312, 36, 11 |
| K2 : aucun capital « toujours rentable » (au moins 20 % d'années en perte) | **Juste** : 42 %, 47 %, 42 % |
| K3 : rendement à 50 et 70 € à moins de 2 points de celui à 30 € | **Fausse** : +7,1 % et +7,0 % contre +3,1 % |
| K4 : perte maximale d'au moins 10 % pour chaque capital | **En partie fausse** : 9,8 % à 70 € |
| K5 : au moins 4 périodes de 6 mois en perte pour chaque capital | **Juste** : 5 pour chaque capital |

## 3. Réponse à la question

1. **Aucune garantie n'est possible.** Quel que soit le budget, **environ 4 fenêtres d'un an sur 10 se terminent en
   perte**, et 5 périodes de 6 mois sur 12 aussi. Le bot n'est pas « toujours rentable ».
2. **Selon votre propre règle, le budget serait donc de 50 € au plus.**
3. **À 50 €, le bot est nettement meilleur qu'à 30 €.** À 30 €, le minimum de 5 USDT par ordre le handicape : 312
   entrées refusées, d'autres grossies jusqu'à 1 % de risque. À 50 €, sur ces 6 ans :
   - +7,1 % par an ;
   - une perte maximale de 11,4 %, soit 7,82 € ;
   - aucun arrêt de sécurité.

   Cela confirme `ia-ecart-v1` : la petite taille du capital est le premier facteur de l'écart.
4. **70 € n'apporte presque rien de plus** en rendement (+7,0 % par an). La perte maximale est un peu plus faible en
   pourcentage, mais plus forte en euros.
5. **Prudence sur l'avenir.**
   - Les gains viennent de 3 périodes : 2020–2021 et fin 2023.
   - **Depuis mars 2024, la courbe à 50 € est plate** : 74,19 → 75,63 € en deux ans et demi.
   - Toutes les données de contrôle avaient déjà servi : ce n'est pas une validation.
   - Le rendement passé ne garantit rien.

**Rien n'est changé.**
- Le portefeuille fictif reste à 30 €. Le protocole champion / challenger l'exige (`services/champion.py` refuse tout
  autre capital).
- Passer le portefeuille fictif à 50 € est une décision du propriétaire. Elle demanderait d'adapter ce protocole, puis
  d'observer le bot en argent fictif.
- La loi du dépôt interdit l'argent réel : aucun passage n'est possible depuis Sentinelle.

## 4. Vérification sous Windows 11

```powershell
.venv\Scripts\python -m pytest -q tests/test_ai_bot_capital.py
.venv\Scripts\python -c "import json; d=json.load(open('research/scalp-v1/ia-capital-v1.json',encoding='utf-8')); [print(c, round(v['chemins']['reprise_semestrielle']['capital_final'],2), round(v['chemins']['reprise_semestrielle']['rendement_annuel']*100,2), round(v['regularite']['perte_max_pct']*100,1), round(v['regularite']['fenetres_52_semaines']['part_en_perte']*100)) for c,v in d['capitaux'].items()]"
```

Attendu : `30 35.96 3.07 16.8 42`, `50 75.63 7.14 11.4 47`, `70 104.88 6.97 9.8 42`.

Relancer le calcul (environ 4 minutes avec le cache) :

```powershell
.venv\Scripts\python -m sentinelle.ai.bot_capital --cache data\binance-4h --out $env:TEMP\ia-capital-v1.json --trials ""
```
