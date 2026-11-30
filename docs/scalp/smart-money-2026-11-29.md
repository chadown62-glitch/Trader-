# Smart Money memecoin : audit, expérience SM1 et données nécessaires (29 novembre 2026)

Décision du propriétaire du 29 novembre : optimiser tout le cycle de trading memecoin, avec la Smart Money en priorité. L'objectif expérimental est de 30 € fictifs, +6 % net géométrique par semaine sur le capital total et un drawdown global de 10 % au plus.

Une seule expérience est prioritaire, et son apport marginal sera mesuré. Si les historiques sont insuffisants, les sources sont soumises au propriétaire avant toute collecte.

Cette note ne collecte rien et ne calcule rien. Simulation exclusivement ; C100 n'est pas démarré.

## 1. Audit de l'existant (`sentinelle/dmh/smart_wallets.py`, stratégie Whale Tail)

**Fonctionnement.** Le module fonctionne seulement en direct, cycle par cycle, sans aucun historique.
- **Lecture.** À chaque cycle, pour le pool évalué : ses 6 dernières signatures, puis les 3 dernières de 4 portefeuilles suivis, pris par rotation (`follow`).
- **Décodage.** Seuls les swaps **directs** Raydium AMM v4 ou CPMM, à un seul signataire, contre du SOL, sont décodés (`swap`). Sont ignorés :
  - les swaps routés par Jupiter, dont les instructions de swap sont internes ;
  - PumpSwap, Meteora et Orca.

  La part du flux memecoin ainsi perdue n'est pas mesurée ; elle est probablement majoritaire.
- **Qualification d'un portefeuille** (`profitable`). Il faut, sur 72 h pondérées avec une demi-vie de 24 h :
  - au moins 2 cycles clôturés ;
  - plus de 50 % de cycles gagnants ;
  - un gain total positif ;
  - au moins un cycle précoce gagnant (5 minutes au plus après la création du pool) sur un jeton « gagnant ». Un jeton est gagnant quand son prix a atteint 3 fois son premier prix observé, une règle causale.
- **Exclusions.**
  - Le créateur du pool et le déployeur du jeton, reconstruits à partir de la première transaction.
  - Les « revendeurs », qui revendent au moins la moitié de leur lot dans les 30 s suivant leur achat, à des portefeuilles qui les ont suivis.
- **Indépendance.** Deux portefeuilles sont indépendants s'ils ont des origines de financement distinctes : le premier transfert natif de SOL reçu.
- **Signal** (`confluence`). Au moins 2 portefeuilles qualifiés et indépendants achètent le même jeton en 120 s.

