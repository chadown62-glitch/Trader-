# Historiques Solana : inventaire, options et demande d'autorisation (29 novembre 2026)

Consigne du propriétaire du 28 novembre au soir : « Nous devons maintenant résoudre le manque d'historiques Solana. »

Cette note ne collecte rien, n'ouvre aucun compte et n'ajoute aucune source. Elle établit :
- ce dont le dépôt dispose ;
- ce que chaque hypothèse memecoin exige ;
- les options, avec leurs conditions vérifiées le 28 novembre (sources citées) ;
- la décision attendue du propriétaire.

Simulation exclusivement. Aucune promotion. C100 n'est pas démarré.

## 1. Ce que le dépôt autorise déjà (`sentinelle/dmh/net.py`)

| Source autorisée | Chemins permis | Débit borné | Ce qu'elle apporte | Historique |
|---|---|---|---|---|
| DexScreener | `/latest/dex/tokens/…`, `/token-pairs/v1/…` | 1 requête/s | Instantané d'une paire : prix, liquidité, volumes et nombres d'achats et de ventes par fenêtre | **Aucun** : instantanés seulement |
| GeckoTerminal | **`/api/v2/networks/solana/trending_pools` seulement** | 0,12 requête/s ; refus mesurés au-delà d'environ 9 requêtes/min (M56) | Univers des pools en tendance | Aucun dans le chemin permis |
| Jupiter | Cotation de route, recherche de jeton, prix | 0,5 requête/s | Revendabilité et coût d'un aller-retour au moment présent | Aucun |
| Rugcheck | Rapport par jeton | 0,5 requête/s | Veto anti-arnaque | Aucun |
| RPC Solana publics (`api.mainnet-beta.solana.com`, publicnode) | Lecture seule, dont `getSignaturesForAddress` et `getTransaction` | 1 à 2 requêtes/s | Transactions signées d'une adresse | Partiel : les nœuds publics ne garantissent pas l'archive, et il faut une requête par transaction |

**Observations Solana déjà enregistrées.**
- Journal cloud cumulatif, avec un passage toutes les 6 h. GPT Work l'a inventorié dans #213 pour le passage 46182940515 : 60 cotations, 18 jetons, 15 cycles, aucun signal, aucune transaction.
- Mesures M56 : 127 nouveaux pools, aucun ne passe le veto.
- Mesure M58 du 20 novembre : 16 pools vus, 4 examinés, 3 retenus.

**Conclusion.** Il n'existe aucun historique qui permette de juger une stratégie sur des pools Solana. Quinze cycles espacés de 6 heures ne contiennent ni trajectoire de prix exploitable, ni transaction.

## 2. Ce que chaque hypothèse exige

