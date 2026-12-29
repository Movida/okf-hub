# Journal des changements

Format inspiré de [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/).
Le projet suit la version de la spécification qu'il implémente : `bundle-spec 0.1`.

## [Non publié]

### Modifié — un rejet porte un code (rév. 4.12, § 6.2)

- **`okf-review`** refuse un rejet sans `code` : `doublon`, `sans-source`,
  `sans-parade`, `secret`, `hors-perimetre`, `inexact` ou `autre`. Un plan de rejet
  écrit avant ce changement est à compléter ; le refus donne la liste.
- Le code s'écrit dans `rejection-code`, à côté de `rejection-reason` ;
  `kb_proposal_status` et l'interface web le rendent. Les rejets passés restent
  sans code.

### Ajouté — recevoir des notes d'un canal (rév. 4.11, § 4.6.f)

- **`okf-hub --scope shared receive`** : une note JSON par ligne sur l'entrée, un
  verdict par note sur la sortie (`deposited`, `already`, `refused`, `failed`).
  Un script de l'opérateur y branche sa file ou son courrier ; le hub ne connaît
  pas le canal. Gardes de `publish` avant tout commit, un commit par note, bases
  partagées seulement.
- Une note qui ne nomme pas sa base est rangée par un appel à `claude`, un seul
  pour toutes, sans outil, dont la réponse est vérifiée contre la liste.
- Une note rejouée ne crée rien : sa clé est dans la proposition
  (`received-from`), cherchée en attente, acceptée et rejetée. Si une base
  partagée est illisible, les notes qui ne nomment pas leur base attendent.
- `receive-max-notes` (défaut 20) borne les dépôts d'un passage.
- `authenticated-by` (spécifié en rév. 4.9) est écrit par cette commande, rendu
  par `kb_proposal_status` et `okf-review inventory`, et repris en trailer
  `Authenticated-By:` au dépôt, à la réconciliation et à la résolution.

### Corrigé — un dépôt en échec ne laisse plus de fichier

- `kb_propose` : quand le commit échoue, le fichier de la proposition est retiré.
  Il restait dans `pending/`, et une nouvelle tentative le doublait.

### Sécurité — le conteneur de développement ne reçoit plus les identifiants du poste

- `devcontainer.json` coupe l'agent SSH et le relais d'identifiants git que VS Code
  transmet d'office : le conteneur ne pousse plus que par ses deploy keys. Un
  conteneur existant se reconstruit (« Rebuild Container ») pour en tenir compte.

### Sécurité — okf-ranger confiné à la base partagée qu'il range

- La session lancée sur une base de `shared-bases` ne lit plus que cette base, la
  skill `kb-review` et son dossier de plans (spec § 7.1 étape 5 bis : une revue
  des bases partagées ne lit jamais une base privée).
- **`OKF_REVIEW_BASE`**, posée par `okf-ranger` : `okf-review` refuse toute autre
  base, un autre `--hub-root`, `verify` avec `--keep` ou `--workdir`, et un
  `--plan` hors du dossier courant.
- Les réglages et les serveurs MCP de l'opérateur ne s'ajoutent plus aux
  permissions de la session, pour toutes les bases.
- `bin/okf-*` ne cherchent plus de module Python dans le dossier courant.

### Corrigé — revue du code du 24/12

- **`okf-hub catalog retire`** ne détruit plus un travail local sans le dire :
  fichier modifié ou non suivi, `git stash`, commit resté sur une autre branche,
  base sans dépôt git, état git illisible. `--force` passe outre. Il refuse aussi
  un nom qui n'est pas celui d'une base (vide, `..`, `.copies`).
- **`okf-hub catalog import`** : un clone hors délai ne laisse plus de base
  partielle.
- **`okf-hub publish`** : les gardes lisent aussi les chemins accentués ou de
  fichiers vides, les fichiers binaires, et ce qui suit un séparateur de ligne
  inhabituel ; seul ce qui a été contrôlé est poussé, même si un commit arrive
  entre-temps.
- **`okf-review resolve`** : un commit qui échoue défait ses écritures, et une
  résolution jamais commitée n'est plus sautée comme déjà faite. `append` avec
  `section` est refusé, au lieu d'ajouter en fin de fichier.
- **`okf-ranger`** : une proposition ou une règle arrivée pendant la session n'est
  plus notée comme examinée.
- **`okf-hub setup`** signale une entrée Claude Code restée sur un autre clone, et
  garde les permissions de la config de Claude Desktop.
- **Réplique** : l'élagage d'une base ne touche plus aux copies d'une autre dont
  le nom commence pareil.
- **Lecture** : un lien symbolique de fichier ne fait plus entrer un document
  extérieur au corpus ; une date impossible (`2026-02-30`) ne fait plus échouer
  kb_search ni la découverte ; du code en ligne à triple accent grave n'ouvre
  plus de bloc ; la facette Provenance filtre sur le champ de chaque base.

### Corrigé — okf-ranger ne rejoue plus une escalade inchangée

- Une proposition laissée à l'humain restait au-dessus du seuil d'ancienneté :
  chaque passage horaire rouvrait une session pour la laisser de nouveau (vu
  15 fois en 29 h sur deux propositions). Après une session menée à son terme,
  l'empreinte de ce qui reste (propositions et règles de la base) est notée dans
  `.okf-ranger.json`, à la racine du hub ; tant qu'elle ne change pas, aucune
  session. Un ajout, une retouche ou un changement de gouvernance la rouvre ;
  `--sans-seuil` l'ignore.

### Modifié — le relecteur, auteur des résolutions (rév. 4.10, § 4.4.e, § 7.2)

- Un commit de résolution a pour **auteur** le relecteur, la valeur de
  `Reviewed-By` (`human:…`, un nom, ou `agent:<id>`), adresse `review@local` ;
  le **committer** reste `okf-hub <hub@local>`. `git log --author=agent:` liste
  ce qu'aucun humain n'a confirmé. Les autres commits (dépôt, réconciliation,
  vues) gardent `okf-hub` pour auteur.
- Le sujet du commit de vues (`resolve --checks`) compte tous les plans de
  l'appel, déjà résolus compris : « après 0 résolution(s) » ne s'affiche plus
  pour des vues bien réelles, quand une revue a résolu sans `--checks` puis
  relancé avec.

### Modifié — descriptions d'outils sous la limite d'un client (§ 5.1)

- `kb_list`, `kb_search` et `kb_propose` énumèrent les bases dans leur
  description par `tools.common.enumerer_bases` : forme complète (nom, titre,
  objet) tant qu'elle tient sous 4 000 caractères, sinon forme courte (nom et
  titre, ce que demande le § 5.1), l'objet restant dans la sortie de
  `kb_list`. Avec huit bases à l'objet plafonné, Claude Code coupait ces
  descriptions à 4 096 caractères : les dernières bases perdaient leur objet,
  et dans `kb_propose` leur marque de dépôt public. La marque est gardée dans
  les deux formes.

### Ajouté — une instance servie en HTTP, mode local (rév. 4.9, § 4.4.f, § 4.7)

- **`okf-hub --transport http`** : la même instance que celle de stdio — mêmes
  outils (`kb_propose` et `kb_hub_rescan` compris), mêmes sorties, même
  périmètre —, servie en MCP streamable HTTP sur `/mcp`, sans session et sans
  notification. Un processus permanent, quel que soit le nombre de clients :
  fin des instances stdio qui s'accumulent derrière une passerelle qui ne
  ferme pas ses sessions. stdio reste le défaut.
- **Clé `http`** de `hub-config.local.yaml` : `host` (127.0.0.1), `port` (8079),
  `trusted-proxies` (bouclage). Mode local : aucune authentification, seuls les
  pairs de `trusted-proxies` sont admis — une passerelle dans un autre conteneur
  s'y nomme —, `Origin` validé à chaque requête (rebinding DNS), aucune autre
  route que `/mcp`, `POST` seul. Les clés du mode équipe sont refusées : c'est
  l'étape suivante.

### Modifié — le cooldown du re-scan ne retient pas une base arrivée (rév. 4.9, § 4.4.c)

- `HubServer._silent_rescan` re-scanne malgré le cooldown quand les entrées de
  `bases-dir` ont changé depuis le dernier parcours (noms, cibles des liens :
  `registry.signature_bases_dir`, déjà celle de la réplique, qui n'en tient plus
  de copie). Le cooldown d'une instance HTTP vaut pour tous ses appelants : le
  re-scan d'`UNKNOWN_BASE` consommé par l'un rendait l'erreur à l'autre. Un
  appelant dont le re-scan reste retenu attend le parcours en cours.