**Preuves disponibles.**
- **Synthétique** : +17,96 USD fictifs. Ce résultat est circulaire, puisque 35 % des chemins Whale Tail sont des « confluences intelligentes » par hypothèse (`MIXES`).
- **Réel** : aucun signal Whale Tail dans les passages cloud (#213).
- **Historique** : aucun.

**Écarts avec les demandes de l'axe 1**

| Demande du propriétaire | État dans le code |
|---|---|
| Découvrir les traders réellement performants | Seulement ceux vus dans les pools déjà surveillés, et seulement sur Raydium en swap direct |
| Classement dynamique sur l'historique | Classement sur 72 h glissantes, en SOL, sans normalisation des coûts ni de la taille |
| Suivi de leurs achats et ventes | `swap(tx, asset)` n'enregistre que les swaps **dans le pool évalué** : un achat d'un autre jeton par un portefeuille suivi n'est pas vu |
| Opportunités venant des portefeuilles, et pas seulement des jetons déjà découverts | **Non implémenté** |
| Rentabilité nette en suivant avec une latence réaliste | Jamais mesurée : l'ordre est exécuté à l'observation suivante, soit 6 h plus tard en cloud |
| Exclusion des manipulateurs, des développeurs et des gains non reproductibles | Créateur, déployeur et revendeurs exclus. Il n'existe aucun critère de reproductibilité : deux cycles suffisent, dont un peut porter tout le gain |

**Verdict.** Whale Tail ne peut pas être jugé aujourd'hui, et le suivi n'est pas « wallet-first ». Une expérience Smart Money testable demande un historique d'échanges **signés**, tous DEX confondus.

## 2. Ce que les sources autorisées permettent

- **RPC Solana publics** (déjà autorisés : `getSignaturesForAddress`, `getTransaction`). Il faut une requête par transaction, à 1 ou 2 requêtes par seconde. Un pool actif compte des milliers de transactions par heure. Une semaine d'un seul pool prendrait donc plusieurs jours de requêtes, sans archive garantie, et avec le seul décodeur Raydium direct. **Ce n'est pas réaliste** pour classer des portefeuilles.
- **DexScreener, GeckoTerminal, Jupiter, Rugcheck** : aucun échange signé.
- **Journal existant** : aucune transaction de portefeuille exploitable (#213).

**Conclusion.** Il n'existe aucun historique suffisant. La source nécessaire est soumise en section 4.

## 3. Expérience SM1, à préenregistrer après l'autorisation des données et avant tout calcul

**Question.** On suit les achats de portefeuilles classés uniquement sur leurs performances **passées** nettes de frais, avec une latence réaliste et la comptabilité complète. Cela rapporte-t-il un rendement net positif ? Rapporte-t-il davantage que des achats identiques déclenchés par des portefeuilles non qualifiés (apport marginal de la sélection) ?

**Données.** Échanges signés `dex_solana.trades` : `block_time`, `tx_id`, `trader_id`, jetons achetés et vendus (adresses et montants), `amount_usd`, `project`. Une ligne correspond à un segment de route ; on dédoublonne par `tx_id` et par signataire ([schéma Dune](https://docs.dune.com/data-catalog/curated/dex-trades/solana/solana-dex-trades)).

**Période.** Trois mois achevés avant la période réservée à l'évaluation unique (1er septembre au 22 novembre 2026), par exemple juin à août 2026. On classe sur une fenêtre de 30 jours, glissante par jour, et on teste le jour suivant.

**Univers daté.** Au moment du signal, sont admis les jetons ayant :
- un volume DEX d'au moins un seuil fixé sur les 24 h précédentes ;
- au moins 1 h d'âge depuis leur premier échange.

C'est une approximation de l'admission M58 : la liquidité par pool n'est pas dans la table, et cette limite est déclarée.

**Classement**, au jour d, avec les seuls échanges antérieurs à d :
- les cycles achat-vente sont clôturés par jeton, en premier entré, premier sorti ;
- le rendement net de chaque cycle est calculé avec les frais estimés.

Un portefeuille est qualifié s'il remplit toutes les conditions suivantes :
- au moins 5 cycles clôturés sur 30 jours ;
- un rendement médian par cycle positif ;
- un gain total positif ;
- **reproductibilité** : le meilleur cycle fait moins de 50 % du gain total.

**Exclusions**, fixées a priori :
- les « revendeurs » au sens du code actuel ;
- les premiers acheteurs qui revendent dans les 30 s à des portefeuilles qui les ont suivis ;
- les portefeuilles à fréquence de robot, au-delà d'un plafond d'échanges par jour ;
- les portefeuilles ayant acheté dans la première minute du premier échange d'un jeton qu'ils revendent ensuite massivement, comme approximation du développeur.

**Signal V1.** Le premier achat d'un jeton admissible par un portefeuille qualifié.

**Signal V2 (convergence).** Au moins 2 portefeuilles qualifiés distincts sur le même jeton en 10 minutes. Ce sont les deux seules variantes.

**Exécution.**
- Le suiveur achète au premier échange observé au moins **L = 60 s** après l'achat du meneur.
- Deux sensibilités sont déclarées : L = 15 s et L = 300 s. Ce ne sont pas des paramètres à optimiser.
- Coûts : la comptabilité *slice* (#214) **après sa validation indépendante**, avec le scénario de coûts du simulateur (frais de DEX, impact minimal par échange, frais réseau) et un stress à coûts doublés.

**Sortie unique.** Le suiveur vend au premier échange observé au moins L après une vente du meneur portant sur au moins la moitié de son lot. S'y ajoutent un stop à −20 % et une sortie temporelle à 72 h.

Les autres sorties de l'axe 3 ne sont comparées qu'**après** ce premier jugement, dans une expérience séparée préenregistrée.

**Témoin (apport marginal).** Pour chaque signal, on prend un achat du même jeton à moins de 10 minutes près, par un portefeuille **non qualifié**, de taille comparable. La règle d'exécution et la sortie sont les mêmes ; seule la sélection du portefeuille diffère.

**Portefeuille de 30 €.** Une position à la fois, 80 % du capital engagé, réserve de 20 %, plancher de 10 €. Rendement géométrique hebdomadaire sur le capital total ; drawdown sur l'équité marquée.

**Jugement.**
- Permutation des signes par grappes jeton × semaine, avec le compteur publié.
- Holm sur 4 tests : rendement net de V1, rendement net de V2, apport de V1 sur le témoin, apport de V2 sur le témoin.
- **Candidate à une observation prospective fictive** seulement si toutes les conditions suivantes sont remplies :
  - p de Holm < 5 % ;
  - rendement positif à coûts doublés ;
  - apport marginal positif ;
  - drawdown ≤ 10 % ;
  - rendement géométrique > 0.

Une candidate n'est pas une promotion. Aucune optimisation rétroactive.

**Ce que SM1 ne fait pas** : aucune nouvelle grille, aucun nouvel agent, aucune exécution réelle.

### 3.1 Protocole SM1 figé (29 novembre, soir)

Ce protocole fige tout ce que la section 3 laissait ouvert. Il sera recopié tel quel dans `research/scalp-v1/trials.jsonl`, avec l'empreinte du code, **après** l'autorisation de Dune et **avant** la première requête. Aucune valeur ne sera changée après la première requête.

**Objectif de référence.** Le premier palier fixé par le propriétaire le 29 novembre : +1,50 % géométrique net par semaine sur 30 €, sur le capital total réserve comprise, avec un drawdown d'au plus 10 %. C'est un repère, jamais un critère de choix des paramètres.

**Témoins.** Ils ont été harmonisés selon l'ordre de reprise du 29 novembre.

| Témoin | Rôle | Mesure publiée |
|---|---|---|
| **R2 rapide (#137)** : cassures horaires, stop suiveur, meneuses en tendance, 20 marchés | Principal | Sept. 2024 → août 2026 : +14,4 %, soit +0,13 % par semaine ; drawdown 8,9 % ; 437 transactions |
| R2 annuel (#145) : sélection annuelle hors échantillon, univers à la date | Secondaire | 2020 → 2026 : +0,42 % par semaine ; drawdown 21 % |
| CASH | Minimal | 0 % |

Le test de SM1 (août 2026) tombe dans la fenêtre de R2 rapide : la comparaison porte sur ce mois-là et sur ses semaines.

| Paramètre | Valeur figée | Raison |
|---|---|---|
| Fenêtre de classement | 30 jours glissants, recalculés chaque jour à 00 h UTC sur les seuls échanges antérieurs | Section 3 |
| Fenêtre de test | Entrées du 1er au 28 août 2026 ; sorties jusqu'au 31 août 23 h 59 UTC. Un lot encore ouvert reste ouvert, valorisé selon la convention v1.3 de #215 | La période du 1er septembre au 22 novembre reste intacte. Un mois au lieu des trois de l'exemple de la section 3, pour tenir dans l'essai de 2 500 crédits |
| Données extraites | 2 juillet → 31 août 2026 | 30 jours de classement avant le premier jour de test |
| Jetons | Mint différent de SOL/WSOL (`So11111111111111111111111111111111111111112`) et de l'USDC (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`). Échanges contre SOL/WSOL ou USDC seulement | Prix lisible en USD |
| Univers à la date | Volume ≥ 50 000 USD sur les 24 h précédant le signal ; premier échange observé au moins 1 h avant | Approximation déclarée de l'admission M58 : la liquidité n'est pas dans la table |
| Cycle de portefeuille | Par portefeuille et par jeton, un cycle va du premier achat au moment où la quantité vendue cumulée atteint la quantité achetée. Rendement du cycle = USD reçus / USD payés − 1, moins 2 × 1,3 % de coûts estimés | Coûts du simulateur : 0,3 % de frais du DEX et 1 % d'impact par échange |
| Qualification | ≥ 5 cycles clôturés sur 30 jours ; rendement médian > 0 ; gain total > 0 ; meilleur cycle < 50 % du gain total | Section 3 |
| Exclusions | Plus de 200 échanges par jour en moyenne sur 30 jours (robot) ; achat dans la première minute d'un jeton puis vente de plus de 50 % dans les 10 minutes (créateur ou sniper) ; revente dans les 30 s à des suiveurs | Fixées a priori |
| Montant minimal par échange | 50 USD pour le meneur | Écarte la poussière, réduit l'export |
| Signaux | V1 : premier achat d'un jeton admissible par un portefeuille qualifié. V2 : au moins 2 portefeuilles qualifiés distincts sur le même jeton en 10 minutes | Deux variantes seulement |
| Latence | L = 60 s ; sensibilités déclarées à 15 s et 300 s, jamais optimisées | Section 3 |
| Prix d'exécution | Prix USD du premier échange du jeton (tout signataire) au moins L après l'événement | Aucun prix inventé ; sans échange dans les 15 minutes, signal non exécutable et compté comme tel |
| Sortie | Première des trois : vente par le meneur d'au moins la moitié de son lot (exécution au premier échange après L) ; stop à −20 % (premier échange à ≤ 0,8 × l'entrée) ; 72 h | Sortie unique |
| Coûts | Comptabilité *slice* de #214, réexamen favorable de GPT Work le 29 novembre : 0,3 % de frais du DEX, 1 % d'impact et 0,002 USD de réseau par échange ; stress à coûts doublés | Simulateur |
| Témoin | Pour chaque signal, l'achat du même jeton le plus proche dans le temps, à 10 minutes au plus, par un portefeuille non qualifié de 50 à 5 000 USD ; mêmes règles d'exécution et de sortie | Apport marginal de la sélection |
| Portefeuille | 30 €, une position à la fois, 80 % engagés, plancher de 10 €, change EUR/USD du jour | Comme #215 |
| Jugement | Permutation des signes par grappes jeton × semaine ISO, B = 5 000, graine 20261129 ; Holm sur 4 tests (V1, V2, V1 − témoin, V2 − témoin) | Section 3 |
| Puissance | Moins de 30 signaux exécutables pour une variante : la variante est déclarée « non concluante », ni rejetée ni retenue | Fixé avant tout comptage |

**Requêtes Dune, rédigées et non exécutées.** Les noms de colonnes viennent du [schéma publié](https://docs.dune.com/data-catalog/curated/dex-trades/solana/solana-dex-trades). Ils seront vérifiés à l'ouverture du compte, sans lire aucune donnée.

1. **Q0, dimensionnement** (export de moins de 1 Mo) : nombre de lignes, de transactions et de signataires par mois et par `project`, sur la fenêtre extraite.
   ```sql
   SELECT block_month, project, COUNT(*) AS lignes, COUNT(DISTINCT tx_id) AS transactions,
          COUNT(DISTINCT trader_id) AS signataires, SUM(amount_usd) AS volume_usd
   FROM dex_solana.trades
   WHERE block_time >= TIMESTAMP '2026-07-02 00:00:00' AND block_time < TIMESTAMP '2026-09-01 00:00:00'
   GROUP BY 1, 2
   ```
2. **Q1, qualification** (calculée dans Dune) : cycles par portefeuille et par jeton, puis table des couples portefeuille × jour qualifiés. Seuls les couples qualifiés sont exportés.
3. **Q2, signaux et témoins** (calculée dans Dune) : une ligne par signal V1 ou V2 et par témoin. Elle porte l'heure, le prix d'entrée à L, l'heure et le prix de chaque sortie possible (vente du meneur, stop, 72 h), et les sensibilités à 15 s et à 300 s. Aucun échange brut n'est exporté.
4. **Q3, contrôle** : 100 transactions tirées au hasard parmi les signaux. Elles sont recoupées par le RPC public déjà autorisé (`getTransaction`), qui vérifie le signataire, le jeton et le montant.

Le portefeuille de 30 €, les tests et le témoin sont calculés hors de Dune, sur les exports de Q2. Les empreintes SHA-256 de chaque export sont conservées.

**Budget et arrêts**, fixés avant la première requête :
- plafond de coût par exécution réglé dans le compte, à 400 crédits ;
- arrêt et rapport au propriétaire dès que Q0 indique qu'une seule requête dépasserait ce plafond, ou que le total dépasserait 2 000 crédits sur les 2 500 de l'essai ;
- export total ≤ 25 Mo.

**Si le budget ne suffit pas**, la fenêtre de test n'est pas raccourcie après coup. Le propriétaire décide : soit une offre payante, soit l'abandon de SM1.

**Rapport.** Il donnera :
- l'avantage net mesuré par transaction et sur le capital total ;
- l'intervalle de confiance et la p de Holm ;
- la faisabilité à 30 € : plancher de 10 €, une position, frais fixes ;
- le drawdown ;
- les coûts payés ;
- l'apport marginal sur le témoin ;
- la distance à +1,50 % par semaine, et l'écart à R2 rapide, à R2 annuel et à CASH.

**Limites de SM1 confirmées avant toute collecte.**
- **Puissance faible.** Le test ne porte que sur un mois : moins de 30 signaux exécutables donnent un résultat « non concluant ». Même concluant, un mois ne valide pas une régularité hebdomadaire.
- **Coûts.** À 12 €, l'aller-retour coûte environ 2,63 %. Il faut donc un gain brut de plus de 2,6 % par transaction avant tout bénéfice. C'est l'ordre de grandeur que X5 (#218) n'a pas atteint, même sur Binance à 0,25 %.
- **Liquidité et impact non observés.** L'impact est fixé au plancher de 1 % du modèle du simulateur. Le rug et la non-revendabilité ne sont pas visibles dans la table : seul le contrôle Q3, fait par le RPC, et les vetos de M58 les approchent.
- **Faisabilité à 30 €.** Une position à la fois, 12 € engagés. Une perte totale coûte 40 % du capital, incompatible avec le drawdown de 10 % visé, d'où le stop à −20 %. Un stop peut être sauté sur un pool qui s'effondre.
- **Données dérivées.** `dex_solana.trades` est construite par Spellbook : sa date de début n'est pas publiée, et la couverture de PumpSwap n'est pas vérifiée.
- **Autorisation.** Aucune collecte sans votre accord sur le compte Dune, ses conditions et le budget.

### 3.2 Précisions demandées par la revue de GPT Work sur `003a9de`

Ces règles complètent la section 3.1 et sont figées avec elle. Elles seront recopiées dans le préenregistrement.

| Point de la revue | Règle figée |
|---|---|
| **Transactions à plusieurs segments** (version corrigée après la revue de GPT Work sur `3d74463`) | L'unité est le couple (`tx_id`, `trader_id`). **On fait le bilan net aux frontières du portefeuille du signataire, jamais la somme des segments.** Pour chaque mint, on calcule la variation nette du solde du signataire dans la transaction : les quantités reçues (`token_bought_amount`) moins les quantités cédées (`token_sold_amount`), sur tous les segments. Un intermédiaire entièrement consommé (par exemple du WSOL dans une route USDC → WSOL → jeton) a une variation nette nulle et disparaît. **Achat** : le mint du jeton a une variation nette positive, et la dépense en USD est la variation nette négative de SOL/WSOL et d'USDC, valorisée au prix USD du segment qui les cède. **Vente** : c'est l'inverse. Les frais déclarés par segment (`fee_usd` s'il existe) sont rapprochés de la différence entre les USD cédés et reçus. Un écart de plus de 2 % entre le bilan net et la somme des frais est publié et fait sortir la transaction du calcul. Une transaction qui achète et vend le même jeton (aller-retour interne) est exclue ; elle est comptée et publiée. |
| **Témoin de la règle multi-segments** | Fixé avant la collecte : une route de 100 USDC → 100 USD de WSOL → jeton, en deux segments, donne **une dépense de 100 USD**, et non de 200. La somme naïve des segments réglés en USDC ou WSOL compterait deux fois le principal. Un deuxième témoin fixe une route à trois segments avec frais : 100 USDC → 99,7 USD de WSOL → 99,4 USD de jeton, soit une dépense de 100 USD et 0,6 USD de frais rapprochés. Les deux témoins seront codés en tests avant la première requête Dune. |
| **Seuils encore qualitatifs** | « Revendeur » : un portefeuille qui revend plus de 50 % de son lot moins de 30 s après l'achat, dans plus de la moitié de ses cycles des 30 derniers jours. Robots : plus de 200 échanges par jour en moyenne sur 30 jours. Créateur ou sniper : achat dans la première minute du premier échange d'un jeton, puis vente de plus de 50 % dans les 10 minutes. Tirage de Q3 : graine 20261129. |
| **Témoin introuvable** | Le témoin est l'achat non qualifié de 50 à 5 000 USD le plus proche dans le temps, à 10 minutes au plus. En cas d'égalité, on retient le montant le plus proche, puis le `tx_id` le plus petit. Sans témoin, le signal reste dans les tests V1 et V2 mais sort du test d'apport marginal. Le nombre de signaux sans témoin est publié. Au-delà de 30 % de signaux sans témoin, l'apport marginal est déclaré « non concluant ». |
| **Provenance du change** | EUR/USD : clôture journalière de `EURUSDT` au comptant, prise dans les archives Binance déjà autorisées. Le dépôt la lit déjà ainsi (`sentinelle/costs/plan.py`, `daily_closes(archive, "EURUSDT")`). On retient la clôture de la veille de l'entrée, ce qui est causal. Hypothèse déclarée : USDT = USD. |
| **Coûts à la taille réellement négociée** | Ils sont calculés transaction par transaction, à la mise réelle convertie en USD au change de la veille ; ils ne sont pas ramenés à la mise de référence de 1,50 USD (limite de #214). Frais du DEX : 0,3 % par échange (`memecoin_simulator.DEX_FEE`, hypothèse de scénario). Impact : 1 % par échange, plancher du modèle `memecoin_simulator.value`. La liquidité du pool, qui fixerait l'impact au-delà de ce plancher, n'est pas dans la table : c'est une limite déclarée. Réseau : 0,002 USD par échange, valeur nominale du calibrateur (#214). À 12 €, l'aller-retour coûte donc environ 2,63 %. Stress : tous ces coûts doublés. |
| **Rôles** | Les options restent séparées : A est une source prospective distincte, B un contrôle de prix ; aucun de ces choix ne déclenche C100. GPT Work garde l'évaluation sur le capital total ; Claude, le signal et le dossier de provenance. |

### 3.3 Décodeur et témoins codés avant toute collecte (30 novembre)

La revue de GPT Work sur #216 demandait que les tests du décodeur soient exécutés avant la collecte. C'est fait, sans aucune donnée ni connexion : `sentinelle/scalp/sm1_decodeur.py` et `tests/test_scalp_sm1_decodeur.py`.

| Règle de la section 3.2 | Test |
|---|---|
| Témoin 1 : 100 USDC → WSOL → jeton donne une dépense de 100 USD, et non les 200 USD de la somme naïve | `test_witness_1_…` |
| Témoin 2 : trois segments, 100 USDC → 99,7 USD de WSOL → 99,4 USD de jeton, soit une dépense de 100 USD et 0,6 USD de frais rapprochés ; 0,3 USD déclarés font sortir la transaction | `test_witness_2_…` |
| Vente par une route, routes parallèles au prix moyen pondéré, regroupement par (`tx_id`, `trader_id`) | trois tests |
| Exclusions comptées : aller-retour interne, achat puis revente dans la même transaction, jeton contre jeton, cotation seule, prix absent | `test_excluded_…` |
| Témoin : achat non qualifié le plus proche à 10 minutes au plus, de 50 à 5 000 USD ; à égalité, montant le plus proche puis `tx_id` le plus petit | `test_the_witness_…` |
| Coûts à la taille négociée : environ 2,63 % pour un aller-retour à 12 € et 1,10 USD/€, le double sous stress | `test_costs_…` |

**Précision ajoutée au rapprochement des frais.** L'écart est rapporté au plus grand des deux montants, l'écart implicite et la somme des frais déclarés, avec un minimum de 0,01 USD. Au-delà de 2 %, la transaction est exclue et publiée.

**Sans changement.** Ni le protocole, ni les seuils, ni les requêtes ne changent. Le préenregistrement de SM1, avec l'empreinte de ce code, ne sera inscrit qu'après l'autorisation de Dune par le propriétaire, avant la première requête. SM1 occupera la seconde et dernière hypothèse du budget, sous réserve de la confirmation du registre par GPT Work (#219).

## 4. Source privilégiée pour SM1 : Dune (option C), à autoriser par le propriétaire

**Décision du propriétaire du 29 novembre.** L'option C (Dune) devient la source privilégiée de SM1. Les options A et B restent complémentaires. Les conditions ci-dessous ont été vérifiées sur les pages publiques de Dune le 29 novembre. Aucune requête n'a été faite et aucun compte n'a été ouvert.

**Donnée.** La table `dex_solana.trades` donne les échanges de tous les DEX Solana, routes Jupiter comprises, avec l'adresse du signataire (`trader_id`). Elle est rafraîchie environ toutes les 3 heures ([catalogue](https://docs.dune.com/data-catalog/curated/dex-trades/solana/overview), [schéma](https://docs.dune.com/data-catalog/curated/dex-trades/solana/solana-dex-trades)).

### Conditions d'accès

| Point | Condition vérifiée | Source |
|---|---|---|
| Compte gratuit | Consultation seule : ni exécution de requête ni API | [crédits](https://docs.dune.com/resources/credits-billing/how-credits-work), [facturation API](https://docs.dune.com/api-reference/overview/billing) |
| Essai | 2 500 crédits avec les fonctions de l'offre Plus ; durée de 7 ou de 14 jours selon les pages | [crédits](https://docs.dune.com/resources/credits-billing/how-credits-work), [journal des changements](https://docs.dune.com/docs/changelog.md) |
| Clé d'API | Fournie par le propriétaire dans le formulaire sécurisé de l'environnement, jamais dans la conversation ; injectée par le proxy, jamais lue par l'agent | — |
| Débit | Offre Plus : 70 requêtes/min pour les écritures et 200/min pour les lectures ; réponse 429 au-delà | [limites](https://docs.dune.com/api-reference/overview/rate-limits) |
| Conditions d'utilisation | Interdiction de contourner les limites ou les crédits. Les règles propres à l'API figurent dans un avenant séparé, non lu ici. Redistribution et usage commercial des données exportées : **non établis** | [conditions](https://dune.com/terms) |

### Coûts

| Poste | Condition vérifiée | Source |
|---|---|---|
| Exécution d'une requête | Facturée selon le calcul réellement consommé, sans prix fixe par requête. Trois moteurs : petit (délai de 2 minutes, 3 exécutions simultanées), moyen, grand (environ 2 fois la capacité du moyen, plus de crédits) | [système de crédits](https://docs.dune.com/learning/how-tos/credit-system), [FAQ tarifs](https://docs.dune.com/learning/how-tos/pricing-faqs) |
| Export des résultats par l'API | Facturé par Mo, à chaque lecture, même pour un résultat déjà lu : 10 crédits par Mo sur l'offre Analyst, 2 sur l'offre Plus. Une autre page indique 20 crédits par Mo sans offre payante | [facturation API](https://docs.dune.com/api-reference/overview/billing) |
| Prix en euros d'un crédit et allocation mensuelle de chaque offre | **Non trouvés** ; à lire sur la page des tarifs avant toute décision de budget | [tarifs](https://dune.com/pricing) |
| Maîtrise de la dépense | Plafond de coût par exécution et plafond mensuel de crédits supplémentaires, réglables par le compte | [système de crédits](https://docs.dune.com/learning/how-tos/credit-system) |

### Couverture historique et limites connues

- **Date de début de `dex_solana.trades` : non publiée.** Le flux distinct « Spot Trades » de Dune annonce un historique Solana depuis le 7 avril 2022 ([flux](https://docs.dune.com/market-data-feeds/spot-trades)). Ce n'est pas la même table. La vraie date de début s'obtient par une requête `MIN(block_date)` par `project`, qui fait partie de la collecte à autoriser.
- **PumpSwap : couverture non vérifiée.** Raydium, Orca et Jupiter sont cités. L'absence de PumpSwap dans la documentation lue ne prouve pas son exclusion.
- **Une ligne par segment de route** : il faut dédoublonner par transaction et par signataire.
- **Ni liquidité par pool ni carnet d'ordres** dans cette table. L'admission au sens de M58 (20 000 $ de liquidité) reste approchée par le volume, ce qui est une limite déclarée.
- **Le créateur du jeton et le déployeur** ne sont pas dans cette table. Les exclure demandera une autre table ou l'approximation par le comportement décrite en section 3.
- **Les données Dune sont dérivées** (Spellbook, code ouvert) : un défaut de décodage d'un DEX se propage. On contrôlera par échantillon contre le RPC public, déjà autorisé.

### Ce que le propriétaire décide

- Ouvrir le compte et accepter les conditions d'utilisation, avenant de l'API compris.
- Choisir entre l'essai seul et une offre payante (Analyst ou Plus), après lecture des tarifs.
- Fixer un budget maximal de crédits pour SM1.
- Fournir la clé par le formulaire sécurisé de l'environnement.

**Options A et B : complémentaires.**
- **A** (journal M58 densifié) constitue dès maintenant une trace prospective datée. Elle servira à contrôler, hors échantillon, ce que SM1 aurait décidé en direct.
- **B** (bougies GeckoTerminal des pools vus à l'époque) recoupe les prix tirés des échanges Dune.

**Collecte bornée proposée**, préenregistrée avant la première requête :
1. Une requête de **comptage** seule : le nombre de lignes et la taille estimée par mois pour l'univers défini. Elle sert à dimensionner le budget en crédits avant tout export.
2. L'export des seules colonnes listées, filtrées sur l'univers daté et un montant minimal par échange. L'empreinte SHA-256 de chaque fichier est conservée.
3. L'arrêt dès que le budget de crédits fixé à l'avance est atteint.

**Sans autorisation de Dune**, il reste deux voies, toutes deux faibles :
- l'option A, une accumulation prospective. Il faudrait aussi rendre le suivi « wallet-first » : lire tous les swaps des portefeuilles suivis, et pas seulement ceux du pool évalué. Ce serait un changement de code à coordonner avec GPT Work. Il faudrait des semaines avant le premier test.
- un rétrochargement par RPC public, borné à quelques pools. Il est irréaliste à l'échelle d'un classement de portefeuilles (section 2).

## 5. Coordination

- **GPT Work** : interface d'évaluation commune et métriques sur le capital total (#213). SM1 l'utilisera après sa fusion. GPT Work valide aussi la comptabilité *slice* (#214).
- **Claude** : protocole SM1 et recherche d'avantage. Aucun code de collecte avant l'autorisation du propriétaire.
