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