### Ajouté — un seuil pour okf-ranger

- **`ranger-min-pending`** (5) et **`ranger-max-wait-hours`** (24), clés de
  `hub-config.local.yaml` : lancé chaque heure, `okf-ranger` n'ouvre une session
  sur une base que si ce nombre de propositions y attend, ou si la plus ancienne
  attend depuis ce nombre d'heures ; sinon il sort sans modèle. `--sans-seuil`
  rétablit le lancement dès une proposition.

### Corrigé — publier vers une réplique qui refuse la lecture par git

- **`okf-hub publish`** ne tire plus rien de la réplique : ce qu'elle a déjà se
  lit dans son annonce de réception (`git push --dry-run --porcelain`). Une
  réplique qui ne sert que la poussée, la lecture passant par son MCP et sa
  visibilité, refusait le `git fetch` préalable : la publication s'arrêtait sur
  « injoignable » avant les gardes. Elle n'a plus besoin que du droit de pousser.

### Ajouté — ranger sans humain

- **`bin/okf-ranger`** : lance la revue en mode agent (`claude -p`, skill
  `kb-review`) sur chaque base de `agent-review` qui a des propositions en
  attente, sous des permissions fixes : lecture du hub, `bin/okf-review` seul,
  écriture dans un dossier de plans jetable. De quoi le lancer d'une tâche
  planifiée.
- **`OKF_REVIEW_AGENT`** : posé, `okf-review` ne résout qu'en mode agent sous cet
  identifiant et refuse `reconcile --apply`.

### Ajouté — revue en mode agent (rév. 4.8, § 7.1 étape 5 bis)

- **`okf-review resolve --agent <id>`** : résolution sans confirmation humaine,
  pour une base qui déclare `governance.review: agent` et que l'opérateur inscrit
  dans `agent-review`. Règles fixes vérifiées avant la première résolution :
  gouvernance, profil et manifeste hors d'atteinte ; aucun document vidé ; dans
  une base partagée, ajouts seulement (hors champs de fraîcheur) et sources
  reprises. Trailer `Reviewed-By: agent:<id>`.
- **Skill `kb-review`** : étape 5 bis, escalades en une seule liste.

### Ajouté — les données d'une fiche (rév. 4.8, § 3.5, § 5.8)

