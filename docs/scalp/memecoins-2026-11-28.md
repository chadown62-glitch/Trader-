# Moteur memecoin — audit, expérience préenregistrée et faisabilité à 30 € (28 novembre 2026)

Décision du propriétaire du 28 novembre 2026, soir : la priorité absolue est le moteur memecoin Solana. Objectifs expérimentaux :

- capital fictif de 30 € ;
- +6 % par semaine en rendement géométrique net, sur le capital total liquidités comprises ;
- premier palier de 500 € ;
- drawdown global de 10 % au plus.

**Cadre.** Simulation exclusive : aucun ordre réel, aucun levier, aucun short, aucune promotion. #54 et #55 ne sont pas touchées ; C100 n'est pas démarré. Aucune nouvelle source n'a été collectée.

## Verdict en une phrase

**Aucune stratégie memecoin n'a démontré de potentiel économique réel après frais.**

- La seule hypothèse testée ce soir sur un historique réel porte sur un marché centralisé, pas sur des pools Solana. Sa meilleure sortie fait +0,43 % par semaine, avec un drawdown de 41,6 %.
- L'écart à l'objectif de +6 % par semaine est de −5,57 points.
- Le moteur reste en observation fictive ; rien n'est activé.

## 1. Audit des quatre stratégies et niveau de preuve

Trois sortes de résultats existent dans le dépôt. Ils ne se valent pas :

- les simulations synthétiques du calibrateur ;
- les historiques de marché centralisé (Binance) ;
- les observations réelles de pools Solana.

| Stratégie | Signal (`memecoin_strategies.entry_signals`) | Résultat synthétique (calibrateur) | Historique centralisé | Pools Solana réels |
|---|---|---|---|---|
| Sniper | Accélération vérifiable entre deux observations d'un pool admis par M58 : volume 5 min ≥ 3 × le précédent et ≥ 2 × le rythme horaire | −7,887 USD fictifs (itération 14). Itération 16 : l'admission M58 refuse **348 signaux synthétiques sur 348** | Ce soir, approximation horaire de la même idée économique (section 3) : X1 sans avantage | Aucune entrée |
| Momentum | Volume 5 min > 1,5 × le précédent et ratio acheteurs/vendeurs en hausse | −7,290 USD fictifs | Même approximation horaire (section 3) | Aucune entrée |
| Dip Hunter | Prix entre 65 % et 80 % du sommet récent, liquidité ≥ 95 % de celle du sommet | +17,900 USD fictifs | Non testé | Aucune entrée |
| Whale Tail | Confluence de portefeuilles « intelligents » (RPC public, historique borné) | +17,963 USD fictifs | Impossible sans historique de portefeuilles | Aucune entrée |