| Hypothèse (décision du 28 novembre) | Donnée nécessaire, datée au point de décision |
|---|---|
| Accélération organique de la demande | Volume et achats/ventes par pool, à 5 minutes ou moins |
| Davantage d'acheteurs distincts | **Échanges signés** (adresse de l'acheteur) |
| Liquidité et volume en hausse conjointe | Série datée de la liquidité de chaque pool |
| Accumulation avant un événement public | Échanges signés et calendrier connu à l'avance |
| Flux de capitaux entre jetons | Échanges signés de plusieurs pools |
| Bons portefeuilles sans fuite temporelle | Historique des gains par portefeuille, arrêté à la date de décision |
| Détection de volume manipulé | Échanges signés (allers-retours d'un même portefeuille) |
| Sorties préenregistrées, allocation à 30 € | Trajectoire de prix et de liquidité après l'entrée, et revendabilité |
| Univers sans biais du survivant | Liste datée des pools observables, morts et « rugués » compris |

## 3. Options

### Option A — sans nouvelle source : densifier le journal existant (prospectif)

- **Principe.** Faire tourner le passage existant (`memecoin_cloud_runner`, chaîne M58) à une cadence plus serrée que 6 heures.
- **Ce qui est enregistré à chaque cycle**, pour chaque pool de la liste en tendance, y compris ceux qui disparaîtront : l'instantané DexScreener, l'aller-retour Jupiter et le rapport Rugcheck.
- **Ce qui ne change pas** : les hôtes, les chemins et les débits.
- **Apport.** Un historique honnête et daté, sans biais du survivant, qui croît de jour en jour.
- **Limites.**
  - Rien avant la date de démarrage.
  - Ni échanges signés ni série OHLCV complète.
  - Un mois de collecte est nécessaire avant tout test sérieux.
- **Où l'exécuter.** Sur le PC Windows du propriétaire, avec le travailleur local existant. Sur GitHub Actions, une cadence de 10 minutes représenterait environ 144 passages par jour, avec l'installation des dépendances à chaque passage : à chiffrer selon le quota du dépôt avant de choisir cette voie.
- **Décision demandée :** la cadence et le lieu d'exécution. Aucune source nouvelle.

### Option B — même fournisseur, nouveau chemin : bougies GeckoTerminal des pools que nous avons vus

- **Principe.** Ajouter à la liste blanche le seul chemin des bougies d'un pool (`/api/v2/networks/solana/pools/{adresse}/ohlcv/{minute|hour|day}`), avec le débit déjà mesuré (≤ 9 requêtes/min).
- **Univers.** Les pools que nos propres journaux et mesures (M56, M58, passages cloud) ont observés **à l'époque**, ce qui exclut tout choix a posteriori. S'y ajoutent, à partir de l'autorisation, les pools en tendance relevés par l'option A.
- **Conditions vérifiées.**
  - API publique sans clé.
  - Jusqu'à 1 000 bougies par requête, et pagination vers le passé ([guide GeckoTerminal](https://apiguide.geckoterminal.com/llms-full.txt), [référence OHLCV](https://docs.coingecko.com/reference/pool-ohlcv-contract-address)).
  - Plafond public de 30 requêtes/min selon l'ancien guide ; nos mesures M56 ont vu des refus au-delà d'environ 9 ([FAQ GeckoTerminal](https://apiguide.geckoterminal.com/faq), [accès sans clé](https://docs.coingecko.com/docs/keyless-public-api)).
- **Conditions non vérifiées.**
  - Profondeur d'historique accessible sans clé. L'offre Demo de CoinGecko annonce un an ([tarifs](https://www.coingecko.com/api)).
  - Exigence d'attribution.
- **Apport.** La trajectoire prix-volume des pools réellement observés. Elle permet de tester les sorties et l'accélération de la demande au niveau du pool.
- **Limites.**
  - Ni liquidité par bougie ni échanges signés.
  - Petit univers (quelques dizaines à quelques centaines de pools), donc une puissance statistique faible.
- **Décision demandée :** l'autorisation d'une collecte bornée, préenregistrée avant toute requête. Le protocole proposé est en section 5.

### Option C — compte et crédits : échanges signés Dune (`dex_solana.trades`)

- **Données.** Échanges de tous les DEX Solana, avec l'adresse du signataire, rafraîchis environ toutes les 3 heures ([catalogue Dune](https://docs.dune.com/data-catalog/curated/dex-trades/solana/overview)).
- **Seule option qui couvre** les acheteurs distincts, les portefeuilles sans fuite temporelle, la manipulation de volume et un univers complet, pools morts compris.
- **Conditions vérifiées.**
  - Essai de 2 500 crédits ; sa durée est annoncée à 7 ou à 14 jours selon les pages.
  - Ensuite, l'offre gratuite ne permet ni requête ni API.
  - L'export coûte environ 20 crédits par Mo, soit près de 125 Mo pour tout l'essai ([crédits](https://docs.dune.com/resources/credits-billing/how-credits-work), [facturation API](https://docs.dune.com/api-reference/overview/billing), [journal des changements](https://docs.dune.com/docs/changelog.md)).
- **Exige du propriétaire :**
  - l'ouverture d'un compte et l'acceptation des conditions d'utilisation ;
  - une clé d'API, à saisir dans le formulaire sécurisé de l'environnement et jamais dans la conversation ;
  - un budget s'il faut aller au-delà de l'essai.

### Autres sources examinées (non recommandées pour l'instant)

| Source | Conditions trouvées | Raison |
|---|---|---|
| Birdeye | Clé requise ; offre gratuite d'environ 30 000 unités par mois, soit quelques centaines d'appels de bougies ([documentation](https://docs.birdeye.so/docs/data-accessibility-by-packages), [coût par appel](https://docs.birdeye.so/reference/compute-unit-cost)) | Volume trop faible sans offre payante |
| Bitquery | L'essai ne couvre que le temps réel ; l'historique demande une option payante, et les échanges bruts ne remontent qu'à environ 30 jours par l'API ([documentation Solana](https://docs.bitquery.io/docs/blockchain/Solana/historical-aggregate-data/), [échanges individuels](https://docs.bitquery.io/docs/API-Blog/solana-individual-trades-history-api/)) | Payant |
| Helius | `getTransactionsForAddress` réservé aux offres payantes ([crédits](https://www.helius.dev/docs/billing/credits)) | Payant |
| Flipside | Tables `ez_dex_swaps` ; accès API annoncé comme payant, et accès gratuit par Snowflake Marketplace annoncé en 2025, non confirmé ([table](https://docs.flipsidecrypto.xyz/blockchain-data/solana/defi/ez-dex-swaps), [notes de version](https://docs.flipsidecrypto.xyz/support/release-notes/2025/05-29-release-notes)) | Conditions incertaines |
| RPC Solana public (déjà autorisé) | Pas d'archive garantie ; une requête par transaction ; débit borné | Irréaliste pour un pool actif : des milliers de transactions par heure |
| DexScreener (déjà autorisé) | Instantanés seulement, sans bougies historiques ([référence](https://docs.dexscreener.com/api/reference)) | Couvert par l'option A |

## 4. Recommandation

**Décision du propriétaire du 29 novembre.** L'option C (Dune) est la source privilégiée de SM1. Ses conditions d'accès, ses coûts, sa couverture historique et ses limites sont documentés dans `smart-money-2026-11-29.md`, section 4. Les options A et B restent complémentaires. La recommandation initiale ci-dessous est conservée telle quelle.

1. **Option A dès votre accord.** Elle n'ajoute aucune source et commence enfin à constituer un historique daté et sans biais du survivant.
2. **Option B si vous l'autorisez.** C'est le seul raccourci sans compte ni clé. Il reste limité aux prix et volumes des pools que nous avons vus, ce qui donne une puissance faible.
3. **Option C seulement si vous acceptez un compte et un budget.** Elle seule permet de tester les pistes qui demandent des échanges signés : acheteurs distincts, portefeuilles, manipulation de volume.

Tant qu'aucune option n'est autorisée, rien ne sera collecté.

## 5. Protocole proposé pour l'option B (à préenregistrer avant toute requête)

- **Univers figé avant la collecte.** Les adresses de pools présentes dans nos journaux et mesures datés, avec leur date de première observation. La liste et son empreinte SHA-256 sont publiées avant la première requête.
- **Fenêtre.** Les bougies de 5 minutes, de 72 heures avant à 72 heures après la première observation de chaque pool.
- **Budget.** Au plus 9 requêtes par minute et un nombre total de requêtes fixé à l'avance ; arrêt au premier refus répété.
- **Intégrité.** L'empreinte SHA-256 de chaque réponse est conservée ; une réponse manquante est indisponible, jamais reconstituée.
- **Usage.** Une seule hypothèse, préenregistrée après la collecte et avant tout calcul. Aucune nouvelle grille de stratégies.
- **Identification.** Agent utilisateur `sentinelle-simulation`, sans aucune donnée personnelle.