- **Profil, clé `data`** : une section déclarée porte un bloc de données, tableau
  markdown ou bloc `yaml` (liste d'objets), colonnes attendues facultatives.
- **`kb_find`, paramètre `select`** : `{fields, data}` rend, pour chaque document
  retenu, les champs du frontmatter et les lignes des blocs nommés, en sortie
  structurée, avec leurs avertissements ; le texte ne donne que les effectifs.
  Plafond transverse appliqué aux lignes.

### Ajouté — la réplique en lecture (rév. 4.8, § 4.6.d)

- **`okf-hub replica`** : sert les bases partagées en MCP sur HTTP (`/mcp`),
  outils de lecture seulement, derrière un proxy inverse ; visibilité par base
  d'après l'identité transmise, une base fermée se répondant comme une absente ;
  `kb_list` donne la date de chaque copie ; `propose-hint` dans les
  instructions. Clé `replica` de `hub-config.local.yaml`.
- **`okf-hub replica receive <base>`**, pour le hook `post-receive` : clone
  neuf, bascule atomique du lien servi, deux copies gardées.
- **`HubServer`** : `outils` et `_registre_pour(ctx)` ouvrent le même mécanisme
  d'appel à la réplique ; `Registry.vue(noms)`.

### Ajouté — publier une base partagée vers sa réplique (rév. 4.8, § 4.6.c)

- **`okf-hub publish <base> [--dry-run]`** : pousse une base de
  `shared-bases` vers le remote `publish-remote` (défaut `replica`), en avance
  rapide seulement.
- **Gardes avant tout envoi** : la garde de confidentialité (termes privés moins
  les noms des bases partagées) et un détecteur de secrets (formats connus,
  valeur affectée à un nom de secret, `secret-patterns`) sur les contenus
  ajoutés, chemins, auteurs et messages des commits qui partent. Le refus donne
  commit, fichier, ligne et règle, jamais la valeur.

### Ajouté — niveau d'une base et périmètre d'une instance (rév. 4.8, § 4.6.a-b)

- **`shared-bases`** (`hub-config.local.yaml`) : les bases partagées, par
  `name`. Toute autre base est privée.
- **`okf-hub --scope shared|private`** : l'instance ne découvre que les bases
  de ce niveau ; une base hors périmètre se répond comme une base absente, et
  le rapport de découverte ne la nomme pas. Sans l'option, rien ne change.
- **Garde de confidentialité** : les noms des bases privées restent des termes
  privés même pour une instance qui ne les voit pas.

### Spécification — rév. 4.8 : bases privées et partagées, réplique, mode agent

- **Niveau d'une base** : privée par défaut, partagée si l'opérateur l'inscrit
  dans `shared-bases` (`hub-config.local.yaml`), jamais dans la base. Une
  instance `--scope shared|private` ne connaît que son niveau (§ 4.6).
- **Publication** : `okf-hub publish <base>` pousse une base partagée vers sa
  réplique, après la garde de confidentialité et un détecteur de secrets, en
  avance rapide seulement (§ 4.6.c).
- **Réplique** : `okf-hub replica` sert les bases partagées en MCP sur HTTP, en
  lecture seule, avec visibilité par base d'après l'identité transmise par un
  proxy de confiance ; copies remplacées atomiquement à chaque réception
  (§ 4.6.d, § 5 bis.4).
- **Revue en mode agent** : deux clés (manifeste `review: agent` et
  `agent-review`), règles fixes vérifiées par `okf-review resolve --agent`,
  ajouts seulement dans une base partagée, escalade du reste ; trailer
  `Reviewed-By: agent:<id>` (§ 7.1 étape 5 bis, § 7.2).
- **Données d'une fiche** : blocs de données déclarés au profil (`data`), et
  projection `select` de `kb_find` dans la sortie structurée ; noyau commun
  proposé par le template (§ 3.5, § 5.8, § 9).
- **Prévu** : recherche par le sens (`kb_search`, mode `semantic`), après une
  mesure comparative (§ 10.3).

Texte seulement : le code suit, une PR par changement.

### Modifié — la fusion de frontmatter recopie les lignes non ciblées

- **`okf-review`, `edits[].frontmatter`** : ruamel n'émet plus que les champs
  ciblés ; tout le reste du bloc est recopié de la source, par lignes entières,
  aux bornes que donne le composeur. Un frontmatter valide que ruamel ne
  reproduit pas au caractère près — `generated: { by: …, at: … }`, la notation
  d'OKF (§ 13.1), une valeur alignée `a:   1`, une indentation inhabituelle —
  était refusé (« normalisation résiduelle ») : il est accepté, et ses lignes
  non ciblées restent telles quelles. Décision du propriétaire du 2026-11-08 :
  OKF n'exige qu'un YAML valide, le hub doit accepter toute fiche OKF valide
  sans la réécrire. Écart consigné dans `ARCHITECTURE.md` § 5.4.
- **Garde** : un contrôle de plus, par deux découpages indépendants de la
  source et du résultat, exige que tout ce qui n'est pas le corps d'un champ
  ciblé soit identique ligne à ligne. Il couvre une ligne vide supprimée dans
  l'épilogue du bloc, que la comparaison par champ ne voyait pas. Les autres
  contrôles sont inchangés.
- **Mesure** : 682 fusions sur les cinq bases installées, résultat identique à
  l'octet près ; 38 pages normalisées à la main le 2026-10-25, reprises dans
  leur version d'avant : 76 fusions refusées avant, 76 acceptées après, chaque
  fichier intact à la ligne ajoutée près.

### Corrigé — la suite ne se chargeait plus en Python 3.11

- **`lecture/profil.py`** : sept champs des dataclasses du profil prenaient
  pour défaut un `MappingProxyType({})` partagé. Python 3.11 le tient pour un
  défaut mutable, faute de `__hash__`, et refuse la classe dès l'import
  (`ValueError: mutable default <class 'mappingproxy'>`) ; 3.12 l'accepte. La
  CI était rouge en 3.11 depuis le 29/10/2026. Les défauts passent par
  `field(default_factory=…)`, qui rend le même objet vide figé, comme
  `web/acces.py` le faisait déjà.

### Ajouté — les propositions en attente, visibles avant la revue (spec rév. 4.7)

- **`kb_search` : `include_pending`** (faux par défaut). Cherche aussi dans
  `proposals/pending/` des bases visées, par la même recherche que le corpus.
  Ce qui n'est pas revu passe après ce qui l'est : les propositions ne prennent
  que ce que le corpus laisse de `max_results`, et viennent après tous ses
  résultats, sous le même plafond de sortie ; chacune est marquée « non
  intégré », avec son id, son type, son objet et sa date de dépôt, et ses
  extraits ne portent que sur son corps. Sans l'option, la sortie ne change pas
  d'un octet. Seconde exception, en lecture seule, à la liste d'exclusions du
  § 5.2, confinée par `Base.proposal_files` comme `kb_proposal_status`.
- **`kb_list`** : la date de la plus ancienne proposition en attente de chaque
  base, à côté de leur nombre.
- **Explorer** : les propositions en attente y sont cherchées par le même moteur
  que `kb_search` — une expression ripgrep n'y est plus refusée comme
  « syntaxe Python » —, et la page donne l'appel MCP correspondant.
- La description de `kb_propose` renvoie à `kb_search` avec `include_pending`
  pour vérifier un doublon avant dépôt.
- Version 0.3.1.

### Corrigé — relevé sur le premier profil de base réel

- **Vue `freshness`** : une fiche dont la provenance exige une preuve, sans
  aucune date de source, disparaissait de la vue dès que son dernier commit
  était plus récent que `older_than_months`. Elle est listée « sans date de
  source » quel que soit le seuil, qui ne vaut que pour une date déclarée.
- **`kb_find`** : la description de `section` nomme tous les rôles, `gaps`
  compris, tirés de la liste du code ; un type que le profil déclare et
  qu'aucun document ne porte est dit tel, au lieu d'un rappel des types
  présents qui le faisait passer pour une faute de frappe.

### Corrigé — deux messages qui égaraient

- **Troncature de `kb_list`** : elle conseillait « kb_list par base », un
  paramètre qui n'existe pas. Elle donne le nombre de listes omises et les
  deux voies qui existent : `kb_search` avec `include_pending` sur le sujet,
  `kb_proposal_status` avec `submitted_by`.
- **`NOT_FOUND` de `kb_read` sur un chemin préfixé par `corpus-dir`**
  (`knowledge/x.md` au lieu de `x.md`, recopié d'une arborescence de
  `GOVERNANCE.md`) : il rangeait le document parmi les fichiers « source ou de
  travail, hors du corpus ». Il dit maintenant que le préfixe est en double et
  donne le chemin à passer, vérifié par la même résolution confinée.

### Ajouté — ce que la structure permet de déduire (spec rév. 4.6)

- **`kb_find`** : `query` (le texte comme critère, en ET strict), `links_to_depth`
  (impact jusqu'au 3e degré), `upstream_changed` (cite un document d'une autre
  base modifié depuis), `sort` (pertinence, ancienneté, citations, priorité de
  ré-audit).
- **Explorer** : recherche et critères réunis sur une page, répartition du
  résultat cliquable, critères retirables, même requête en MCP ; les
  propositions en attente y sont cherchées, marquées non revues. `/trouver` et
  `/recherche` y redirigent.
- **Fiche** : dérive amont, impact par degré, histoire (propositions intégrées,
  commits, propositions en attente qui la nomment). **Base** : fiches piliers,
  fiches à relire. **Pages** : gouvernance, manques, chronologie par semaine,
  état (découverte, dépôts, journal regroupé), à propos. Rôle de section `gaps`.
- Un filtre incompris est signalé en tête de page au lieu d'être ignoré.
- Interface retravaillée : hiérarchie typographique et rôles de couleur, une
  couleur par base partout, accueil en cartes avec l'aiguillage que plusieurs
  descriptions répétaient sorti à part, boîte unique des propositions en
  attente, saut Ctrl+K, voyant de santé, onglets à compteurs, graphe coloré et
  survolable, chronologie avec carte d'activité et événements regroupés.
- Relecture du 29/10 : la page d'une **proposition** montre ses relations aux
  autres (une correction en attente se lit avant de trancher), la fiche qu'elle
  vise et les fiches proches, la précédente et la suivante (J/K), et les
  commandes de revue à copier ; la boîte range les corrections sous ce qu'elles
  corrigent. La page d'une **fiche** a un sommaire collant, des permaliens, deux
  dates (fraîcheur et dernier commit), les propositions qui la contestent en
  tête et ses liens en bas. Le **saut** propose des candidats classés quand rien
  n'est unique ; l'**Explorer** classe toutes les bases ensemble, titre exact
  d'abord. Le **voyant** passe au rouge sur une synchronisation remote en échec
  dans les 24 heures, et affiche sa raison. Vocabulaire unifié (« à trancher »,
  « à revérifier », fiches partout) et glossaire ; palette des bases sans ambre
  ni rouge, bases du hub en gris ; en-tête collant ; journal git lisible.
- Relecture du 29/10, suite : **palette Ctrl+K** (fenêtre qui affiche pendant la
  frappe les bases, fiches et propositions qui répondent, en lisant la page
  `/aller` servie) ; voyant **à surveiller**, non plus rouge, sur une
  synchronisation en échec, avec cause et remède sur la page d'état ; une
  **forme** de pastille par base et un cyan à la place de l'aqua, que le vert
  rendait indiscernable en sombre ; accueil sans appel à l'action impossible,
  compteurs à traiter en ambre partout, ordre des cartes au choix, aiguillage en
  **arbre de décision** ; boîte groupée par jour, sur une page, identifiants à
  copier ; Explorer aux critères repliés ; chronologie dont la luminosité suit
  l'activité en sombre, jours à venir distincts, sujets de commit lisibles ;
  graphe à l'épaisseur absolue et marquée, étiquettes écartées, légende
  dessinée ; fil d'Ariane depuis « Bases » ; mêmes comptes de fiches citantes
  partout ; dossiers paginés (une page de 891 Ko ramenée à 73 Ko) ; texte de
  13 px au moins.
- Relecture du 29/10, fin : chiffres cliquables soulignés, voyant en badge qui
  compte ses points, glossaire en pied de page et termes liés à leur définition,
  code jamais sous 13 px ; dates en un seul format, relatives sous sept jours
  avec la date exacte au survol ; descriptions coupées à une fin de phrase ;
  corrections repliées sous ce qu'elles visent et en-tête collant dans la boîte ;
  aiguillage et bases du hub repliés ; commande de revue à copier sur chaque
  carte ; puces de la chronologie à la couleur de leur sorte.

### Ajouté — consultation (spec rév. 4.5)

- **`kb_find`** : les documents d'une ou plusieurs bases par critères
  structurés — type, tags, champs (valeur, présence, absence), présence ou
  absence d'une section par titre ou par rôle, sous-chemin, documents qui en
  citent un autre (entre bases compris), ancienneté — ou leurs effectifs
  (`count_by`). Le total par base est toujours exact : **zéro est une réponse**,
  qui établit une absence en un appel ; un `type` introuvable partout rappelle
  les types présents. Sortie structurée (`structuredContent`) en plus du texte.
- **`okf-hub web`** : interface de consultation dans un navigateur, en lecture
  seule (toutes les routes en `GET`, aucune écriture). Bases, corpus, documents
  rendus avec sources et liens entrants et sortants, recherche, `kb_find` en
  formulaire avec effectifs, vues déclarées, propositions, journal, graphe des
  bases. Mode local (bouclage) ou mode équipe derrière un proxy inverse
  (`identity-header`, `trusted-proxies`, `visibility`).
- Interface : graphe sans croisement (disposition cherchée, arcs étiquetés),
  alerte sur les références qu'aucun `cites` ne couvre avec la déclaration à
  écrire ; recherche en extraits lisibles, paginée, avec total ; formulaire
  Trouver aidé (suggestions, exemples) ; recherche dans l'en-tête ; 404 qui
  suggère la bonne adresse ; propositions paginées.
- **Profil de base** : le `schema.yaml` étendu, rétrocompatible — rôles de
  champ et de section, types, facettes, vues (spec § 3.5).
- **`cites`** dans le manifeste et références entre bases `<name>:/<chemin>`
  (§ 3.3, § 3.6) ; `kb_hub_rescan` signale cycles et références non déclarées.
- Dépendances : `markdown-it-py`, `mdit-py-plugins`, `jinja2` ; `starlette` et
  `uvicorn`, déjà verrouillés par `mcp`, deviennent directes.

### Sécurité

- **pyjwt 2.13.0 → 2.15.1** (dépendance de `mcp`, verrou seul) : corrige quatorze avis de failles connues, dont
  sept de gravité élevée ou critique (la pire à 9,1, `PYSEC-2026-4145`), signalées par `osv-scanner`. Aucun
  autre paquet ne change ; la suite de tests passe, hors `test_le_guide_deploye_est_conforme_a_sa_source`, qui
  échouait déjà avant (copie déployée de `okf-hub-guide` en retard sur `bundles/`).

### Ajouté

- **Fuites vers les dépôts publics fermées à la source** (spec rév. 4.4).
  `kb_propose` refuse, sans rien déposer, une proposition qui cite un terme
  privé dans une base publique (`okf-hub-feedback`) : nom, répertoire ou corpus
  d'une base privée installée, ou `private-terms`. Sa description marque les
  bases publiques. Des hooks git (`.githooks/` : `pre-commit`, `commit-msg`,
  `pre-push`) font le même contrôle sur ce qui est commité et poussé dans le hub
  et ses bases publiques, auteurs de commit compris ; `okf-hub setup` les active
  (cinquième étape), l'installation d'une base publique aussi. Le test de
  neutralité couvre désormais les bases publiques, commits non poussés compris.
  Un seul calcul des termes : `src/okf_hub/confidentialite.py`.

- **`okf-review resolve` exécute la suite des plans d'un lot**, un commit par
  plan, en sautant ceux déjà résolus : une commande interrompue se relance
  telle quelle. **`--checks`** lance ensuite les contrôles approuvés dans la
  base et commite les vues régénérées à part (`regen:`), sous le verrou — ce qui
  se faisait à la main, par des scripts « reprenables » écrits pour chaque lot.

- **`okf-review verify` : les plans rejoués sur une copie jetable du hub, puis
  les contrôles que la base déclare** (spec rév. 4.3). Une base liste dans
  `governance.checks` les commandes qui régénèrent ses vues et vérifient ses
  règles propres ; `verify` clone toutes les bases du hub depuis leur HEAD,
  applique les plans pour de vrai dans la copie, puis lance ces commandes —
  sans shell, et seulement pour une base que l'opérateur a inscrite dans
  `trusted-checks`. Le serveur MCP ne les lance jamais. Ce que le `--dry-run`
  ne pouvait pas voir n'était décrit qu'en prose dans les skills de revue, qui
  expliquaient comment monter la copie à la main. Voir `README.md`, § « Le rôle
  gestionnaire », et `docs/ARCHITECTURE.md`, § 6 septies.

- **`hub-config.local.yaml`, jamais versionné**, surcharge `hub-config.yaml` :
  `trusted-checks`, et `private-terms` pour le garde-fou ci-dessous.

- **`tests/test_neutralite.py` : le dépôt public ne nomme aucune base privée.**
  Il déduit de `bases/` les noms des bases installées qui ne sont pas livrées
  avec le hub, et échoue si un fichier versionné les cite. Sauté en CI.

- **Profils de configuration pour `hub-config.yaml`.** Plutôt que de configurer
  chaque paramètre individuellement (`bases-dir`, `read-toc-threshold`,
  `log-file`, `bootstrap-bundles`, `sync-on-start`), on peut désormais choisir
  un profil prédéfini via le champ `profile`. Trois profils disponibles :
  `solo` (par défaut, comportement actuel), `dev` (développement local, pas de
  bootstrap ni sync auto), `ci` (CI/tests, seuil plus élevé, pas de log
  fichier). Chaque paramètre explicite dans `hub-config.yaml` surcharge la
  valeur du profil. Un opérateur qui ne configure rien bénéficie du profil
  `solo`, garantissant le comportement actuel inchangé. Inspiré du mécanisme de
  presets du framework HOLON, adapté au contexte okf-hub. Voir `README.md`
  § « Profils de configuration » et `src/okf_hub/config.py`.

- **Watcher filesystem par instance pour re-scan automatique.** Chaque instance
  du serveur observe maintenant son propre `bases-dir` via watchdog et déclenche
  un re-scan automatique dès qu'une base apparaît (répertoire créé) ou disparaît
  (répertoire supprimé), sans attendre le prochain `kb_list` explicite ni le
  cooldown implicite de 5 s. Respecte strictement le principe § 4.4.a (aucun
  état partagé entre instances) : chaque instance porte son propre observateur
  qui ne touche que son propre registre. Le mécanisme de re-scan reste unique
  (`HubServer._silent_rescan`), le cooldown reste de 5 s par déclencheur (le
  watcher utilise le trigger `"filesystem_watcher"`), et les répertoires cachés
  (`.cache`, `.tmp`) sont ignorés comme dans `Registry.scan`. Sur création, le
  re-scan attend `WATCHER_CREATE_SETTLE_S` (0,3 s) avant de scanner : comme
  l'observateur n'est pas récursif, l'événement de création porte sur le
  dossier de base lui-même, avant que son contenu (`knowledge/`, manifest) ne
  soit écrit — sans ce délai, un re-scan trop précoce voit un bundle
  incomplet, le marque invalide, et rien ne le re-scanne ensuite. L'observateur
  est arrêté proprement lors de l'arrêt du serveur. 7 tests dans
  `tests/test_filesystem_watcher.py`.

- **Enregistrement automatique de la deploy key par GitHub App (optionnel).**
  `.devcontainer/deploy-keys.sh` tente désormais, avant le test SSH de la
  passe 2, d'enregistrer chaque clé publique par l'API GitHub
  (`POST /repos/{owner}/{repo}/keys`) si `OKF_HUB_GH_APP_TOKEN` est exporté —
  un jeton d'installation GitHub App, scopé aux dépôts installés et de courte
  durée de vie, jamais un jeton de compte ni un scope `repo` global. Absent
  (cas par défaut), rien ne change : la procédure manuelle du § 5.3 reste
  intacte. Piste rouverte par décision explicite de l'utilisateur après deux
  options écartées dans un cycle précédent (`gh auth login` générique,
  jeton de compte stocké dans le conteneur) pour violation de la contrainte
  non négociable de la mission. Détail du raisonnement, de ce que la
  permission GitHub App `Administration` ouvre au-delà des deploy keys, et de
  la procédure d'installation : [`README.md`](README.md) et
  [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) § 5.3 bis.

- **`kb_read` résout les liens interbases et distingue un chemin hors corpus
  d'un chemin vraiment introuvable.** Deux correctifs issus d'un diagnostic
  externe vérifié contre le contenu réel des bases déployées (referentiel-x,
  installation-x, produit-x). (1) `path` accepte désormais la forme
  littérale `<base>:/<chemin>` déjà utilisée dans le corps des documents pour
  citer une autre base (`[…](produit-x:/…)`) : le préfixe, s'il
  correspond à une base enregistrée, sélectionne la base à lire, `base` étant
  alors ignoré pour l'appel ; un préfixe inconnu reste un chemin littéral, pas
  d'`UNKNOWN_BASE` surprenant. (2) Un chemin absent de `corpus-dir` mais qui
  désigne un fichier réel relatif à la racine du bundle (cas vécu :
  `source_xml` en frontmatter, relatif au bundle et pas à `corpus-dir`, recopié
  tel quel) reçoit un `NOT_FOUND` qui le dit explicitement, au lieu d'un
  générique indiscernable d'un chemin fautif. Les deux restent strictement
  additifs : aucune tentative d'évasion (`..`, symlink sortant) ne bénéficie du
  second diagnostic, son message reste inchangé (§ 5.3). Voir
  [`docs/API.md`](docs/API.md) § kb_read et
  [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) § 6 quinquies.

- **`kb_search` ne conseille plus de réduire `max_results` en cas de
  troncature.** Constat 4 du même diagnostic externe, confirmé par un test
  contrôlé avant correctif : une fois le plafond de sortie (~4000 tokens)
  atteint sur un résultat, l'arrêt est définitif — aucun résultat suivant
  n'est tenté, quelle que soit sa taille. Relever `max_results` ne fait donc
  jamais réapparaître un résultat masqué (il ajoute des candidats *derrière*
  un plafond déjà atteint), et le réduire ne le peut pas non plus (les
  résultats réellement montrés ne dépendent pas de `max_results`, une fois la
  troncature atteinte). Seul le message change ici : le mécanisme d'arrêt,
  lui, est conservé délibérément — il garantit que les résultats affichés
  restent toujours un **préfixe du classement**, propriété qu'un remplissage
  « au mieux » aurait cassée. Voir [`docs/API.md`](docs/API.md) § kb_search et
  [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) § 6 sexies.

### Modifié

- **Les skills de revue redeviennent génériques.** Six semaines de leçons y
  avaient fait entrer les règles, les scripts et les objets de bases
  particulières. Elles vivent désormais dans la section « Revue des
  propositions par le hub » de l'`AGENTS.md` de chaque base ; les skills y
  renvoient, et la copie montée à la main cède la place à `verify`. La
  documentation, les exemples et les tests prennent des noms neutres
  (`produit-x`, `installation-x`, `referentiel-x`).

- **README : deux limitations périmées retirées ou corrigées** — la recherche
  n'est plus mono-base, et la synchronisation au démarrage existe (aucun push,
  toujours).