**Les résultats synthétiques ne prouvent rien.**
- Les gains de Dip Hunter et de Whale Tail viennent des mélanges de régimes déclarés (`MIXES`). Dip Hunter rencontre 35 % de « replis sains » ; Whale Tail rencontre 35 % de « confluences intelligentes ». Le résultat est donc écrit dans l'hypothèse : il est circulaire.
- Le sniper et le momentum perdent même sous ces hypothèses.
- Le défaut de comptabilité des ventes partielles (#214) gonfle en outre tous ces rendements synthétiques de 0,16 point par transaction en moyenne.

**Les observations réelles de pools Solana ne contiennent aucune transaction.**
- M56 : 127 nouveaux pools observés, liquidité médiane de 1 601 $, un tiers sans route de revente, aucun ne passe le veto.
- M58, mesure du 20 novembre : 16 pools vus, 4 examinés, 3 retenus.
- Exécutant cloud `memecoin-paper-sim.yml`, 18 passages. Le dernier (46182940515) affiche une équité de 30,00, 17 pools examinés, 4 retenus, 0 entrée et 0 transaction pour chaque stratégie. Les entrées expirent avant le cycle suivant, six heures plus tard.

**Niveau de preuve des quatre stratégies.**
- Synthétique seulement, donc nul pour la rentabilité.
- Aucune ne doit être présentée comme rentable.
- Le résultat centralisé du moteur rapide sur six memecoins Binance (r2, +18,1 % de 2024-09 à 2026-08) a lui-même été fixé après un échec exploratoire. Il porte un biais du survivant déclaré (`rapide-2024-09-2026-08.json`).

## 2. Calibrateur : défaut des ventes partielles (#214)

Le défaut soupçonné aux lignes 445 à 475 est confirmé. Le calibrateur crédite `vendu × ratio`, où le ratio est le ratio net de liquidation **de la position entière**. Les frais réseau fixes et l'impact de chaque tranche sont donc réduits dans la proportion vendue, alors que `memecoin_simulator._sell` valorise la quantité réellement vendue.

**Exemple déterministe** : mise de 1,5 USD, deux ventes partielles.

| Frais réseau | Calibrateur | Simulateur | Surestimation |
|---|---|---|---|
| Nominaux | +127,557 % | +127,290 % | +0,267 point |
| × 20 | +140,111 % | +134,778 % | +5,333 points |

**Sur les 1 390 transactions des graines de calibration** :
- surestimation moyenne de 0,16 point par transaction ;
- 58 % des transactions sont surestimées ;
- l'écart va jusqu'à +91,7 points avec des frais réseau × 20.

Le correctif est une option rétrocompatible (`sale_accounting="slice"`) qui reproduit le simulateur à 1e-12 près. Les résultats enregistrés restent inchangés. La bascule du défaut est soumise à GPT Work.

## 3. Hypothèse unique préenregistrée : l'accélération organique de la demande

**Préenregistrement** : `research/scalp-v1/trials.jsonl`, 22 h 06 min 02 s UTC. Commit `16af091`, poussé avant tout calcul, avec le code et ses tests.

**Motivation économique.** Une demande organique qui accélère précède-t-elle l'emballement du prix ? Elle se lit dans un volume anormal et une forte part d'achats au marché. C'est l'idée des stratégies sniper et momentum, transposée à l'heure.

**Données.**
- Seul historique autorisé qui porte le flux acheteur : archives d'une minute vérifiées de Binance, avec le volume « taker buy ».
- Six memecoins (DOGE, SHIB, PEPE, FLOKI, BONK, WIF), de leur première archive au 31 août 2026.
- Ce n'est **pas** un historique de pools Solana.

**Événement**, connu à la clôture de l'heure t :
- volume ≥ 3 × la médiane des 168 heures cotées précédentes ;
- part acheteuse ≥ 60 % ;
- variation de l'heure entre 0 % et +3 % ;
- variation sur 24 h ≤ +10 %.

**Exécution.** Entrée à l'ouverture suivante. On compte 533 événements, et de 357 à 445 transactions selon la sortie (une position à la fois par jeton).

**Cinq sorties**, toutes fixées avant calcul :

| Sortie | Règle |
|---|---|
| X1 intégrale | Vente à la clôture de la 24e heure, stop à −10 % |
| X2 progressive sensible aux frais | Moitié vendue à +5 % net des frais aller-retour, reste en stop suiveur à 10 % |
| X3 stop suiveur adaptatif | Stop à 3 ATR sous la plus haute clôture |
| X4 protection des bénéfices | Stop à −8 %, relevé au point mort frais compris après une clôture à +6 %, puis suiveur à 8 % |
| X5 disparition de la demande | Vente dès qu'une heure close a moins de 50 % d'achats et un volume sous sa médiane |

**Coûts** : 0,125 % par côté ; stress à 0,25 %.

### Portefeuille de 30 € (297 semaines, une position à la fois, 80 % engagés, réserve de 20 %, plancher de 10 €)

| | X1 | X2 | X3 | X4 | **X5** |
|---|---|---|---|---|---|
| **Rendement géométrique hebdomadaire net** | −0,16 % | +0,18 % | +0,12 % | +0,24 % | **+0,43 %** |
| Capital final (30 € au départ) | 18,83 € | 51,47 € | 43,15 € | 61,66 € | **106,09 €** |
| **Drawdown maximal** | 60,6 % | 63,4 % | 54,6 % | 64,3 % | **41,6 %** |
| Transactions | 301 | 207 | 291 | 225 | 341 |
| Espérance par transaction (€) | −0,04 | +0,10 | +0,05 | +0,14 | +0,22 |
| Profit factor (€) | 0,92 | 1,07 | 1,07 | 1,08 | 1,28 |
| Semaines positives, négatives, sans position | 74 / 85 / 138 | 99 / 72 / 126 | 66 / 95 / 136 | 85 / 79 / 129 | 74 / 86 / 137 |
| Frais payés (achat + vente) | 18,42 € | 27,35 € | 23,67 € | 33,74 € | 57,42 € |
| Part du temps investie | 14 % | 26 % | 16 % | 25 % | 9 % |
| **Coûts doublés** : capital final, puis rendement hebdomadaire | 12,43 €, −0,30 % | 35,90 €, +0,06 % | 24,09 €, −0,07 % | 40,65 €, +0,10 % | 53,56 €, +0,20 % |
| **Écart à +6 % par semaine** | −6,16 pt | −5,82 pt | −5,88 pt | −5,76 pt | **−5,57 pt** |
| Semaines pour atteindre 500 € au rythme mesuré | jamais | 1 548 | 2 299 | 1 160 | 662 |

### Par transaction (une position à la fois par jeton) et jugement

| | X1 | X2 | X3 | X4 | X5 | Écart à 24 h |
|---|---|---|---|---|---|---|
| Transactions ou événements | 424 | 357 | 414 | 370 | 445 | 533 |
| Espérance nette | +0,08 % | +0,45 % | +0,74 % | +0,71 % | +0,92 % | +0,16 pt |
| Médiane | −0,67 % | +0,63 % | −1,69 % | −0,25 % | −0,39 % | |
| Part gagnante | 44 % | 52 % | 35 % | 42 % | 37 % | |
| Profit factor | 1,04 | 1,16 | 1,37 | 1,25 | 1,82 | |
| Espérance à coûts doublés | −0,17 % | +0,24 % | +0,49 % | +0,48 % | +0,67 % | |
| Permutation des signes (k sur 5 000) | 1 934 | 714 | 193 | 338 | 39 | 1 585 |
| p de Holm (6 tests) | 0,634 | 0,429 | 0,194 | 0,271 | **0,048** | 0,634 |

**Jugement des attentes déclarées avant calcul.**
- **A1 confirmée** : aucune sortie n'approche +6 % par semaine avec un drawdown d'au plus 10 %.
- **A2 confirmée** : aucune candidate. X5 passe Holm, reste positive à coûts doublés et en géométrique, mais son drawdown de 41,6 % dépasse 10 %.
- **A3 confirmée** : l'écart à 24 h des événements contre le rendement inconditionnel du jeton n'est pas significatif.

**Contribution par jeton de X5** (portefeuille, en euros) :

| SHIB | DOGE | BONK | WIF | PEPE | FLOKI |
|---|---|---|---|---|---|
| +39,1 | +19,8 | +17,5 | +16,7 | +10,9 | −27,9 |

**Rendement annuel du portefeuille X5** :

| 2021 | 2022 | 2023 | 2024 | 2025 | 2026 (huit mois) |
|---|---|---|---|---|---|
| +128 % | −3 % | −17 % | +46 % | +16 % | +14 % |

**Lecture.**
1. **La demande organique seule ne prédit rien à 24 h** (X1 et l'écart à 24 h). Une sortie qui coupe dès que la demande disparaît (X5) fait mieux que les autres. Mais son avantage tient à peu de transactions : les cinq meilleures font 76 % de la somme nette. Hors 2021, sa moyenne tombe à +0,60 % par transaction (descriptif, non préenregistré).
2. **Le drawdown est incompatible avec l'objectif.** Avec 80 % du capital engagé et un stop à −10 %, une série de pertes suffit à creuser 42 % à 64 %.
3. **Les frais dépassent le capital initial** : 57 € de frais pour un gain net de 76 € sur X5.
4. **Transposée aux pools Solana, l'idée perdrait.** Le simulateur y compte au moins 2,6 % d'aller-retour : 0,3 % de frais du DEX et au moins 1 % d'impact par échange, plus 0,002 USD de réseau. Le rendement brut moyen de X5 est d'environ 1,2 % par transaction. Le rendement net serait donc d'environ −1,4 % par transaction.

### Version 1.1 : positions ouvertes en fin d'historique (revue du 28 novembre sur `c3af778`)

**Défaut relevé.** La v1.0 excluait une position encore ouverte à la dernière heure (31 août 2026, 23 h UTC). Cette exclusion dépendait d'une information postérieure à l'entrée : la position ne se clôturait pas avant la fin des données.

**Reproduction avant correction.** Une transaction était exclue pour X1 à X4 (BONK, événement du 31 août à 9 h, +1,79 % marquée), et aucune pour X5.

**Correction (v1.1).** La position est vendue à la dernière clôture, frais compris, et marquée comme clôture forcée.
- Préenregistrement : `bf4cc82`, 23 h 49 min 40 s UTC.
- Un seul calcul.
- La v1.0 reste rejouable (`--version 1.0`), vérifiée identique aux résultats publiés, et ses résultats sont conservés dans `archives` du fichier JSON.

| | X1 | X2 | X3 | X4 | X5 |
|---|---|---|---|---|---|
| Rendement géométrique hebdomadaire, v1.0 → v1.1 | −0,157 % → −0,152 % | +0,182 % (inchangé) | +0,122 % → +0,127 % | +0,243 % → +0,248 % | +0,426 % (inchangé) |
| Capital final | 18,83 € → 19,09 € | 51,47 € | 43,15 € → 43,76 € | 61,66 € → 62,54 € | 106,09 € |
| Drawdown | 60,6 % | 63,4 % | 54,6 % | 64,30 % → 64,43 % | 41,6 % |
| p de Holm | 0,634 | 0,429 → 0,421 | 0,194 → 0,209 | 0,271 → 0,289 | 0,048 |

**Attentes déclarées avant calcul.**
- B1 confirmée : le verdict est inchangé, aucune candidate.
- B2 confirmée : l'écart est d'au plus 0,005 point par semaine.

Les tableaux ci-dessus (v1.0) restent la référence publiée ; aucun chiffre n'y a été réécrit.

### Version 1.2 : marques nettes et empreinte complète (revue indépendante de GPT Work sur `c3af778`)

**Défauts relevés.**
- La valeur marquée pendant la détention, qui sert au drawdown, ne déduisait pas les frais de vente restants. Par exemple, une marque de 0,999 au lieu de 0,998001 de valeur liquidative nette.
- L'empreinte des séries ignorait le masque des heures cotées.
- Le contre-exemple du lot terminal (25 heures cotées, signal à 22) est déjà corrigé par la v1.1. La v1.2 indique en plus si la dernière heure était cotée.

**Correction (v1.2).**
- Préenregistrement : `4d60339`, 2 h 27 min 59 s UTC.
- Un seul calcul.
- La v1.0 et la v1.1 ont été rejouées et sont identiques aux résultats publiés. Elles sont conservées dans `archives`.

**Impact sur les chiffres publiés.**
- Les espérances par transaction, les capitaux finaux, les rendements géométriques et les p de Holm sont identiques à la v1.1.
- Seuls les drawdowns bougent, de 0,02 point au plus : X2 passe de 63,42 % à 63,44 %.
- Les capitaux minimaux baissent de 2 à 3 centimes.

**Attentes déclarées avant calcul : C1 à C3 confirmées.** Verdict inchangé : aucune candidate.

### Version 1.3 : aucun lot vendu sans sortie cotée (réexamen de GPT Work sur `54e86a8`)

**Défaut relevé.** En v1.1 et v1.2, une position encore ouverte en fin d'historique était vendue à la dernière clôture, même quand la dernière heure n'était pas cotée (`flux_memecoins.py` L238–244). Le portefeuille transformait ensuite ce produit en liquidités (L339–351). Le drapeau `fin_historique_cotee` ne distinguait donc pas ces liquidités d'une simple estimation.

**Reproduction avant correction, sur `54e86a8`.**
- **Lot de la revue** (25 heures, achat à 23, X1, 0,001 par côté, dernière heure non cotée) : la v1.2 vend à l'heure 24, qui n'est pas cotée ; −0,1999 % compté comme encaissé.
- **Portefeuille** (événement 9 h avant la fin, dernière heure non cotée) : 1 transaction et 1 clôture forcée ; capital final de 29,94 €, entièrement en liquidités, avec 0,03 € de frais de vente comptés comme payés.

**Correction (v1.3).**
- Plus aucune vente en fin d'historique : sans sortie cotée, le lot reste ouvert.
- Le portefeuille distingue trois valeurs :
  - les **liquidités** ;
  - la **marque indicative** : dernière heure cotée, frais de vente déduits, jamais encaissée ;
  - la **valeur réalisable indéterminée** : dernière heure non cotée.
- Seuls les lots clôturés comptent comme transactions, et seuls les frais réellement payés sont comptés.
- Le verdict de chaque sortie est publié sous trois conventions, avec Holm recalculé pour chacune :
  - la marque indicative, convention principale ;
  - le lot ouvert valant zéro, pire cas ;
  - l'exclusion, convention de la v1.0, biaisée, gardée pour comparaison.
- Code `55fb318`. Préenregistrement `0a83faf`, 16 h 48 min 24 s UTC. Un seul calcul.
- Les v1.0, v1.1 et v1.2 ont été rejouées avec ce code : résultats identiques au bit près aux publications. Elles sont conservées dans `archives`.

**Nombre de cas.**

| | X1 | X2 | X3 | X4 | X5 |
|---|---|---|---|---|---|
| Lots ouverts, étude par jeton | 1 | 1 | 1 | 1 | 0 |
| Lots ouverts, portefeuille de 30 € | 1 | 0 | 1 | 1 | 0 |
| Dont dernière heure non cotée | 0 | 0 | 0 | 0 | 0 |

Le lot ouvert du portefeuille est le même pour X1, X3 et X4 : BONK, acheté le 31 août 2026 à 10 h. Il porte 80 % du capital.

**Sensibilité du verdict (portefeuille de 30 €).**

| Convention | X1 | X2 | X3 | X4 | X5 |
|---|---|---|---|---|---|
| Marque indicative : semaine, drawdown | −0,152 %, 60,6 % | +0,182 %, 63,4 % | +0,127 %, 54,6 % | +0,248 %, 64,4 % | +0,426 %, 41,6 % |
| Composition finale : liquidités + marque indicative | 3,77 € + 15,33 € | 51,47 € + 0 € | 8,63 € + 35,13 € | 12,33 € + 50,21 € | 106,09 € + 0 € |
| Lot ouvert à zéro : semaine, drawdown | −0,696 %, 91,7 % | inchangé | −0,419 %, 88,9 % | −0,299 %, 92,9 % | inchangé |
| Exclusion : semaine, drawdown | −0,157 %, 60,6 % | +0,182 %, 63,4 % | +0,122 %, 54,6 % | +0,243 %, 64,3 % | +0,426 %, 41,6 % |
| p de Holm : marque, zéro, exclusion | 0,634 ; 0,951 ; 0,634 | 0,421 ; 0,951 ; 0,429 | 0,209 ; 0,834 ; 0,194 | 0,289 ; 0,867 ; 0,271 | 0,048 sous les trois |
| Candidate | non, sous les trois | non | non | non | non |

Sous la marque indicative, les rendements géométriques et les drawdowns sont identiques à la v1.2 : la marque nette égale l'ancienne vente à la dernière clôture. Le portefeuille compte en revanche une transaction clôturée de moins pour X1, X3 et X4.

**Attentes déclarées avant calcul.**
- D1 à D4 confirmées :
  - verdict inchangé, aucune candidate ;
  - aucun lot ouvert sur une dernière heure non cotée ;
  - verdict identique sous les trois conventions ;
  - X5 garde une p de Holm de 0,048.
- **D5 infirmée en partie.** Elle annonçait 0 lot ouvert pour X2 dans l'étude par jeton ; il y en a 1. L'attente reprenait par erreur les clôtures forcées du portefeuille. Les comptes du portefeuille sont bien ceux annoncés.

Ce résultat porte sur Binance, marché centralisé ; il ne dit rien des pools Solana.

## 4. Opportunités asymétriques : ce qui est testable avec les données autorisées

| Piste | Testable aujourd'hui ? | Donnée manquante |
|---|---|---|
| Accélération organique de la demande | **Oui, sur un marché centralisé (section 3)** | Équivalent par pool Solana |
| Plus d'acheteurs distincts | Non | Échanges signés : adresse de l'acheteur pour chaque swap |
| Croissance conjointe de la liquidité et du volume | Non | Série datée de la liquidité de chaque pool |
| Détection précoce d'un récit | Non | Archives sociales et d'actualités horodatées (non autorisées) |
| Accumulation avant un événement public | Non sans fuite | Calendrier connu à l'avance. L'achat après une cotation Binance a déjà été mesuré (#209) et n'est pas refait. |
| Flux de capitaux entre jetons | Partiellement (rotation entre les six memecoins Binance) | Non calculé ce soir : ce serait une seconde hypothèse |
| Bons portefeuilles évalués sans fuite temporelle | Non | Historique de P&L par portefeuille arrêté à la date de décision |
| Détection de volume manipulé | Non | Échanges signés, pour repérer les allers-retours d'un même portefeuille |

Aucun pool sans liquidité ni route de revente n'a été envisagé. Le veto M58 (20 000 $, une heure d'âge, aller-retour ≤ 10 %) reste la porte d'entrée.

## 5. Allocation réaliste avec 30 €

| Contrainte | Marché centralisé (Binance) | Pools Solana (simulateur et M58) |
|---|---|---|
| Frais fixes | Aucun ; 0,125 % par côté, soit 0,06 € d'aller-retour sur 24 € | 0,002 USD de réseau par échange, soit 0,13 % sur 1,5 USD |
| Coût aller-retour | 0,25 % (0,5 % en stress) | Au moins 2,6 % ; M58 admet jusqu'à 10 % |
| Revendabilité | Carnet profond | Route Jupiter à revérifier ; un tiers des nouveaux pools n'en ont pas (M56) |
| Rug | Négligeable | Perte totale possible ; un stop peut être sauté |
| Impact de marché | Négligeable à 24 € | Au moins 1 % par échange dans le simulateur |
| Positions simultanées | Une seule : deux positions de 12 € sont au plancher de 10 € dès que le capital tombe sous 25 € | Même contrainte |
| Recul depuis le sommet | 42 % à 64 % mesurés | Non mesurable |
| Immobilisation du capital | 9 % à 26 % du temps ; X5 dure 9 h en médiane | Non mesurable |

**Conséquence arithmétique.** Avec un drawdown maximal de 10 % sur 30 €, toute position qui peut tomber à zéro doit rester sous 3 €. C'est sous le plancher économique de 10 €. Avec 30 €, **aucune position memecoin Solana susceptible d'un rug n'est donc compatible avec l'objectif de drawdown**. La règle « ne jamais forcer une position » conduit ici à l'abstention.

Le simulateur Solana existant ne force aucune entrée : zéro entrée si aucun lot n'est admissible.

## 6. Données Solana manquantes et sources publiques possibles (non collectées)

**Données nécessaires**, toutes datées au point de décision :
1. OHLCV par pool, à une minute ou moins.
2. Liquidité de chaque pool au cours du temps.
3. Univers complet, pools morts et « rugués » compris, pour éviter le biais du survivant.
4. Échanges signés : acheteur, vendeur, montant.
5. Ajouts et retraits de liquidité.
6. Historique des frais de priorité.
7. Historique de la revendabilité (cotations de route).

**Sources possibles.** Les conditions sont à vérifier avant toute autorisation ; aucune n'a été interrogée ce soir.

| Source | Données | Conditions à vérifier |
|---|---|---|
| API publique GeckoTerminal | OHLCV par pool | Profondeur d'historique, quota, attribution |
| DexScreener | Instantanés courants | Aucun historique : insuffisant seul |
| Birdeye | OHLCV et échanges historiques | Clé d'API, offres payantes |
| Helius | Transactions analysées (swaps) | Clé d'API, quotas |
| RPC Solana public | `getSignaturesForAddress`, `getTransaction` | Quotas stricts, historique élagué sur les nœuds publics |
| Dune ou Flipside | Tables SQL des échanges DEX Solana | Compte, conditions d'utilisation, limites d'export |
| Bitquery | Échanges DEX Solana (GraphQL) | Clé d'API |

**Toute collecte exige l'autorisation explicite du propriétaire.** Aucun historique n'a été fabriqué.

## 7. Niveau de preuve scientifique

| Niveau | Contenu | État |
|---|---|---|
| 0 : synthétique | Calibrateur, mélanges de régimes déclarés | Ne prouve aucune rentabilité |
| 1 : historique centralisé préenregistré | Section 3, un seul calcul | X5 significative par transaction (Holm 0,048), mais drawdown hors limite, univers survivant, avantage concentré sur peu de transactions |
| 2 : observation prospective fictive | — | Non ouverte : aucune candidate |
| 3 : pools Solana réels | — | Aucune transaction observée ; historique indisponible |

**Écart à l'objectif.** +6 % par semaine ferait passer 30 € à 500 € en 48,3 semaines. Au meilleur rythme mesuré (+0,43 % par semaine), il en faudrait 662, soit environ 12,7 ans, avec un drawdown quatre fois supérieur à la limite.

## Reproduction (Windows 11, Python 3.12)

```powershell
python -m pytest tests/test_scalp_flux_memecoins.py -q
python -m sentinelle.scalp.flux_memecoins --cache data/scalp-cache --out $env:TEMP\flux-memecoins-essai.json --trials ""
python -m sentinelle.scalp.flux_memecoins --cache data/scalp-cache --out $env:TEMP\flux-memecoins-v10.json --trials "" --version 1.0
python -m sentinelle.scalp.flux_memecoins --cache data/scalp-cache --out $env:TEMP\flux-memecoins-v11.json --trials "" --version 1.1
python -m sentinelle.scalp.flux_memecoins --cache data/scalp-cache --out $env:TEMP\flux-memecoins-v12.json --trials "" --version 1.2
```

La première exécution de `flux_memecoins` utilise la version 1.3, par défaut. Les lots ouverts et le verdict sous les trois conventions figurent dans `sensibilite_du_verdict` du fichier produit.

La seconde commande télécharge les archives mensuelles vérifiées (environ 460 Mo) si elles ne sont pas en cache. Elle affiche ensuite le résumé des cinq sorties et les six tests avec leur p de Holm.