### Corrigé

- **Les hooks de confidentialité valent aussi hors du devcontainer.**
  `okf-hub setup` et l'installation d'une base publique posaient
  `core.hooksPath` en chemin absolu : posé dans le conteneur,
  `/workspaces/<hub>/.githooks` n'existe pas sur l'hôte qui partage le clone,
  et git y sautait les hooks sans rien dire — un commit fait sur l'hôte
  n'était pas contrôlé. Le chemin est désormais relatif à chaque dépôt.

- **Une valeur contenant `?` dans une liste en ligne ne fait plus refuser la
  fusion de frontmatter.** `ruamel` (YAML 1.2) émettait nue une chaîne comme
  `https://exemple.org/api?role=admin` dans `sources: [{…}]`, et PyYAML
  (YAML 1.1, le lecteur du hub) la coupait sur le `?` : la garde refusait, à
  raison, ce qu'elle ne relisait pas, mais sous le motif « frontmatter
  illisible », qui envoyait corriger une fiche saine. Dans une collection flow,
  une chaîne qui contient `,?[]{}` est désormais mise entre quotes ; un refus
  dû à l'émission dit « le frontmatter réémis n'est plus lisible ». Vu en revue
  le 2026-10-21.

- **La date d'une fiche OKF 0.2 remonte dans `kb_search`.** Le résumé de
  frontmatter ne retenait que les clés de premier niveau ; la date d'une fiche qui
  reflète une source vit en 0.2 dans `sources[].last_modified` (§ 5.1). Une base
  migrée depuis `timestamp` perdait donc toute date dans les résultats. Les listes
  de mappings datés remontent désormais réduites à leur `id` et à leurs dates —
  jamais leur `resource`. Signalé par la migration de `referentiel-x` du
  2026-09-23.

- **`okf-review resolve --dry-run` vérifie vraiment le plan.** Il ne faisait que
  le parser : un id absent de `pending/`, une section introuvable ou une fusion
  de frontmatter refusée passaient, et chaque revue réécrivait son propre
  simulateur. Il passe désormais par le même calcul que l'exécution
  (`review.verify_plans`), sans écrire, avertit d'une section en double, d'un
  document créé et d'un `integrated_into` sans édition, et accepte plusieurs
  `--plan` pour vérifier une cascade dans l'ordre. L'exécution n'en accepte
  toujours qu'un.

- **Un `tags` créé par une revue est lisible par les corpus.** Une liste de
  scalaires sans forme existante (frontmatter créé, champ ajouté) s'écrivait en
  style bloc, que les parseurs mono-ligne des bases lisent comme zéro tag. Elle
  s'écrit maintenant en style flow ; une liste de mappings reste en bloc.

- **`tools/list_changed` perdu après l'import d'une base.** Le re-scan du
  watcher filesystem tourne hors de toute requête, sans session à notifier ; il
  absorbait le changement, et le re-scan suivant de `kb_list` ne voyait plus de
  différence : aucune notification n'était émise. Le changement vu par le
  watcher est désormais reporté sur le premier appel d'outil qui suit. Les tests
  de `test_rescan_implicite.py` arrêtent le watcher et ne pouvaient pas le voir ;
  gardé par `test_le_changement_vu_par_le_watcher_est_notifie_au_prochain_appel`.

- **Un message client illisible est désormais journalisé au lieu de disparaître.**
  Des sessions Claude Cowork ont signalé un `kb_propose` « cassé » à plusieurs
  reprises (21/09/2026) : la contribution échouait sur une erreur de parsing
  JSON, alors qu'un appel sans paramètre renvoyait bien l'erreur de validation
  attendue. Diagnostic (reproduit sur le flux exact du transport, `parse.py`) :
  le transport stdio du SDK lit du JSON-RPC délimité par sauts de ligne ; quand
  le client n'échappe pas correctement le champ `content` — un guillemet, un
  antislash (chemins Windows, échappements CSS type `\2192`) ou un saut de
  ligne brut — la ligne est coupée en fragments illisibles, **rejetés avant tout
  outil `kb_*`**. Le hub ne voyait alors *rien* dans son journal : ni succès, ni
  `INVALID_INPUT`. Un appel sans paramètre, lui, est un JSON valide et atteint
  l'outil — d'où l'asymétrie observée. Le serveur accepte sans perte accents,
  tirets, emoji, caractères hors BMP, URL longues et contenus de 15 Ko dès lors
  que le JSON est bien formé : **la cause est côté client** (encodage des
  arguments), pas dans le hub. On ne peut pas récupérer un message que le
  transport ne sait pas lire ; on le **journalise** désormais (relais
  `_tee_read_stream` dans `__main__.py`), sans son corps, pour que la prochaine
  occurrence soit visible côté opérateur. Voir `ARCHITECTURE.md` § 5 ter.

- **Un paramètre manquant dit désormais ce qui a été reçu.** Amélioration de
  diagnostic indépendante, née de la même enquête : quand un appel atteint bien
  l'outil mais sans `base` (ou `content`), le message `paramètre 'base' requis`
  ne distinguait pas un oubli, un `null`, une valeur vide, un mauvais type ou
  des champs imbriqués sous une clé unique. Il nomme maintenant la cause et
  liste les clés reçues, jamais les valeurs ; il est journalisé tel quel.
  `docs/API.md` corrigé au passage : le SDK MCP ne valide pas les arguments
  contre le schéma déclaré — un paramètre manquant ou mal typé atteint l'outil,
  contrairement à ce qui y était écrit.

- **La fusion d'un champ de frontmatter ne reformate plus les champs qu'on ne
  lui a pas demandé de toucher.** `okf-review resolve` relisait tout le
  frontmatter avec `yaml.safe_load` et réémettait l'ensemble avec
  `yaml.safe_dump` : le YAML restait valide, mais une liste écrite
  `tags: [module:environnement, env:dev]` repassait en style bloc et un
  `timestamp: 2026-08-27T12:00:00Z` ressortait `2026-08-27 12:00:00+00:00`.
  Constaté en usage réel le 2026-09-16 sur une base métier : les corpus
  embarquent des parseurs mono-ligne, documentés comme volontairement non
  généraux, dont la regex sur un frontmatter en style bloc ne lit pas une liste
  vide mais **une liste à un élément corrompu** — d'où une facette inconnue et
  un `env:` manquant signalés sur une fiche correcte, sans aucune erreur.

  La fusion passe désormais par le round-trip de `ruamel.yaml` (quatrième
  dépendance runtime, élargissement de la règle de travail remonté au
  propriétaire et accepté — le principe § 1.7 exige une bibliothèque YAML, pas
  nommément PyYAML), et surtout par une **garde vérifiée avant toute
  écriture** : un champ non ciblé doit être identique au caractère près,
  commentaires, guillemets, styles bloc et flow, scalaires multilignes et
  ordre des champs compris. Ce que la vérification ne peut pas établir est
  **refusé** plutôt qu'écrit au mieux — frontmatter illisible ou non mapping,
  clés dupliquées, ancre, alias ou clé de fusion `<<`, racine en style flow,
  mise en forme non reproductible, frontmatter démesuré. Une liste ciblée
  écrite en flow le reste. Le contrat d'entrée du hub est maintenu **en plus**
  du round-trip (`safe_load`, qui refuse les tags inconnus que le round-trip
  conserverait), la comparaison sémantique est sensible au type (`True` n'est
  pas `1`), et les scalaires ambigus entre YAML 1.1 et 1.2 (`yes`, `on`,
  `12:30`, `2026-09-16`) sont arbitrés par PyYAML, le parseur du hub.

- **Un frontmatter illisible n'est plus effacé par une fusion.** Second bug de
  la même fonction, trouvé en mesurant la correction sur les corpus installés,
  et plus destructeur que le premier : `parse_document` tolère un frontmatter
  qui n'est pas du YAML valide (§ 1.4, il rend `frontmatter=None` et garde le
  bloc brut), et la fusion partait donc d'un dictionnaire vide — elle
  réémettait un frontmatter réduit au seul champ fusionné. Vérifié sur un
  document réel : `type`, `title`, `description`, `provenance`, `tags`,
  `aliases` et `timestamp` remplacés par une unique ligne `last-verified`.
  **91 documents** des cinq bases installées sont dans cet état (un `: ` non
  échappé dans un scalaire nu, une accolade dans une liste flow) ; ils sont
  désormais refusés, à corriger à la source.

  Mesure de la correction sur ces mêmes corpus (3 166 documents à frontmatter,
  fusion d'un champ sur chacun) : **3 071 fusions fidèles (97 %)**, 95 refus —
  les 91 frontmatters invalides, et 4 fois une mise en forme que le round-trip
  ne reproduit pas (`{ by: …, at: … }`, réémis sans ses espaces intérieurs).
  Ces 95 refus ont ensuite été traités **à la source** : un front-matter
  illisible viole la conformance OKF 0.2, les 91 fiches ont été réparées dans
  leurs dépôts de base et le champ `generated` des 4 fiches du guide est passé
  en style bloc (`bundles/okf-hub-guide`). Mesure après réparation : **3 166
  fusions fidèles sur 3 166, aucun refus.**

- **Un plan de résolution refusé en cours de route ne laisse plus rien
  derrière lui.** `review.apply_plan` calcule maintenant le contenu de toutes
  les éditions avant d'écrire la première (`_compose_edit`). Une section
  introuvable ou une fusion de frontmatter refusée sur la troisième édition
  d'un plan laissait les deux premières sur le disque, sans commit : le dépôt
  se retrouvait dans un état intermédiaire qu'aucun audit ne décrit (§ 6.2).
  Deux éditions du même fichier s'enchaînent toujours.

### Tests

- `tests/test_frontmatter_merge.py` (70 tests) : reproduction de l'incident du
  2026-09-16, relecture par le parseur mono-ligne du corpus, représentations
  préexistantes inchangées (guillemets, commentaires, listes bloc et flow,
  scalaires multilignes, imbrication), refus explicites, injections dans une
  valeur fusionnée, politique de résolution des scalaires ambigus YAML
  1.1/1.2, non-effacement d'un frontmatter illisible, lecture des `tags` mis à
  jour par le parseur mono-ligne des corpus, et **atomicité du refus** au
  niveau d'un plan de résolution complet.

## [0.2.8] — 2026-09-02

### Ajouté

- **`okf-hub catalog` — catalogue de bases nommé/tagué/décrit, et cycle de
  retrait outillé.** `bundles/upstreams.yaml` ne portait qu'une entrée tapée à
  la main, sans nom lisible ni description : rien n'aidait à *découvrir* une
  base au-delà de celles dont on connaît déjà l'URL git exacte, et retirer une
  base n'était qu'une suppression manuelle de répertoire, documentée en prose
  (`okf-hub-guide`, cycle de vie § 5), jamais outillée.

  Le même fichier est étendu, pas remplacé : une valeur reste soit une
  chaîne nue (URL, format historique — `okf-hub-feedback` inchangée), soit un
  objet `{url, title?, description?, tags?}`. `bootstrap.upstreams()` délègue
  à `catalog.load()` et ne garde que `{nom: url}` — comportement et tests
  existants de `bootstrap.py` inchangés.

  ```sh
  okf-hub catalog list [--tag T]              # ce qui est connu, déployé ou non
  okf-hub catalog show <nom>
  okf-hub catalog add <nom> <url> [--title …] [--description …] [--tag …] [--overwrite]
  okf-hub catalog remove <nom>                 # oublie l'entrée, jamais bases/
  okf-hub catalog import <nom>                 # git clone <url> bases/<nom> — rien d'autre
  okf-hub catalog retire <nom> [--force] [--forget]
  ```

  `catalog import` exécute exactement l'invariant du produit (`git clone` +
  découverte, spec § 4.2.3) : choisir un nom dans le catalogue remplace
  seulement le besoin de connaître ou taper l'URL exacte. `catalog retire`
  ajoute deux garde-fous avant la suppression du répertoire — aucune
  proposition en attente dans `proposals/pending/`, et si un remote est
  configuré, confirmation **locale uniquement** (aucun `git fetch`) que la
  branche amont suivie n'est pas en retard sur `HEAD` — `--force` passe
  outre, `--forget` oublie en plus l'entrée du catalogue. Aucun état partagé
  introduit : fichier de config et opérations git locales invoquées par
  l'opérateur, comme `okf-bootstrap` existant. Voir `README.md` § « Choisir
  dans un catalogue plutôt que taper une URL » et § « Retirer une base ».

### Tests

47 nouveaux tests dans `tests/test_catalog.py` : lecture tolérante du
catalogue (format historique, entrées enrichies, entrées invalides ignorées,
fichier illisible), délégation exacte de `bootstrap.upstreams()`, `add`/
`remove` (validation, doublons, `--overwrite`, préservation des entrées
existantes), `import_entry` (clone réel vers un dépôt local jetable, nom
inconnu, cible déjà existante, échec de clone), `retire` (sans remote, avec
proposition en attente, remote sans suivi, remote en avance, remote à jour,
`--force`), et la CLI `okf-hub catalog` de bout en bout pour chaque
sous-commande.

## [0.2.7] — 2026-09-02

### Ajouté

- **`okf-hub setup` — point d'entrée d'installation unique.** Le README
  documentait séparément quatre étapes pour passer d'un clone du dépôt à un
  hub opérationnel : identité git, clé SSH de dépôt, configuration du client
  MCP (quatre variantes selon le client), bootstrap des bases livrées.
  `okf-hub setup` les enchaîne en une commande, sans en remplacer aucune :
  chaque étape reste idempotente, et une étape sans objet dans
  l'environnement courant (pas de devcontainer, aucun client MCP détecté,
  Claude Desktop absent, `bootstrap-bundles: false`) est signalée comme telle
  dans le rapport final plutôt que passée sous silence, avec un renvoi vers
  la procédure manuelle correspondante. La clé SSH réutilise
  `.devcontainer/deploy-keys.sh` déjà existant plutôt que de dupliquer sa
  logique. `--yes` rend l'étape d'identité git non interactive (utile en CI
  ou en script). Voir `README.md` § « Tout en une commande ».

### Tests

18 nouveaux tests dans `tests/test_setup_cmd.py` : identité git (déjà
configurée, lue depuis `git-identity.env`, saisie interactive, saisie vide,
non interactif sans identité connue), délégation à `deploy-keys.sh` (absent,
succès, échec), détection client MCP (aucun détecté, Claude Code enregistré,
déjà enregistré, Claude Desktop présent avec fusion non destructive de sa
config existante, Claude Desktop absent, config Desktop invalide), bootstrap
des bases livrées (installées, désactivé par la config), et orchestration
(code de sortie non nul sur échec, étapes sautées non comptées comme échec).
Aucun test n'exécute de commande réseau ou git réelle : `subprocess.run` et
`shutil.which` sont injectés, le répertoire « home » est toujours un
`tmp_path`.

## [0.2.6] — 2026-09-02

### Corrigé

- **La version annoncée au handshake MCP était une seconde chaîne en dur,
  désynchronisée de celle du paquet.** `server.py` déclarait `version="0.1.0"`
  indépendamment de `pyproject.toml`, resté lui-même figé à `0.1.0` alors que
  ce journal en était déjà à 0.2.5 : rien ne distinguait donc une installation
  à jour d'une installation périmée qui reproduit un bug déjà corrigé en
  amont. Constaté en pratique (`prop-2026-09-01-9513` d'`okf-hub-feedback`,
  un opérateur a rouvert un bug déjà corrigé sans moyen de le savoir) et
  documenté dans `okf-hub-feedback/knowledge/limitations-connues.md`, section
  « Pas de vérification de fraîcheur de l'installation ».

  La version annoncée vient désormais des métadonnées du paquet installé
  (`importlib.metadata.version("okf-hub")`, dérivées de `pyproject.toml` par
  hatchling à la construction) — une **source unique de vérité**, correcte
  aussi bien en `uv run` local qu'une fois packagé. `pyproject.toml` est
  remonté à `0.2.6` pour refléter l'état réel du projet, qu'il avait cessé de
  suivre depuis 0.1.0 : c'est ce même écart qui causait le bug.

### Tests

2 nouveaux tests dans `tests/test_server_version.py` : la constante
`SERVER_VERSION` et la version annoncée par `HubServer(...).build()` valent
toutes deux `importlib.metadata.version("okf-hub")` — l'invariant qu'un
retour à une chaîne en dur romprait.

## [0.2.5] — 2026-09-02

### Ajouté

- **Synchronisation remote au démarrage (§ 4.5).** Chaque instance de serveur
  synchronise en **fast-forward-only** les bases installées disposant d'un
  remote, avant sa première découverte — un point unique et explicite du
  cycle de vie d'une instance, sans état partagé ni démon (§ 4.4). Une base
  semée depuis `bundles/` (sans remote) n'est jamais concernée. Aucun push :
  une base en avance sur son amont (propositions locales commitées par
  `kb_propose` mais non poussées) n'est pas touchée. Une **divergence** (HEAD
  et l'amont ont chacun des commits que l'autre n'a pas) est **signalée dans
  `hub.log`, jamais écrasée** ; la séquence fetch + fast-forward passe par le
  verrou de base existant, pour ne jamais s'entrelacer avec un `kb_propose` en
  cours. Un remote absent, injoignable, une base sans branche amont, ou un
  verrou occupé ne bloquent jamais le démarrage. Désactivable par
  `sync-on-start: false`. Voir `docs/ARCHITECTURE.md` § 6 quater.

### Tests

14 nouveaux tests dans `tests/test_remote_sync.py` : fast-forward simple,
base déjà à jour, base en avance (rien à tirer), divergence signalée et non
écrasée, remote injoignable, absence de branche amont, verrou occupé,
parcours de `sync_all`, validation de `sync-on-start`, intégration au
démarrage réel du serveur (activé et désactivé).

## [0.2.4] — 2026-09-02

### Ajouté

- **`kb_search` multi-bases (§ 10.3).** `base` accepte désormais, en plus d'un
  nom unique, une **liste de noms** ou `"*"` pour toutes les bases
  enregistrées. Les deux contraintes pré-cadrées à la mise en réserve de cette
  fonctionnalité sont respectées à la lettre : `max_results` reste un
  **plafond de sortie global**, jamais multiplié par le nombre de bases
  interrogées (réparti à parts égales, reliquat redistribué à la base qui peut
  encore en profiter) ; les résultats sont **groupés par base**, chacune sous
  son propre en-tête. Un nom unique (chaîne) garde une sortie strictement
  identique à l'existant — non-régression explicite, voir
  `docs/ARCHITECTURE.md` § 6 ter pour le détail des choix laissés ouverts par
  la spec.

### Tests

16 nouveaux tests dans `tests/test_search_list.py` : répartition du plafond
entre bases (parts égales, reliquat redistribué, borne jamais dépassée),
groupage de la sortie, `base: "*"`, déduplication, nom de base inconnu dans
une liste (`UNKNOWN_BASE` avant toute recherche), non-régression du format à
un seul nom.

## [0.2.3] — 2026-09-01

### Ajouté

- **Clé SSH du conteneur, dans un volume nommé.** Les remotes en
  `git@github.com:` étaient injoignables depuis le devcontainer : ni clé ni
  agent, `SSH_AUTH_SOCK` vide, `git push` en « Permission denied (publickey) ».
  Constaté en découvrant qu'un commit du 31/08 dormait sur place depuis quatre
  jours — le commit avait réussi, seul le push manquait, et rien ne le
  signalait. `post-create.sh` génère désormais une clé ed25519 une fois pour
  toutes dans un volume qui survit aux rebuilds, et affiche sa partie publique
  avec les deux façons de l'enregistrer — deploy key d'un dépôt (recommandé) ou
  clé de compte.

  La host key de github.com n'est plus acceptée à la première rencontre : elle
  est vérifiée contre l'empreinte publiée par GitHub, et en cas d'écart
  `known_hosts` n'est pas modifié — un `ssh-keyscan` gobé tel quel fait
  confiance à qui répond, ce qui est ce que `known_hosts` doit empêcher.

  **Écart assumé au § 4.3** (« montage : le répertoire du hub uniquement »),
  recensé en `docs/ARCHITECTURE.md` § 5.3 avec sa mesure : c'est un **volume
  nommé**, qui n'expose aucun chemin de l'hôte, donc le confinement visé par la
  règle est intact ; l'exposition nouvelle — un matériel de clé lisible dans le
  conteneur — est bornée par le confinement des outils `kb_*` au corpus et par
  le choix d'une deploy key révocable d'un seul dépôt. Alternative sans aucune
  clé dans le conteneur, documentée au README : un `ssh-agent` sur l'hôte, dont
  VS Code transmet la socket.

### Tests

237 tests. `tests/test_devcontainer.py` :
`test_les_montages_du_devcontainer_restent_confines` échoue si un montage
devient un `type=bind`, ou si la source d'un volume ressemble à un chemin.
Remplacer le volume par un bind sur le `~/.ssh` de l'hôte — geste tentant et
d'apparence équivalente, qui exposerait la clé personnelle de l'opérateur — ne
se voyait dans aucun test.

## [0.2.2] — 2026-09-01

### Corrigé

- **Le message d'`IO_ERROR` de ripgrep absent envoyait chercher au mauvais
  endroit.** Il renvoyait à `.devcontainer/devcontainer.json`, où « ripgrep »
  n'apparaît pas : l'installation vit dans `.devcontainer/post-create.sh`, et
  celui-ci ne s'exécute qu'à la **création** du conteneur. Le message ne
  couvrait donc aucun des trois autres modes de lancement documentés au README
  — et c'est précisément l'un d'eux qui a échoué le 01/09/2026, un hub lancé
  depuis un clone vu côté hôte (`hub_root=/home/…` dans la ligne de démarrage
  du journal, contre `/workspaces/…` pour une instance intra-conteneur).

  Le nouveau message nomme le **PATH du processus serveur** plutôt que « le
  PATH », dit pourquoi il diffère de celui de l'opérateur — transport stdio,
  donc environnement hérité du client (§ 4.3) — et donne le remède valable
  quel que soit le mode de lancement. Aucun changement de comportement :
  le code d'erreur, le moment où il est levé et l'absence de repli sont
  inchangés (§ 5.2).

### Tests

235 tests. `test_message_ripgrep_absent_cite_des_fichiers_qui_existent` : tout
fichier cité par le message doit exister **et** mentionner ripgrep. Le message
fautif passait tous les contrôles précédents — rien ne gardait ce qu'un message
d'erreur affirme, alors que la même règle vaut déjà pour les corpus meta.

## [0.2.1] — 2026-08-31

### Corrigé

- **Un `kb_list` ne consomme plus le re-scan silencieux d'`UNKNOWN_BASE`.**
  Régression introduite en 0.2.0 : les deux déclencheurs partageaient un seul
  compteur de cooldown, comme le demandait la lettre du § 4.4.c amendé. Un
  `kb_list`, puis un import de base, puis un appel sur cette base dans les cinq
  secondes — séquence banale — voyaient le re-scan compensatoire ignoré et
  l'erreur `UNKNOWN_BASE` rendue telle quelle. La garantie de la rév. 4 « une
  base importée pendant qu'une session tourne devient joignable sans rien
  faire » tombait. Chaque déclencheur compte désormais son cooldown à part ;
  le mécanisme, lui, reste unique, et deux `kb_list` rapprochés ne provoquent
  toujours qu'un seul parcours de `bases-dir`.

  Détecté par `test_import_a_chaud_et_rescan_silencieux` (job bout-en-bout).
  Remonté au propriétaire du projet sous la clause de clôture « en cas de
  conflit entre la rév. 4 et le présent amendement, la rév. 4 prévaut et le
  conflit est remonté », et intégré dans la spec elle-même comme **rév. 4.2**
  du § 4.4.c — ce n'est donc pas un écart de code. Post-mortem complet en
  `docs/ARCHITECTURE.md` § 5 bis.

### Tests

232 tests. `test_le_cooldown_est_le_meme_que_celui_d_unknown_base` — qui gardait
le comportement fautif — est remplacé par
`test_un_kb_list_ne_consomme_pas_le_rescan_d_unknown_base` et
`test_deux_unknown_base_rapproches_ne_scannent_qu_une_fois`.

## [0.2.0] — 2026-08-30

Amendement **rév. 4.1** de la spécification, issu du premier retour d'usage réel
d'une session consommatrice (post-J5). Intégré dans le corps de
[`docs/SPEC-okf-bundle-hub-v0.md`](docs/SPEC-okf-bundle-hub-v0.md), section par
section — voir son § 12, journal des révisions.

Précédé d'un **audit de conformité bloquant** de l'implémentation vis-à-vis de
la rév. 4 (commit par `GIT_INDEX_FILE`, verrou `flock()`, interopérabilité
`okf-lock` vérifiée par test croisé réel, validation anti-injection, étape 0 de
la skill, trailers d'audit, plafonds de sortie, cooldown de re-scan, format du
journal) : **aucun écart constaté**.

### Ajouté

- **`kb_proposal_status`** (§ 5.7) — septième outil. État et résolution des
  propositions : `integrated-into` pour une intégration, le motif pour un rejet.
  Lecture pure, sans verrou ; le statut vient de l'emplacement du fichier, qui
  fait foi, et une divergence avec le frontmatter est signalée sans échouer.
  `id` ou `submitted_by` est requis. Seule exception à la liste d'exclusions
  transverse du § 5.2, en lecture seule et sous le confinement du § 5.3.
- **Re-scan implicite de `kb_list`** (§ 4.4.c) — une base importée après le
  démarrage d'une session lui devient visible dès qu'elle liste, sans rescan
  explicite ni redémarrage. Sous le **cooldown de 5 s déjà existant**, compteur
  partagé avec le re-scan sur `UNKNOWN_BASE`. *(Le partage du compteur s'est
  révélé fautif — corrigé en 0.2.1.)*
- **Heading de section dans les résultats de `kb_search`** (§ 5.2) — chaque
  extrait porte, après `§`, le heading normalisé de la section contenant la
  ligne touchée, ou `(préambule)`. Se reporte tel quel dans
  `kb_read(path, section)` : plus d'aller-retour par la table des headings sur
  les gros documents.
- **Convention `status: draft | stable` sur `GOVERNANCE.md`** (§ 3.4) —
  `kb_governance` préfixe un bandeau, la skill `kb-review` prévient l'humain.
  Convention documentée, pas machine à états : rien n'est bloqué en brouillon.
- **`bundles/` et installation au premier lancement** — la source des bases
  livrées est versionnée dans le dépôt du hub, et le serveur installe au
  démarrage celles qui manquent dans `bases-dir`. Un `git clone` du hub suffit
  donc à disposer du guide. `bases/` reste ignoré par git : une base déployée
  doit être son propre dépôt, sans quoi un `kb_propose` commiterait sur la
  branche `main` du hub — comportement vérifié par test, pas supposé.
  Déploiement idempotent, non destructif, publication par `rename()` atomique
  pour supporter plusieurs instances démarrant ensemble. Désactivable par
  `bootstrap-bundles: false`. `bin/okf-bootstrap` pour l'installation explicite.
- **`bundles/upstreams.yaml`** — une base qui a un dépôt canonique est
  installée par `git clone`, jamais semée depuis `bundles/`. Semer produirait
  sur chaque machine une histoire git sans rapport avec la sienne, et les
  propositions déposées dessus seraient irrécupérables. Un clone qui échoue ne
  retombe pas sur un semis : la base reste absente, le journal donne la commande
  de rattrapage. `okf-hub-feedback` est publiée sur
  <https://github.com/Movida/okf-hub-feedback>.
- **Bundle `okf-hub-guide`** (§ 9) — mode d'emploi du hub pour une session
  connectée, qui ne voit ni le README, ni `docs/API.md`, ni `CLAUDE.md`.
  Séquences, stratégie de recherche et de lecture, rôles et frontière
  d'écriture, propositions recevables, cycle de vie d'une base. **Exclut tout
  schéma d'outil par golden rule** — la référence doit bouger en verrou avec le
  code, une base se met à jour par le circuit de propositions. Exclusion
  vérifiée par `tests/test_bases_meta.py`, qui lit les `SCHEMA` du code et
  échoue sur un outil inexistant, un paramètre absent d'un schéma ou un tableau
  de référence.
- **Bundle `okf-hub-feedback`** (§ 9) — instanciation standard du template,
  dédiée aux retours sur l'outillage du hub. Le hub devient son propre premier
  cas d'usage : les retours arrivent par `kb_propose` au lieu d'un canal manuel.
  Corpus initial : roadmap des évolutions et limitations connues.
- Le volet template du § B5 (`GOVERNANCE.md` livré en `status: draft`, étape de
  validation dans `INSTANTIATE.md`) a été livré en **patch** puis appliqué en
  amont sur `okf-bundle-template` : ce dépôt est un livrable distinct, non
  accessible depuis le devcontainer d'implémentation.

### Modifié

- Description de `kb_propose` : la mention de limitation v0 sur la consultation
  du verdict est remplacée par un renvoi à `kb_proposal_status`, et l'outil
  précise désormais que **`schema.yaml` décrit le corpus, pas les propositions**
  — une proposition n'a pas à s'y conformer.
- `kb_hub_rescan` devient un outil de **diagnostic d'import** (bundles rejetés,
  collisions) plutôt que de rafraîchissement.

### Refusé (documenté pour ne pas être re-proposé)

- Validation automatique du frontmatter d'une proposition contre `schema.yaml`
  avant dépôt : contresens du modèle d'affirmation sémantique.
- Re-scan « partagé au niveau du hub » : supposerait un état partagé ou un
  démon, contraires au § 4.4. Besoin couvert par le re-scan implicite.

### Reporté

- `kb_search` multi-bases, en v1 optionnelle, avec sa spec pré-cadrée (§ 10.3).

### Retiré

- **`base-demo`** — elle avait servi de base de test et n'avait jamais été
  instanciée : son unique document était le modèle de rédaction du template, que
  `INSTANTIATE.md` demande de supprimer, et son `origin` pointait encore sur le
  dépôt template. Le template reste publié pour initialiser une nouvelle base.

### Tests

229 tests (140 avant l'amendement), dont
`tests/test_boucle_contribution.py` — le critère d'acceptation D4 : dépôt par un
vrai client MCP en stdio, résolution par `okf-review`, relecture du verdict, sans
aucun accès git côté contributeur.

## [0.1.0] — 2026-08-30

Première implémentation complète de la spécification « OKF Bundle Hub v0 »
(révision 4), jalons J0 à J5.

### Ajouté

- **Serveur MCP en stdio** avec six outils : `kb_list`, `kb_search`, `kb_read`,
  `kb_governance`, `kb_propose`, `kb_hub_rescan` (un septième, `kb_proposal_status`,
  est arrivé en 0.2.0). Descriptions d'outils
  régénérées à chaque `tools/list` pour énumérer les bases connues, ce qui
  permet le routage sans appel préalable.
- **Découverte de bundles** : validation de manifeste, collisions de `name`
  déterministes, tolérance aux `bundle-spec` inconnus et aux champs d'extension.
- **Recherche** via ripgrep : ET strict avec repli automatique en OU signalé,
  mode expression régulière, extraits contextuels plafonnés.
- **Lecture par section** avec normalisation des headings, et mode « table des
  headings » au-delà d'un seuil configurable.
- **Circuit de proposition** : verrou `flock()` à descripteur neuf par
  acquisition, index git temporaire initialisé depuis HEAD, écriture atomique,
  validation anti-injection des champs injectés dans les messages de commit.
- **Scripts** `okf-lock`, `okf-review`, `okf-base-path`, interopérables avec le
  verrou du serveur.
- **Rôle gestionnaire** : skill `kb-review` et moteur `okf-review`
  (réconciliation, inventaire, contexte, résolution atomique avec trailers
  d'audit, y compris résolution par lot).
- **Devcontainer** et documentation de connexion pour Claude Code, Claude
  Desktop, WSL et conteneur.
- **Documentation de reprise** : spécification transcrite, architecture et
  décisions de conception, référence d'API, compte rendu de vérification OKF.
- **144 tests**, dont une boucle de stress à deux processus, l'interopérabilité
  des verrous, et un cycle complet piloté par un vrai client MCP en stdio.

### Écarts assumés vis-à-vis de la spécification

Motivés, mesurés et réversibles ; détaillés dans `docs/ARCHITECTURE.md` § 5.

- **Déclassement de `index.md` et `log.md` dans `kb_search`.** Sur un corpus
  réel de 856 documents, 28 % des résultats étaient des sommaires générés ; 2 %
  après déclassement.
- **Synchronisation de l'index git partagé après commit.** Sans elle,
  `git status` affiche toutes les propositions commitées comme supprimées, et
  l'étape de réconciliation les re-commite, cassant l'invariant « exactement
  deux commits par proposition ».

### Connu et documenté

- La résolution d'une proposition n'est pas consultable via MCP : `accepted/` et
  `rejected/` demandent un accès git direct. Un `kb_proposal_status` est prévu
  en v1+.
- `kb_hub_rescan` n'agit que sur l'instance qui l'appelle. Atténué par un
  re-scan silencieux déclenché par `UNKNOWN_BASE`.
- `submitted_by` n'est pas authentifié.
- Aucune synchronisation automatique avec un remote.
