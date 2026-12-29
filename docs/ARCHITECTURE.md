# Architecture et décisions de conception

Ce document explique **pourquoi** le code est ce qu'il est. Le **quoi** est dans
la spécification ([`SPEC-okf-bundle-hub-v0.md`](SPEC-okf-bundle-hub-v0.md)), le
**comment l'utiliser** dans [`API.md`](API.md).

Public : quelqu'un qui reprend le projet, ou qui doit juger si un changement est
sûr.

---

## 1. Choix d'implémentation

La spécification (§ 10.1) laissait ces choix ouverts.

| Choix | Décision | Motif |
|---|---|---|
| Langage | **Python 3.12** | `fcntl.flock` en stdlib, `subprocess` avec `env` pour `GIT_INDEX_FILE`, appel de ripgrep trivial. Le pendant Node aurait demandé une dépendance native pour `flock`. |
| SDK MCP | `mcp` ≥ 2.1, **API bas niveau** (`mcp.server.lowlevel.Server`), pas FastMCP | Les descriptions d'outils doivent être **recalculées à chaque `tools/list`** pour énumérer les bases connues (§ 5.1). FastMCP fige les descriptions à l'enregistrement du décorateur. |
| YAML | **PyYAML**, `safe_load` / `safe_dump` | Obligatoire pour la sérialisation (§ 1.7). `safe_*` exclusivement : jamais de désérialisation d'objets arbitraires depuis un bundle tiers. |
| Git | **CLI via `subprocess`**, pas libgit2 | `GIT_INDEX_FILE` et `read-tree` sont directs et documentés. La spec avertissait que libgit2 pouvait ne pas exposer l'index alternatif. |
| Recherche | **ripgrep en sous-processus**, sortie `--json` | Le format ligne `path:line:text` est ambigu dès qu'un chemin contient un `:`. |
| `okf-lock` | **wrapper `/bin/sh` autour de `flock(1)`** | Conforme à § 10.1. L'interopérabilité avec `fcntl.flock` est vérifiée par test (§ 11.3 tranché : elle fonctionne, le wrapper reste en shell). |
| Gestion des dépendances | **`uv`** | Pas de pip ni de venv sur la machine cible ; `uv` est un binaire autonome installable sans privilèges. |

---

## 2. Carte des modules

```
src/okf_hub/
├── __main__.py     Point d'entrée. Charge la config, ouvre le journal,
│                   instancie HubServer, lance anyio (stdio) ou, avec
│                   `--transport http`, l'instance HTTP (rév. 4.9).
├── server.py       Câblage MCP. Dispatch des outils, conversion ToolError →
│                   isError, re-scan silencieux (avant kb_list et sur
│                   UNKNOWN_BASE — un mécanisme, un cooldown, un compteur par
│                   déclencheur, § 4.4.c rév. 4.2, cf. § 5 bis ; passé outre
│                   quand `bases-dir` a changé, rév. 4.9), émission de
│                   tools/list_changed (sauf instance sans session).
├── transport_http.py  Instance servie en HTTP (rév. 4.9, § 4.4.f, § 4.7) : clé
│                   `http`, `ServeurHttp`, `FiltreAcces` (pair, Origin, route,
│                   méthode — repris par la réplique, qui n'en prend que le
│                   pair), `application_mcp` (le transport streamable HTTP,
│                   construit à un seul endroit).
│
├── config.py       hub-config.yaml, surchargé par hub-config.local.yaml
│                   (jamais versionné) → HubConfig (immuable).
├── hublog.py       Journal multi-instances : O_APPEND, une entrée = un write.
├── errors.py       Codes d'erreur et ToolError.
├── textutil.py     Plafond de sortie (BudgetedWriter), normalisation.
├── mdutil.py       Frontmatter, headings, sections, normalisation de heading,
│                   heading de la section contenant une ligne donnée.
├── frontmatter.py  Fusion de champs dans un frontmatter existant, en
│                   préservant la représentation des champs non ciblés —
│                   vérifiée, sinon refusée (§ 1.7, § 5.4).
├── governance.py   Statut draft/stable d'un GOVERNANCE.md et son bandeau.
├── bootstrap.py    Installation des bases livrées (bundles/ → bases/), au
│                   démarrage et en ligne de commande. Publication atomique.
├── remote_sync.py  Synchronisation fast-forward-only avec le remote de chaque
│                   base installée, au démarrage (§ 4.5). Jamais de push,
│                   divergence signalée jamais écrasée, sous le verrou de base.
├── setup_cmd.py    `okf-hub setup` : enchaîne identité git, clé(s) SSH
│                   (délègue à .devcontainer/deploy-keys.sh), détection et
│                   écriture de la config du client MCP installé, bootstrap
│                   des bases livrées. N'écrase aucune procédure documentée
│                   au README ; une étape sans objet est signalée, pas muette.
│
├── manifest.py     Validation de okf-bundle.yaml (§ 3.3).
├── registry.py     Découverte, énumération du corpus, exclusions transverses,
│                   confinement des chemins. Classes Base et Registry.
├── locking.py      flock() par base, fd neuf par acquisition, .git/info/exclude.
├── gitops.py       Index temporaire depuis HEAD, identité explicite, trailers,
│                   synchronisation de l'index partagé.
├── search.py       ripgrep, ET strict puis repli OU, déclassement des sommaires ;
│                   la même recherche dans les propositions en attente, sur la
│                   liste confinée de Base.proposal_files (rév. 4.7).
├── review.py       Moteur du rôle gestionnaire : réconciliation, plan, résolution
│                   d'une suite de plans (reprenable, `--checks`, rév. 4.4), et
│                   `verify` : plans rejoués sur une copie jetable du hub, puis
│                   contrôles déclarés par la base (rév. 4.3).
├── reception.py    `okf-hub receive` (rév. 4.11, § 4.6.f) : notes d'un canal de
│                   l'opérateur → propositions des bases partagées. Forme,
│                   gardes de publication.py, choix de la base, verdicts.
├── confidentialite.py  Termes privés et dépôts publics (rév. 4.4) : un calcul,
│                   trois usages — refus de kb_propose, hooks .githooks/, test
│                   de neutralité.
├── resolve.py      CLI name → chemin, pour les scripts shell.
│
├── lecture/        Moteur de lecture (rév. 4.5, § 5 bis.1), commun à kb_find et
│   │               à l'interface web. Lecture seule, sans persistance.
│   ├── liens.py      Extraction des liens, classement des cibles (§ 3.6).
│   ├── profil.py     Le schema.yaml lu comme profil (§ 3.5), tolérant.
│   ├── confiance.py  Fraîcheur et confiance, du seul frontmatter.
│   ├── modele.py     Modèle par base, cache invalidé par stat, liens
│   │                 entrants, dates de commit, historique (Lecteur).
│   ├── requete.py    Critères de kb_find et des vues, effectifs.
│   ├── graphe.py     cites déclarés et références observées (§ 3.3).
│   └── rendu.py      markdown → HTML, liens réécrits, sections à rôle.
├── web/            `okf-hub web` (§ 5 bis.2) : Starlette, gabarits Jinja2,
│   │               feuille de style locale.
│   ├── commun.py     Application, requête, contrôle d'accès, adresses, cache
│   │                 des propositions — ce que toutes les pages partagent.
│   ├── app.py        Routes ; corpus, document, vues, propositions, journal, graphe.
│   ├── explorer.py   Recherche et critères réunis (rév. 4.6).
│   ├── pages.py      Gouvernance, manques, chronologie, état, à propos.
│   ├── revue.py      Ce qu'il faut pour juger une proposition : relations, fiche visée.
│   ├── figure.py     Disposition des figures SVG, sans script.
│   └── acces.py      Modes local et équipe, visibilité.
└── tools/          Un module par outil : SCHEMA, description(), run() ; et pour
                    un outil à sortie structurée, OUTPUT_SCHEMA et
                    run_structured() → Sortie.
```

**Règle de dépendance :** `tools/` dépend de tout le reste ; `registry` dépend de
`manifest` et `config` ; `search` dépend de `registry` ; `lecture/` dépend de
`registry` et `mdutil`, jamais de `tools/` ; `web/` dépend de `lecture/` et de
deux modules de `tools/` qu'il lit sans les appeler en outils ; **rien ne dépend
de `server`** — `okf-hub web` le câble dans `__main__.py`. On peut donc exercer chaque outil dans un test sans lancer de serveur
MCP — ce que fait la majorité de la suite.

**`review.py` n'est pas un outil MCP.** C'est délibéré : le gestionnaire écrit
dans le corpus, et cette capacité ne doit exister nulle part dans la surface MCP
exposée aux sessions consommatrices (§ 1.3). Il s'appelle en ligne de commande.

---

## 3. Les trois mécanismes qui portent la correction

### 3.1 Le verrou — `locking.py`

```python
with base_lock(bundle_root):      # flock(LOCK_EX) sur bases/<n>/.okf-hub.lock
    ...                            # toute la séquence d'écriture
```

Trois propriétés, chacune conséquence d'une décision :

**Un descripteur neuf à chaque acquisition.** `flock()` s'applique à la
*description de fichier ouverte*, pas au processus. Un fd mis en cache et
partagé entre deux requêtes de la même instance ferait réussir le second
verrouillage — les deux requêtes ne s'excluraient plus. C'est l'exigence
intra-processus du § 4.4.b.1, et elle est vérifiée par
`test_fd_neuf_par_acquisition`, qui échouerait au moindre partage de fd.

**Libération par le noyau.** Aucun timestamp, aucune procédure de bris, aucun
verrou orphelin possible : un `SIGKILL` sur le porteur libère immédiatement
(`test_mort_brutale_du_porteur_libere_le_verrou`).

**Attente par polling avec backoff**, pas `LOCK_EX` bloquant. Un `flock` bloquant
n'a pas de timeout portable ; la boucle 25 ms → 250 ms plafonnée à 15 s donne le
`BASE_BUSY` exigé sans `SIGALRM` ni thread.

### 3.2 L'index git temporaire — `gitops.commit_paths`

```
GIT_INDEX_FILE=<tmp>  git read-tree HEAD     ← sans ça, tout le corpus disparaît
GIT_INDEX_FILE=<tmp>  git add --all -- <paths>
GIT_INDEX_FILE=<tmp>  git commit --no-verify -m <message>
                      git update-index --add --remove -- <paths>   ← voir § 5.2
```

Ce que chaque ligne achète :

- **`read-tree HEAD`** — sans lui l'index temporaire est vide et le commit
  apparaît comme *supprimant l'intégralité du corpus*. C'est le piège classique
  de `GIT_INDEX_FILE`, et le test `test_le_commit_ne_retire_aucun_fichier_du_tree`
  existe pour qu'une régression soit impossible à rater.
- **Index séparé** — aucune course avec un `git add` lancé à la main dans le
  worktree, et les modifications non commitées de l'opérateur ne partent pas dans
  le commit (`test_worktree_sale_non_embarque`).
- **`--all` sur des pathspecs explicites** — enregistre les suppressions autant
  que les ajouts, ce dont a besoin une résolution qui déplace une proposition de
  `pending/` vers `accepted/`.
- **`--no-verify` et `core.hooksPath=/dev/null`** — un bundle tiers ne fait pas
  exécuter ses hooks par le hub.
- **Identité explicite `-c user.name=okf-hub -c user.email=hub@local`** — la
  config git globale du devcontainer ne doit jamais décider de l'attribution
  (§ 4.4.e). Les variables `GIT_AUTHOR_*` héritées de l'environnement sont
  d'ailleurs purgées avant l'appel. **(rév. 4.10)** Un commit de résolution
  pose ensuite `GIT_AUTHOR_NAME`/`GIT_AUTHOR_EMAIL` au relecteur
  (`commit_paths(…, author=…)`, valeur de `Reviewed-By` assainie par
  `gitops.auteur_git`, adresse `review@local`) ; le committer reste `okf-hub`.
  Tests : `test_integration_simple`, `test_ajout_source_dans_une_base_partagee`,
  `test_auteur_git_assaini`.
- **`commit.gpgsign=false`** — une config globale exigeant une signature ferait
  échouer tout commit du hub dans un conteneur sans clé.

**Dépôt sans HEAD** : `read-tree` est sauté, l'index vide *est* le comportement
correct pour le tout premier commit (`test_depot_sans_head_premier_commit_correct`).

### 3.3 L'écriture atomique — `propose_tool._write_atomic`

Temporaire dans **le même répertoire** (donc même système de fichiers), `fsync`,
puis `os.replace()`. Un crash ne laisse jamais de `.md` tronqué dans `pending/`.
Le temporaire est préfixé d'un point pour ne pas ressembler à une proposition
s'il survit.

**La fenêtre résiduelle est assumée** : un crash entre le `rename()` et le commit
laisse un fichier valide mais absent de l'histoire git. C'est la raison d'être de
l'étape 0 de la revue.

---

## 4. Parcours d'un appel

### 4.1 `kb_propose`

```
server.on_call_tool
  └─ anyio.to_thread.run_sync            ← le travail est bloquant (git, fichiers) :
       └─ propose_tool.run                  le sortir de la boucle d'événements est
            ├─ registry.get(base)           ce qui rend deux requêtes réellement
            │    └─ UNKNOWN_BASE ?          concurrentes dans une même instance
            │        → re-scan silencieux (cooldown 5 s) → retente UNE fois
            ├─ _validate(...)             ← rejets \n, bornes, énumérations
            └─ with base_lock(root):      ← une seule acquisition pour toute la suite
                 ├─ ensure_git_exclude
                 ├─ _ensure_proposal_dirs  (+ .gitkeep)
                 ├─ _new_id                (unicité vérifiée sur pending+accepted+rejected)
                 ├─ _write_atomic
                 └─ gitops.commit_paths
```

Le verrou est pris **après** la validation : une entrée invalide ne doit pas
faire attendre une autre session.

L'unicité de l'`id` est vérifiée sur les **trois** répertoires : une proposition
résolue conserve son identifiant en migrant, et le réutiliser casserait
`git log --grep`.

### 4.2 Une résolution

```
review.apply_plan
  └─ with base_lock(root):               ← UNE acquisition pour tout (§ 4.4.b.3)
       ├─ load_pending + vérification que toutes les propositions existent
       │    └─ si l'une manque : NOT_FOUND, AVANT toute écriture
       ├─ pour chaque edit  : _compose_edit   (confinement corpus vérifié,
       │                                        contenu calculé, rien d'écrit)
       ├─ écriture des contenus calculés
       ├─ pour chaque résolution : frontmatter enrichi, fichier déplacé
       └─ gitops.commit_paths(tous les chemins, message + trailers)
            └─ échec, HEAD inchangé : fichiers remis dans leur état d'avant
```

Un commit qui échoue (disque plein, `index.lock` persistant) défait donc les
écritures, et la même commande se relance
(`test_un_commit_echoue_laisse_la_base_comme_avant`). Seul un processus tué
entre les deux laisse des propositions déplacées sans commit : `_deja_resolu`
compare à HEAD et refuse, au lieu de sauter le plan comme déjà fait
(`test_une_resolution_jamais_commitee_n_est_pas_sautee`).

La vérification d'existence précède toute écriture : un plan partiellement faux
ne laisse pas le dépôt à moitié modifié
(`test_proposition_inconnue_refusee_sans_effet`).

**Toutes les éditions sont calculées avant que la première ne soit écrite.**
C'est ce qui rend atomique un refus de `frontmatter.merge_frontmatter` (§ 5.4) :
une section introuvable ou une fidélité de frontmatter non garantie sur la
troisième édition ne doit pas laisser les deux premières sur le disque
(`test_le_refus_ne_modifie_rien_du_depot`). Deux éditions du même fichier
s'enchaînent quand même, via la table des contenus déjà calculés
(`test_deux_editions_du_meme_fichier_s_enchainent`).

---

### 4.3 `kb_proposal_status` — la lecture qui ne verrouille rien

```
run()
 ├─ registry.get(base)                      UNKNOWN_BASE si inconnue
 ├─ contrainte id | submitted_by             INVALID_INPUT si aucun des deux
 ├─ pour chaque statut retenu :
 │   └─ Base.proposal_files(statut)          confinement § 5.3 : resolve() puis
 │       │                                    vérification d'inclusion stricte
 │       └─ parse_document()                 frontmatter illisible → compté, ignoré
 ├─ tri par submitted-at décroissant
 ├─ filtres id / submitted_by                id sans résultat → NOT_FOUND
 └─ BudgetedWriter                           plafond transverse
```

**Aucun verrou n'est pris**, et c'est correct : la lecture peut voir un état
intermédiaire pendant une résolution (§ 4.4.d), au pire une proposition juste
avant son déplacement. Prendre le verrou ferait payer 15 s d'attente à une
consultation pour un gain nul — git reste canonique, la lecture suivante sera
juste.

**L'emplacement fait foi.** Le statut vient du répertoire, pas du frontmatter.
Une divergence est signalée dans la sortie et n'interrompt rien : un fichier
déposé à la main dans `accepted/` avec `status: pending` reste lisible.

**Le confinement est dans `registry`, pas dans l'outil.** `Base.proposal_files`
résout canoniquement chaque candidat et vérifie son inclusion stricte dans
`proposals/<statut>/` — même mécanique que `resolve_document` pour le corpus. Un
lien symbolique déposé dans `pending/` et pointant hors du bundle est ignoré.
C'est ce qui permet d'affirmer que les deux exceptions à la liste d'exclusions
du § 5.2 — cet outil, et `kb_search` avec `include_pending` (rév. 4.7), qui
reçoit de `Base.proposal_files("pending")` la liste des fichiers qu'il passe à
ripgrep — ne percent pas le confinement.

---

## 5. Écarts assumés par rapport à la spécification

La spec impose (§ 11, clôture) de remonter toute déviation aux principes du § 1
ou aux mécanismes du § 4.4.b. **Les écarts 5.1, 5.2 et 5.4 ont été remontés au
propriétaire du projet et acceptés.** Le § 5.3 ne relève ni du § 1 ni du
§ 4.4.b — c'est un écart au § 4.3 — mais il est demandé par le propriétaire et
recensé ici au même titre : un écart qui ne figure pas dans cette liste est un
bug. Le § 5.5 est un écart **provisoire**, au § 4.1 de la rév. 4.9 : la livraison
par étapes laisse le mode équipe pour la suivante, et il est à lever avec elle. Le
§ 5 bis documente un cas distinct : un bug de l'amendement rév. 4.1,
remonté puis corrigé **dans la spec elle-même** (rév. 4.2), pas laissé en écart
de code.

### 5.1 Déclassement des noms réservés OKF dans `kb_search`

**Ce que dit la spec.** § 2 : « Document = tout fichier `*.md` sous
`corpus-dir` ». § 5.2 ne prévoit aucun traitement particulier par nom de fichier.

**Ce que fait le code.** `index.md` et `log.md` — noms réservés par OKF v0.2
§ 3.1 — restent des documents (lus par `kb_read`, comptés par `kb_list`) mais
passent **derrière tout autre document** dans le classement de `kb_search`, et la
sortie le signale.

**Motif, mesuré.** Sur le corpus réel `produit-x` (856 documents, 48 `index.md`
générés), 8 requêtes d'exploitation : **28 % des résultats** étaient des
sommaires pleins de texte de liens. Après déclassement : **2 %**. Ce sont des
tables de matières, souvent générées ; elles matchent beaucoup et n'apprennent
rien. Le principe § 1.5 — « retourner le minimum pertinent » — pèse plus lourd
ici que la lettre du § 5.2.

**Pour l'annuler.** Retirer `d.reserved` des clés de tri dans
`search.run_search` (trois occurrences) et le bloc correspondant dans
`search_tool.run`. Tests concernés :
`test_index_et_log_declasses_en_recherche`,
`test_sommaire_reste_trouvable_faute_de_mieux`.

### 5.2 Synchronisation de l'index git partagé

**Ce que dit la spec.** § 4.4.b.2 : le mécanisme d'index temporaire garantit
« aucune interaction avec l'index partagé du dépôt ».

**Ce que fait le code.** Après le commit, et sous le même verrou,
`gitops._sync_shared_index` exécute
`git update-index --add --remove -- <chemins commités>` sur l'index partagé.

**Motif.** Un commit construit via `GIT_INDEX_FILE` fait avancer HEAD **sans
toucher `.git/index`**. L'index partagé reste donc sur l'ancien tree, et
`git status` affiche l'intégralité des propositions commitées comme
**supprimées**, avec `proposals/` en untracked. Deux conséquences, l'une grave :

1. l'étape de réconciliation (§ 7.1.0) prend ces fichiers pour des propositions
   non commitées et **les re-commite**, violant l'invariant « exactement deux
   commits par proposition » (§ 6.2) ;
2. le propriétaire de la base qui ouvre un terminal voit un dépôt qui semble
   avoir perdu tout son contenu.

Le problème a été découvert par `test_depot_cree_le_fichier_et_le_commit`, dont
l'assertion `git status --porcelain == ""` échouait.

**Pourquoi c'est sûr.** La synchronisation est **additive et chirurgicale** :
seuls les chemins que l'on vient de commiter sont reportés. Les modifications
indexées à la main par l'opérateur (`git add` manuel) sont préservées. Elle a
lieu sous le même verrou que le commit, et son échec n'invalide pas la
proposition — le commit est déjà acquis, un avertissement est journalisé.

**Défense supplémentaire.** Indépendamment de cette synchronisation, l'étape de
réconciliation de `review.py` détecte les propositions non suivies en comparant
au **tree de HEAD** (`_head_pending`), pas à l'index. C'est HEAD qui porte
l'invariant d'audit ; un index partagé désynchronisé par n'importe quel outil
git tiers ne peut donc pas la tromper.

---

### 5.3 Un montage de plus que « le répertoire du hub uniquement »

**Ce que dit la spec.** § 4.3 : « montage : **le répertoire du hub uniquement**.
Les outils ne doivent jamais accéder hors de `bases-dir` (voir § 8). »

**Ce que fait le devcontainer.** Un second montage, `okf-hub-devcontainer-ssh`,
**volume nommé** monté sur `/home/vscode/.ssh`. Il porte les clés SSH du
conteneur — **une deploy key par dépôt**, générées par `deploy-keys.sh` — et le
`~/.ssh/config` qui associe chaque dépôt à la sienne.

**Motif.** Les remotes en `git@github.com:` sont injoignables depuis le
conteneur : ni clé ni agent, `SSH_AUTH_SOCK` vide, `git push` échoue en
« Permission denied (publickey) ». Le 01/09/2026, on a découvert qu'un commit du
31/08 dormait sur place depuis quatre jours pour cette raison — le commit avait
réussi, seul le push manquait, et rien ne le signalait. Sans volume, la clé
disparaîtrait à chaque rebuild et il faudrait la réenregistrer sur GitHub à
chaque fois.

**Mesure de ce que ça ouvre.** Le motif de la règle du § 4.3 est l'accès des
outils au système de fichiers de l'hôte. Un volume Docker n'expose **aucun**
chemin de l'hôte : le confinement visé est intact, seule la lettre de la règle
est pliée. Reste une exposition réelle et nouvelle : un matériel de clé est
lisible dans le conteneur. Elle est bornée par trois faits — les outils `kb_*`
sont confinés au corpus par `Base.resolve_document` (§ 5.3 de la spec), donc
aucune session ne lit `~/.ssh` à travers eux ; les clés sont sans phrase de passe
mais chacune est **une deploy key d'un seul dépôt**, donc son pire usage est un
push forcé sur ce dépôt, pas l'accès au compte ; et chacune est révocable en un
clic, sans toucher aux autres.

**Ce que le mécanisme a coûté, et pourquoi il est là.** Cette borne était
d'abord une intention écrite dans `devcontainer.json`, que rien ne faisait
tenir : le 01/09/2026, la clé du conteneur était en fait enregistrée **sur le
compte** (`ssh -T` répondait `Hi <login>!` et non `Hi Owner/Repo:`), donc en
écriture sur tous les dépôts du compte, depuis un conteneur où tournent des
sessions Claude. Une intention non outillée ne tient pas. `deploy-keys.sh`
l'outille, et l'obstacle qu'il contourne mérite d'être connu : choisir la clé
selon le dépôt n'est possible en SSH que par le nom d'hôte, et écrire un alias
d'hôte dans les URL contaminerait `bundles/upstreams.yaml`, versionné et censé
rester clonable depuis n'importe quelle machine. La réécriture vit donc dans la
config git **globale du conteneur**, en `url.<alias>.insteadOf`, sur les deux
formes d'URL (`git@github.com:` et `https://github.com/`) — locale à la machine,
appliquée aussi à `git clone`, donc aux clones de `bootstrap.py`. Elle n'est
posée qu'après vérification que la deploy key est acceptée : tant qu'elle ne
l'est pas, l'URL canonique continue de fonctionner et la migration se fait dépôt
par dépôt, sans coupure.

**Pour l'annuler.** Retirer le bloc `mounts` de
`.devcontainer/devcontainer.json` et les blocs « clé SSH » et « deploy keys » de
`.devcontainer/post-create.sh`, supprimer `.devcontainer/deploy-keys.sh`, purger
les réécritures (`git config --global --remove-section url.<alias>` pour chacune),
supprimer le volume (`docker volume rm okf-hub-devcontainer-ssh`), révoquer les
deploy keys sur GitHub. Pour
garder le push SSH sans aucun matériel de clé dans le conteneur : faire tourner
un `ssh-agent` sur l'hôte avant d'attacher VS Code, qui transmet sa socket.
Test concerné : `test_les_montages_du_devcontainer_restent_confines`.

### 5.3 bis Enregistrement automatique de la deploy key par GitHub App (optionnel)

**Ce que dit la spec.** Rien : ceci ne touche à aucun mécanisme normatif de la
spec. C'est une extension optionnelle du § 5.3 ci-dessus, sur le seul geste qui
y restait manuel — coller la clé publique dans *Settings > Deploy keys*.

**Ce que fait le mécanisme.** `deploy-keys.sh` tente, avant le test SSH de la
passe 2, un `POST /repos/{owner}/{repo}/keys` pour chaque dépôt — mais
seulement si `OKF_HUB_GH_APP_TOKEN` est exporté. Absent (cas par défaut), rien
ne change : c'est le même script, la même procédure manuelle qu'au § 5.3.

**Motif.** Coller une clé à la main est acceptable pour un dépôt, fastidieux
dès qu'on en ajoute plusieurs (le hub, une base gérée en écriture, etc.). Deux
options avaient déjà été écartées dans un cycle précédent — `gh auth login`
générique (scope `repo` large, ouvre tous les dépôts du compte) et un appel
REST avec un jeton de compte stocké dans le conteneur (même exposition,
persistante) — toutes deux violaient la contrainte non négociable : jamais un
secret à portée large et durable dans un conteneur qui fait tourner des
sessions Claude exécutant du code.

**Mesure de ce que ça ouvre.** Une **GitHub App**, installée une fois par
l'opérateur sur les seuls dépôts concernés, délivre des jetons d'installation
scopés à ces dépôts et de courte durée de vie (~1h) — jamais un jeton de
compte, jamais un scope `repo` global. La permission GitHub App la plus
étroite qui couvre `POST /repos/{owner}/{repo}/keys` est **Administration :
Read & write** : GitHub n'expose pas de permission plus fine dédiée aux seules
deploy keys. Ceci ouvre donc, sur le ou les dépôts où l'App est installée
(et seulement ceux-là), d'autres actions d'administration que la gestion des
deploy keys — renommer le dépôt, gérer la protection de branches, etc. C'est
une surface plus large que celle d'une deploy key seule, bornée cependant aux
dépôts explicitement installés, jamais au compte entier. Le jeton d'installation
lui-même ne transite dans le conteneur que le temps d'un appel `curl`, dans une
variable d'environnement, jamais écrit sur disque ni journalisé — gardé par
les tests `test_le_jeton_gh_app_n_est_jamais_journalise` et
`test_le_jeton_gh_app_n_est_jamais_ecrit_sur_disque`. La fabrication du jeton
(signature JWT avec la clé privée de l'App) se fait **sur la machine de
l'opérateur, jamais dans ce conteneur** — la clé privée de l'App n'y entre
jamais, à aucun moment.

**Ce que le mécanisme a coûté, et pourquoi il est là.** Sans lui,
l'enregistrement d'une deploy key reste un geste manuel par dépôt — sûr, mais
qui ne passe pas à l'échelle au-delà d'un ou deux dépôts. Avec lui, ce geste
devient une exportation de variable et un relancement du script, sans rien
retirer au repli manuel qui reste le comportement par défaut. C'est un ajout
strictement additif : aucun chemin existant n'est modifié quand
`OKF_HUB_GH_APP_TOKEN` est absent.

**Pour l'annuler.** Retirer la fonction `enregistrer_cle_via_api` et son appel
conditionnel de `deploy-keys.sh`, désinstaller la GitHub App sur GitHub, et
retirer la section « Enregistrement automatique de la clé » du `README.md`.
Tests concernés : `test_enregistrement_api_precede_le_test_ssh`,
`test_enregistrement_api_reste_optionnel_sans_jeton`,
`test_le_jeton_gh_app_n_est_jamais_journalise`,
`test_le_jeton_gh_app_n_est_jamais_ecrit_sur_disque`.

---

### 5.4 Fusion de frontmatter par `ruamel.yaml`, sous garde de fidélité

**Ce que dit la spec.** § 1, principe 7 : « frontmatter et YAML sont produits
exclusivement via **une bibliothèque YAML** ». Le principe ne nomme aucune
bibliothèque ; c'est la règle de travail de `CLAUDE.md` qui désignait
nommément `yaml.safe_dump` / `yaml.safe_load`. L'écart porte donc sur la règle
de travail du dépôt — élargie à `ruamel.yaml` pour ce seul usage — et sur
l'ajout d'une quatrième dépendance runtime, **pas sur le principe § 1.7**, qui
reste respecté à la lettre : aucun YAML n'est produit par templating de
chaînes. Remonté au propriétaire du projet et accepté. Un second volet, du
2026-11-08, touche la lettre du § 1.7 — le texte final devient un assemblage de
lignes — et a suivi la même procédure : voir « Recopie des lignes non ciblées »
plus bas.

**Le bug qu'il corrige.** `review._merge_frontmatter` relisait **tout** le
frontmatter avec `safe_load`, fusionnait, et réémettait l'ensemble avec
`safe_dump(default_flow_style=False)`. Le YAML restait valide et produit par
une bibliothèque, mais les champs **non ciblés** perdaient leur
représentation. Constaté en usage réel le 2026-09-16 sur `installation-x` :

1. `tags: [module:environnement, domaine:produit, env:dev]` repassait en style
   bloc. Les trois bases métier embarquent le même parseur maison, documenté
   comme volontairement non général (« front-matter here is always flat
   scalars plus one flow-list ») : sa regex `^tags:\s*(.+)$` ne lit pas une
   liste vide sur un frontmatter en bloc, elle lit **une liste à un élément
   corrompu** (`["- module:environnement"]`). Diagnostic faux, sans erreur —
   une facette inconnue et un `env:` manquant signalés sur une fiche correcte.
2. `timestamp: 2026-08-27T12:00:00Z` ressortait `2026-08-27 12:00:00+00:00`,
   `safe_load` l'ayant résolu en `datetime` — un texte différent qu'aucune
   règle ne demandait.

**Le second bug, trouvé en mesurant.** La même fonction **effaçait tout le
frontmatter** d'un document dont le frontmatter n'est pas du YAML valide.
`parse_document` tolère ce cas (§ 1.4) : il rend `frontmatter=None` et garde le
bloc brut. La fusion partait donc de `dict(doc.frontmatter or {})` — vide — et
réémettait un frontmatter réduit au seul champ fusionné. Vérifié, pas supposé,
sur `installation-x/installation-kb/environnement/apercu.md` : `type`, `title`,
`description`, `provenance`, `tags`, `aliases` et `timestamp` remplacés par une
seule ligne `last-verified`. **91 documents** des corpus installés sont dans cet
état — un `: ` non échappé dans un scalaire nu, une accolade dans une liste
flow. Ils sont désormais refusés (`test_un_frontmatter_illisible_n_est_pas_efface`).

**Mesure sur les corpus réels** (3 166 documents à frontmatter, cinq bases
installées, fusion d'un champ sur chacun) : **3 071 fusions fidèles (97 %)**,
95 refus — 91 frontmatters qui ne sont déjà pas du YAML valide, et 4 fois une
mise en forme que le round-trip ne reproduit pas (`{ by: …, at: … }`, réémis
sans les espaces intérieurs). Aucun refus ne porte sur un document dont le
frontmatter est valide et écrit dans une forme courante ; aucune fusion acceptée
ne modifie un champ non ciblé.

**Les 95 refus ont été traités à la source, pas contournés.** Un front-matter
illisible viole la conformance OKF 0.2 (« Every non-reserved `.md` file in the
tree contains a parseable YAML frontmatter block », cf.
[`J0-verification-okf.md`](J0-verification-okf.md)) : les 91 fiches ont été
réparées dans leurs dépôts respectifs (`installation-x` 48bc9c4,
`produit-x` cc275ec — écriture des scalaires changée, aucune valeur), et
les 4 fiches du guide du hub sont passées en style bloc pour leur champ
`generated` (`bundles/okf-hub-guide`, resync e1d5f22). **Mesure après
réparation : 3 166 fusions fidèles sur 3 166, aucun refus.** Le refus n'est
donc pas un plafond de couverture : il a servi de détecteur.

**Ce que fait le code.** `frontmatter.merge_frontmatter` fusionne dans l'objet
round-trip de `ruamel.yaml` (`YAML(typ="rt")`, `preserve_quotes=True`), ne
reprend de son émission que les corps des champs ciblés, recopie tout le reste
de la source (`_assembler`, depuis le 2026-11-08), puis **vérifie avant de
rendre**. La garantie vient de la vérification, pas du nom « round-trip » — qui
renormalise encore l'indentation :

| Contrôle | Refus si |
|---|---|
| contrat d'entrée (`safe_load`, maintenu **en plus** du round-trip, qui garde les tags inconnus comme données) | racine non-mapping, YAML illisible, tag inconnu |
| événements YAML | ancre, alias, clé de fusion `<<`, taille > 64 kio, profondeur > 20, > 5 000 nœuds |
| chargement round-trip | clés dupliquées (refus explicite, pas « la dernière gagne ») |
| **choix de l'indentation** : la première configuration dont la réémission du document non modifié redonne l'original au caractère près, à défaut la première qui le charge. Jusqu'au 2026-11-08, ce défaut était un refus (« normalisation résiduelle ») | aucune configuration ne charge le bloc |
| découpage par champ (marques du composeur, jamais une regex) | racine en style flow, deux clés sur une ligne, clé hors colonne 0 |
| **hors cibles** : préambule, lignes d'annonce, champs non ciblés et épilogue, comparés ligne à ligne par deux découpages indépendants de la source et du résultat — pas repris de l'assemblage | une ligne hors des corps des champs ciblés diffère, manque ou s'ajoute |
| représentation | un champ **non ciblé** dont le texte change, un commentaire déplacé, l'ordre des champs modifié, les lignes qui précèdent un champ modifiées |
| relecture du document entier par `mdutil.parse_document` | frontmatter plus délimité, corps modifié d'un seul caractère |
| sémantique, **sensible au type** (`True` ≠ `1`) | une valeur relue qui diffère de la valeur demandée |

Deux points de politique, testés indépendamment du corpus — les propositions
sont des données semi-fiables :

- **YAML 1.1 contre YAML 1.2.** `ruamel` résout en 1.2, PyYAML — le parseur du
  hub — en 1.1. Une chaîne que `safe_load` ne relirait pas à l'identique est
  mise entre quotes à l'émission : `yes`, `on`, `12:30` (sexagésimal en 1.1),
  `2026-09-16`. C'est le contrat d'entrée du hub qui arbitre. Dans une
  collection flow, PyYAML coupe de plus un scalaire nu sur `,?[]{}`, où 1.2
  admet `?` : une chaîne qui en contient y est aussi mise entre quotes.
- **Valeurs multilignes.** Émises en style double-quote, donc sur une seule
  ligne avec des échappements. Une ligne de continuation valant `---` clorait
  le frontmatter pour `parse_document`, qui reconnaît le délimiteur sur la
  ligne *strippée* (§ 3.2).

**Ce qu'un refus signifie.** Qu'un autre chemin de résolution conforme est
nécessaire pour ce lot — corriger le frontmatter à la source, typiquement. Pas
un contournement : recomposer un frontmatter complet à la main via
`edits[].content` **recréerait exactement le templating de chaînes que le
§ 1.7 interdit**, et le message d'erreur le dit. Le refus est atomique (§ 4.2).

**Le chapeau d'une fiche a sa cible.** Le texte entre le frontmatter et le
premier heading n'appartient à aucune section : avant le 14/10, le corriger
obligeait à réécrire le fichier entier, frontmatter compris — le même
templating. `edits[].section: "(préambule)"`, le libellé que `kb_search` donne
déjà à cette zone (§ B3), la remplace en laissant le frontmatter intact octet
pour octet (`test_preambule_remplace_le_chapeau_sans_toucher_le_frontmatter`).
`kb_read` ne l'accepte pas encore en `section` : le chaînage `kb_search` →
`kb_read` que vise § B3 casse sur un extrait de préambule, ce qui relève du
propriétaire de la spec, pas d'okf-review.

**Recopie des lignes non ciblées (2026-11-08).** Jusque-là, la fusion
réémettait le bloc entier et refusait tout frontmatter que ruamel ne
redonnait pas au caractère près : `{ by: …, at: … }` réémis sans ses espaces
intérieurs, une valeur alignée (`a:   1`), une indentation absente des
configurations essayées. Le refus protégeait bien les champs non ciblés, mais
il bloquait des fiches valides : 38 pages de deux bases installées,
normalisées à la main en `{by: …}` le 2026-10-25, faute de mieux. Le
propriétaire a écarté une consigne de normalisation dans les bases : OKF
n'exige qu'un YAML valide (conformance 0.2) et écrit lui-même
`generated: { by, at }` (§ 13.1, cf. [`J0-verification-okf.md`](J0-verification-okf.md)),
donc le hub doit accepter toute fiche OKF valide **sans réécrire ses lignes
non ciblées**.

- *Ce qui change.* `_assembler` part du texte source et n'y remplace que les
  corps des champs ciblés par ceux de l'émission ; un champ ajouté vient en fin
  de bloc. Les bornes de chaque champ sont celles du composeur de PyYAML, pour
  la source comme pour l'émission : on ne coupe jamais une ligne.
- *L'écart.* Le texte final est un assemblage de lignes entières : celles de
  la source, recopiées, et celles que ruamel émet pour les champs ciblés.
  Aucune valeur n'est insérée dans une chaîne ; chaque valeur écrite passe par
  ruamel, et le document entier est relu par `safe_load` et comparé, champ par
  champ, aux valeurs attendues.
- *La garde.* `_verifier_hors_cibles` refait deux découpages indépendants, de
  la source et du résultat, et exige que tout ce qui n'est pas le corps d'un
  champ ciblé soit identique ligne à ligne. Il couvre aussi un angle mort de
  la comparaison par champ, qui ne voyait pas une ligne vide supprimée dans
  l'épilogue, après la valeur du dernier champ
  (`test_une_ligne_vide_supprimee_dans_l_epilogue_est_refusee`). Un
  assemblage fautif est refusé (`test_un_assemblage_fautif_est_refuse`).
- *Mesure.* Sur les cinq bases installées, 682 fusions (un champ ajouté, un
  champ existant ciblé, sur chaque fiche) : **résultat identique à l'octet
  près** avant et après. Sur les 38 pages dans leur version d'avant le
  2026-10-25 : 76 fusions refusées avant, **76 acceptées après**, chaque
  fichier identique à l'original à la ligne ajoutée près.
- *Ce que l'écart laisse de côté.* Un champ **ciblé**, dans un document dont
  aucune configuration ne reproduit l'indentation, sort dans l'indentation de
  l'émetteur (`tags:\n- c` sous un `tags:\n      - a` d'origine) : c'est du
  contenu neuf, en YAML valide.

**Portée de la garantie.** « Aucun champ non ciblé ne change » est vérifié, pas
supposé — mais la méthode ne couvre pas tout : elle refuse là où elle ne peut
pas conclure — ancre, alias, racine en flow, deux clés sur une ligne. Une mise
en forme valide que ruamel ne reproduit pas n'en fait plus partie depuis le
2026-11-08 : ses lignes non ciblées sont recopiées. Pour un champ **ciblé**, seul le style du nœud
racine de l'ancienne valeur est repris — une liste flow reste flow, ce qui
importe autant que le reste sur ces corpus : une revue qui met `tags` à jour
casserait leurs lecteurs de la même manière que l'incident qu'elle corrige.
Ce qu'il y a sous ce nœud est du contenu neuf.

**Ce que l'écart ne couvre pas.** `review._resolve_proposal` continue de
produire le frontmatter des propositions résolues avec `yaml.safe_dump` : il
est **composé**, pas fusionné, sur un fichier que seul `kb_propose` a écrit —
il n'y a pas de représentation d'origine à préserver.

**Pour l'annuler.** Retirer `ruamel.yaml` des dépendances de `pyproject.toml`,
et remplacer dans `frontmatter.py` le round-trip par `safe_load`/`safe_dump`
en conservant la garde : la vérification par champ ne dépend pas de `ruamel`,
seul le nombre de fusions qui la passent en dépend — plus de résolutions
seraient refusées, aucune ne serait dégradée. Tests concernés :
`tests/test_frontmatter_merge.py` en entier. Pour annuler seulement la recopie
du 2026-11-08 : faire rendre à `_charger_round_trip` un refus quand aucune
configuration ne reproduit l'original, et rendre l'émission entière à la
place de `_assembler`. `_verifier_hors_cibles` peut rester : sur une émission
fidèle, il ne refuse que ce qui était déjà une perte.

### 5.5 Clés du mode équipe refusées dans la clé `http` (provisoire, rév. 4.9)

La spec (§ 4.1, § 4.7) donne à la clé `http` les clés du mode équipe —
`identity-header`, `groups-header`, `visibility`, `propose`. L'étape 1 de la
rév. 4.9 ne sert que le mode local : `HttpConfig.depuis` refuse ces clés, avec
leur motif, au lieu de les lire. **Motif** : les accepter sans appliquer
l'identité, la visibilité et le droit `propose` ferait d'une instance qu'on croit
fermée une instance ouverte à toutes ses bases pour qui joindrait le port ; un
refus au démarrage est la seule forme sûre d'un mode qui n'existe pas encore.
**Mesure** : `test_les_cles_du_mode_equipe_sont_refusees_pas_ignorees`.
**Pour l'annuler** : l'étape 2 (mode équipe) retire `CLES_EQUIPE` de
`transport_http.py` et construit `WebConfig` avec ces clés ; `admettre` et
`FiltreAcces` passent déjà par `visiteur_de` quand `acces.equipe`, et
`HttpConfig.acces` est déjà le `WebConfig` de `web` et de la réplique.

## 5 bis. Post-mortem — cooldown de re-scan : bug de l'amendement rév. 4.1, corrigé par la rév. 4.2

Contrairement au § 5, **ceci n'est pas un écart** : le code suit la spec à la
lettre, à jour de la rév. 4.2. Ce post-mortem existe pour que la trace du
raisonnement survive au correctif — pourquoi la lettre de la rév. 4.1 était
intenable, pas seulement ce que dit la version corrigée.

**Ce que demandait la rév. 4.1.** § 4.4.c amendé : tout `kb_list` déclenche la
découverte, « sous le même cooldown de 5 s et **le même compteur** que le
re-scan sur `UNKNOWN_BASE` — ce n'est pas un second mécanisme ». Or la rév. 4,
au même paragraphe, garantit qu'`UNKNOWN_BASE` déclenche toujours son propre
re-scan compensatoire avant de rendre l'erreur.

**Pourquoi les deux phrases ne peuvent pas être vraies ensemble.** Avec un
compteur unique, cette séquence — banale, pas un cas tordu — casse la garantie
de la rév. 4 :

1. un `kb_list` scanne et arme le compteur ;
2. une base est importée dans la seconde qui suit ;
3. un appel sur cette base lève `UNKNOWN_BASE` ;
4. le re-scan compensatoire est ignoré — cooldown encore actif ;
5. l'erreur part telle quelle, sans nouvelle tentative.

Détecté par `test_import_a_chaud_et_rescan_silencieux` (job bout-en-bout).

**Résolution.** Remonté au propriétaire du projet sous la clause de clôture
« en cas de conflit non identifié entre la rév. 4 et le présent amendement, la
rév. 4 prévaut et le conflit est remonté ». Intégré en **rév. 4.2** plutôt que
laissé en écart de code : le § 4.4.c garde un cooldown unique et un mécanisme
unique, mais un horodatage **par déclencheur** — `HubServer._last_silent_rescan`
est un dictionnaire indexé par déclencheur (`kb_list`, `UNKNOWN_BASE`), pas un
flottant.

**Ce que la correction préserve.** L'intention de la rév. 4.1 tient tout entière
dans sa deuxième moitié — « deux `kb_list` en moins de cinq secondes ne
provoquent qu'un seul parcours » — et elle reste vraie
(`test_deux_kb_list_rapproches_ne_scannent_qu_une_fois`). « Ce n'est pas un
second mécanisme » reste vrai aussi : une fonction (`_silent_rescan`), un
branchement (`RESCAN_BEFORE`, § 6 bis), un cooldown, une émission de
`tools/list_changed`. Seul l'horodatage est dédoublé.

**Coût.** Au pire deux parcours de `bases-dir` par fenêtre de 5 s au lieu d'un,
et seulement si les deux déclencheurs se présentent dans la même fenêtre. Chacun
garde son propre garde-fou : une boucle d'appels sur une base inexistante ne
scanne toujours qu'une fois par fenêtre
(`test_deux_unknown_base_rapproches_ne_scannent_qu_une_fois`).

Tests : `test_un_kb_list_ne_consomme_pas_le_rescan_d_unknown_base`,
`test_deux_unknown_base_rapproches_ne_scannent_qu_une_fois`.


---

## 5 ter. Post-mortem — un `kb_propose` « cassé » invisible au journal (21/09/2026)

Des sessions Claude Cowork ont signalé à plusieurs reprises un `kb_propose` qui
échouait, sur ce qu'elles décrivaient comme une erreur de parsing JSON, tandis
qu'un appel sans paramètre renvoyait normalement une erreur de validation. Le
journal du hub ne montrait rien pour les appels échoués : ni ligne de succès, ni
`INVALID_INPUT`. Une première hypothèse — un paramètre `base` manquant ou mal
transmis — était fausse : ces appels-là *atteignent* l'outil et sont journalisés.

**Cause réelle.** Le transport stdio du SDK MCP lit du JSON-RPC **délimité par
sauts de ligne** : un message = une ligne physique. Quand le client sérialise
mal le champ `content` — guillemet, antislash (chemins Windows, échappements CSS
comme `\2192`) ou saut de ligne **non échappés** — la charge utile cesse d'être
du JSON valide sur une seule ligne. Le SDK la rejette (`ValidationError`) *avant*
tout routage vers un outil `kb_*`, renvoie l'erreur au client, puis **laisse
tomber l'objet en silence** côté serveur. Reproduit sur l'étape de validation
exacte du transport (`types.jsonrpc_message_adapter.validate_json` par ligne) :
un `content` bien échappé passe ; un guillemet, un antislash, un saut de ligne ou
une tabulation bruts échouent ; un appel à zéro paramètre, JSON valide, passe et
atteint l'outil — d'où l'asymétrie observée. Le serveur accepte par ailleurs
sans perte accents, tirets, emoji, caractères hors BMP, URL longues et contenus
de 15 Ko dès lors que le JSON est bien formé. **La faute est côté client** (son
encodage des arguments), pas dans le hub.

**Ce qui a été fait, et ce qui ne peut pas l'être.** On ne peut pas récupérer un
message que le transport ne sait pas lire : l'identifiant de requête lui-même
peut être illisible, il n'y a rien à quoi répondre proprement, et le hub n'a pas
la main sur la sérialisation du client. La seule correction possible côté hub est
donc d'**observabilité** : le relais `_tee_read_stream` (`__main__.py`) journalise
tout objet `Exception` transitant sur le flux de lecture — sans son corps, qui
peut être volumineux ou corrompu — puis le réémet inchangé, laissant au SDK son
comportement protocolaire. Ainsi, la prochaine occurrence apparaît dans
`hub.log` au lieu de n'y laisser aucune trace. Le correctif de fond appartient au
client MCP (échapper correctement `content`) ; ce dépôt ne peut pas l'appliquer.

Tests : `test_transport_logging.py`
(`test_le_relais_journalise_les_exceptions_et_transmet_tout`,
`test_aucun_journal_sans_exception`).

---

## 6. Questions ouvertes du § 11 — comment elles ont été tranchées

| § | Question | Décision |
|---|---|---|
| 11.1 | Estimation de tokens | Caractères/4, `textutil.CHARS_PER_TOKEN`. Le plafond s'applique **par bloc entier** : la sortie s'arrête sur un résultat complet, jamais au milieu. Un premier bloc plus gros que le budget entier est tout de même émis — mieux vaut une sortie trop longue que vide. |
| 11.2 | Format de la table des headings | Liste indentée par niveau, avec la taille approximative de chaque section en octets. Le texte du heading est donné **brut** (formatage inline conservé) pour qu'un `section:` recopié tel quel fonctionne. |
| 11.3 | Interopérabilité du verrou | **Vérifiée : elle fonctionne.** `flock(1)` et `fcntl.flock` s'excluent mutuellement sur le même fichier, dans les deux sens (`test_okf_lock_bloque_le_serveur`, `test_le_serveur_bloque_okf_lock`). Le wrapper reste en shell ; il ne délègue à Python que la résolution `name` → répertoire, qui exige un parseur YAML. |
| 11.4 | Normalisation des headings | Même fonction des deux côtés (`mdutil.normalize_heading`). Périmètre : images → alt, liens `[t](u)` et `[t][ref]` → `t`, backticks, `*`/`**`/`***`/`~~`, espaces réduits, casse ignorée. **`_` seulement hors position intra-mot** : sans cette réserve, un heading `` `kb_read` `` se normalisait en `kbread` et ne correspondait plus à lui-même. |

---

## 6 bis. Décisions d'implémentation de l'amendement rév. 4.1

L'amendement laissait quelques points à l'implémenteur. Voici ce qui a été
décidé, et pourquoi.

| Point | Décision | Motif |
|---|---|---|
| Où brancher le re-scan de `kb_list` (§ B2) | Dans `server.on_call_tool`, via `RESCAN_BEFORE`, **pas** dans `list_tool.run` | Les modules de `tools/` reçoivent un `Registry`, pas le serveur : eux ne connaissent ni le cooldown ni la session à notifier. Le brancher là aurait dupliqué le *mécanisme* — exactement ce que l'amendement interdit (« pas un second mécanisme »). Dédoubler le seul horodatage, en revanche, était nécessaire : § 5 bis, intégré en rév. 4.2. |
| Ancre de section d'un extrait (§ B3) | La **ligne touchée**, pas le début de la fenêtre | La fenêtre de contexte déborde de deux lignes et peut mordre sur la section précédente ; annoter avec le heading de celle-ci enverrait `kb_read` au mauvais endroit. |
| Forme du libellé de section (§ B3) | Texte **normalisé** (`Heading.normalized`) | L'amendement le dit explicitement (« le texte normalisé du heading, même normalisation que § 5.3/§ 11.4 »). Le texte brut aurait aussi fonctionné pour le chaînage — `normalize_heading` est idempotente sur lui — mais la spec fait autorité, et le normalisé garantit le round-trip sans hypothèse. |
| Filtre `submitted_by` (§ B1) | Correspondance **exacte, casse ignorée** | Un champ déclaratif est saisi à la main : `Human:Alice` et `human:alice` sont la même intention. Une correspondance partielle, elle, ferait fuiter les propositions d'un homonyme. |
| Frontmatter « illisible » (§ B1) | Frontmatter **absent ou non parseable** | Un frontmatter présent mais incomplet reste affiché avec `(non renseigné)` : c'est une information, pas une erreur. Absent, la proposition n'a pas d'identité exploitable — on ne devine pas. |
| `NOT_FOUND` sur `submitted_by` | **Non** — résultat vide | Un contributeur qui n'a encore rien déposé n'est pas une erreur. `NOT_FOUND` reste réservé à un `id` explicitement demandé et introuvable. |
| Statut de gouvernance inconnu (§ B5) | Vaut `stable`, avec avertissement au journal | `status: brouilon` ne doit pas basculer silencieusement une base en brouillon, ni faire échouer la lecture des règles (§ 1.4). |

**Une base meta ne bénéficie d'aucun traitement de faveur dans le code.**
`server.META_BASES` ne fait qu'une chose : décider si le nom est annoncé dans les
`instructions`, et seulement quand la base est réellement déployée — annoncer un
guide absent coûterait à chaque session un aller-retour pour un `UNKNOWN_BASE`.
Aucun outil ne les traite différemment, et le hub fonctionne sans elles.

**Les bases livrées ont leur source dans le dépôt, jamais leur instance.**
`bundles/` porte la source ; `bases/` reste ignoré par git. Ce n'est pas une
préférence esthétique : `gitops.commit_paths` exécute `git -C <racine du
bundle>`, donc une base qui ne serait qu'un sous-répertoire du dépôt du hub ferait
qu'un `kb_propose` **commite sur la branche `main` du hub**, sans erreur — c'est
vérifié, pas supposé. Ignorée par git, elle casse dans l'autre sens : `git add`
échoue et tout `kb_propose` rend `IO_ERROR`.

**Une base qui a un dépôt canonique est clonée, jamais semée.**
`bundles/upstreams.yaml` déclare ces dépôts. Semer produirait sur chaque machine
une histoire git sans rapport avec la sienne : les propositions déposées dessus
seraient irrécupérables, et l'invariant d'audit du § 6.2 — « exactement deux
commits par proposition » — porterait sur une histoire parallèle. Un clone qui
échoue **ne retombe jamais sur un semis** : la base reste absente, avec au journal
la commande de rattrapage. Absente se voit tout de suite ; orpheline se découvre
le jour où l'on veut remonter six mois de contributions.

Le déploiement tourne au démarrage du processus (`__main__`), pas dans
`HubServer.__init__` : les tests construisent des serveurs par dizaines, et la
découverte doit rester sans effet de bord. Il est **idempotent** — il ne crée que
ce qui manque — et **concurrent-safe** sans verrou de base, lequel serait
impossible ici puisque son fichier vit dans le bundle qui n'existe pas encore :
l'arbre est bâti dans un répertoire temporaire préfixé d'un point, au sein de
`bases-dir`, puis publié par un `os.rename()` atomique. La découverte saute les
répertoires cachés, donc un scan concurrent ne peut pas enregistrer un bundle à
moitié copié.

**La dérive d'un corpus meta est gardée par des tests, pas par des intentions.**
`tests/test_bases_meta.py` lit les `SCHEMA` du code comme source de vérité et
échoue si un corpus cite un outil qui n'existe plus, attribue à un outil un
paramètre absent de son schéma, ou introduit un tableau de référence. C'est le
seul mécanisme qui rendait acceptable d'écrire sur les outils ailleurs que dans
leurs descriptions.

Il lit `bundles/`, versionné, et non `bases/`, ignoré par git. La différence est
tout sauf cosmétique : la CI part d'un checkout neuf, donc tant que la source
vivait hors du dépôt, ces tests se contentaient de `skip` — le garde-fou ne
tournait nulle part.

**Aucun nouvel écart assumé.** Les sept points ci-dessus sont des précisions
d'implémentation à l'intérieur de ce que la spec autorise, pas des déviations —
la section 5 reste à deux écarts.

---

## 6 ter. Décisions d'implémentation de `kb_search` multi-bases (§ 10.3)

La spec pré-cadrait deux contraintes non négociables (plafond global unique
réparti, résultats groupés par base) et laissait le reste à l'implémenteur.

| Point | Décision | Motif |
|---|---|---|
| Algorithme de répartition du plafond | Parts égales entre bases **encore actives** (qui n'ont pas épuisé leurs résultats), reliquat redistribué en boucle | Un partage figé (`max_results // n`) gâcherait du budget dès qu'une base a moins de résultats que sa part — la spec dit « réparti », pas « divisé à parts fixes ». `search_tool._allocate_quota`, testée isolément. |
| Coût du calcul de disponibilité par base | Un seul appel `run_search(base, ..., max_results)` par base, jamais deux | `run_search` scanne tout le corpus via ripgrep quel que soit `max_results` — celui-ci ne fait que trancher la liste triée en sortie. Demander `max_results` (le plafond global, forcément ≥ toute part finale) donne donc un pool de candidats suffisant pour la répartition, sans second passage ripgrep. |
| Nom unique (chaîne) vs. liste à un élément | Sortie **strictement identique** à l'existant (pas d'en-tête `## Base :`) | Non-régression explicite : `base: "nom"` reste l'appel majoritaire, sa sortie ne doit ni changer de forme ni casser un appelant qui la parse. Le groupage n'apparaît qu'à partir de deux bases interrogées. |
| Nom inconnu dans une liste | `UNKNOWN_BASE` immédiat, **avant** toute recherche — jamais un repli silencieux qui ignore le nom fautif | Cohérent avec le comportement déjà existant à un seul nom (§ 5, `unknown_base`) ; un repli silencieux masquerait une faute de frappe au lieu de la signaler. |
| `base: "*"` sans base enregistrée | Message informatif, pas `INVALID_INPUT` | `"*"` est une intention méta (« tout ce qui existe »), pas la désignation d'un nom précis : zéro base est un état du hub, pas une erreur d'appel. |
| Base sans résultat, en sortie groupée | Absente de la sortie (pas de groupe vide) | Une base vide n'ajoute aucune information ; la même logique s'applique déjà à un nom unique (« Aucun résultat », pas un bloc vide). |

**Aucun écart assumé.** Les deux contraintes pré-cadrées sont respectées à la
lettre ; les points ci-dessus sont des précisions d'implémentation à
l'intérieur de ce qu'elles laissaient ouvert — la section 5 reste à deux
écarts.

---

## 6 quater. Décisions d'implémentation de la synchronisation remote au démarrage (§ 4.5)

Le § 4.5 laissait tout ouvert (« [v1+] : politique de synchronisation
outillée »), sous la seule contrainte non négociable du § 4.4 : pas d'état
partagé entre instances, pas de démon.

| Point | Décision | Motif |
|---|---|---|
| Déclenchement | Au démarrage de **chaque instance** de serveur (`__main__.main`, avant `HubServer(config)`, donc avant la première découverte), désactivable par `sync-on-start: false` | Un rescan ou une synchronisation « partagée au niveau du hub » a déjà été rejeté pour ce motif exact (§ 4.4.c) ; un point unique et explicite du cycle de vie d'une instance, comme `bootstrap.deploy_missing`, ne suppose ni état partagé ni processus séparé. |
| Ordre | Toutes les bases en même temps, un fil par base ; la découverte attend la dernière | L’ouverture coûte le remote le plus lent, pas leur somme : 22 à 72 s relevées le 2026-12-23 pour 7 bases traitées une à une, les clients abandonnant. |
| Portée | Seules les bases avec un remote configuré (`git remote` non vide) ; une base semée depuis `bundles/` n'en a pas | § 4.5 ne parle que du « cas de l'import par clone » ; forcer un remote sur une base semée n'a pas de sens. |
| Mécanique git | `fetch` puis comparaison par `merge-base --is-ancestor` dans les deux sens, plutôt qu'un `git pull --ff-only` direct | Distingue explicitement quatre cas (déjà à jour, fast-forward possible, local en avance, divergence) au lieu de devoir *parser* le message d'erreur de `pull` pour les séparer — la divergence doit être **signalée**, pas seulement échouer silencieusement dans un statut de sortie. |
| Local en avance sur l'amont | Aucune action (pas de push) | Des propositions locales commitées par `kb_propose` mais jamais poussées sont le cas normal en v0 ; le § 4.5 est explicite : aucun push automatique. |
| Divergence (HEAD et l'amont ont chacun des commits que l'autre n'a pas) | Signalée dans `hub.log`, jamais fusionnée ni écrasée | Contrainte du § 4.5 (« un pull qui écrase des propositions locales non poussées est de la responsabilité de l'opérateur ») : la responsabilité reste manuelle, le hub ne force jamais. |
| Concurrence avec `kb_propose` | Séquence fetch+merge exécutée sous `locking.base_lock`, comme le commit de proposition | Un `merge --ff-only` avance HEAD et modifie le working tree via l'index partagé (`.git/index`) — contrairement au commit de proposition qui passe par un index temporaire. Sans le verrou, une synchronisation et un `kb_propose` concurrents pourraient s'entrelacer sur l'index partagé. |
| Remote injoignable, base sans branche amont, ou verrou non acquis (`BASE_BUSY`) | Jamais bloquant : journalisé, la base reste dans son état courant jusqu'au prochain démarrage | Même principe que `bootstrap.deploy_missing` (§ 2) : un hub qui ne peut pas se synchroniser démarre quand même. |

**Aucun écart assumé** vis-à-vis du § 4.4 ou du § 4.5 : le mécanisme est un
point unique par instance, sans état partagé, et ne pousse jamais.

---

## 6 septies. Décisions d'implémentation d'`okf-review verify` (rév. 4.3)

Origine : la skill de revue, générique et publiée avec le hub, s'était chargée
en six semaines de tout ce que le `--dry-run` ne voit pas dans des bases
particulières — comment monter une copie, quels scripts y lancer, ce que chacun
refuse. Le propriétaire a ouvert le § 8 (exécution du code d'une base) dans le
périmètre le plus étroit : spec rév. 4.3.

| Point | Décision | Motif |
|---|---|---|
| Où vit la liste des contrôles | Dans la base : `governance.checks` du manifeste | La base sait comment se vérifier ; une liste tenue côté hub dériverait à chaque nouveau script, et nommerait des bases privées dans un dépôt public. |
| Qui approuve | L'opérateur, dans `hub-config.local.yaml` (`trusted-checks`), **par base** | L'approbation suit la confiance réelle : on approuve le code des scripts d'une base, pas des lignes de commande, qui ne figent pas ce qu'elles lancent. Le fichier est local parce qu'il nomme des bases. |
| Qui lance | `okf-review verify` seul, jamais le serveur MCP | Une session consommatrice ne doit pas pouvoir faire exécuter le code d'une base (§ 1.3, § 8) ; la revue est déjà en ligne de commande. |
| Refus sans approbation | Avant toute copie, avec les commandes déclarées et la ligne à ajouter ; contrôlé une seconde fois sur les manifestes de la copie | Un `verify` qui rejouerait les plans en sautant silencieusement les contrôles donnerait une fausse assurance. La copie exécute les manifestes de HEAD : un manifeste modifié sans être commité ne doit pas faire passer des commandes que personne n'a approuvées. |
| Ce qui est copié | **Toutes** les bases du hub, clonées depuis HEAD dans un hub jetable (`bases/`, `hub-config.yaml` minimal) | Les contrôles lisent leurs voisines par chemin relatif (`../<base>/…`). Un lien symbolique vers les vraies leur aurait permis d'y écrire ; un clone local partage les objets par liens physiques : 8 s pour sept bases et 270 Mo. |
| Rejeu des plans | `apply_plan` réel dans la copie, un commit par plan, dans l'ordre donné ; `<base>:<chemin>` pour un lot sur plusieurs bases | Le même code que l'exécution réelle, pas un simulateur ; un contrôle qui lit une voisine voit les plans de la voisine déjà appliqués. |
| Moment des contrôles | Après le dernier plan par défaut ; `--each` après chaque plan, avec retour à HEAD entre deux | Un `check_all` de plusieurs minutes, relancé après chaque plan, rendait la vérification d'un lot impraticable ; `--each` sert à désigner le plan fautif. Le retour à HEAD remet les vues régénérées dans l'état contre lequel le plan suivant a été rédigé. |
| Exécution d'une commande | `shlex.split` à la lecture du manifeste, `subprocess` sans shell, `cwd` = la base dans la copie, arrêt au premier échec par base | Pas d'enchaînement ni d'expansion cachés dans une chaîne ; une vue qui n'a pas pu être régénérée rendrait les contrôles suivants trompeurs. |
| Journal | Celui de la copie, pas `hub.log`, le temps de la vérification | Le journal partagé dirait « commit … dans <base> » pour une intégration qui n'a pas eu lieu. |
| Copie conservée | En cas d'échec (ou `--keep`), avec un journal par commande | On examine l'état exact qui a échoué, sans le reconstituer. |

**Aucun écart assumé** : le § 8 est amendé, pas contourné.

---

## 6 octies. Décisions d'implémentation de la rév. 4.4 — dépôts publics et après-résolution

| Point | Décision | Motif |
|---|---|---|
| Où arrêter une fuite vers une base publique | Au dépôt : `kb_propose` refuse, rien n'est écrit | Le commit de soumission fait entrer le texte dans l'historique ; rejeter à la revue le garderait dans `rejected/`, et la poussée suivante le publierait. C'est par là que des noms d'objets étaient entrés dans la base de retours. |
| Refuser ou expurger | Refuser, en citant les termes trouvés | Expurger modifierait le texte d'une session à son insu ; refuser lui dit quoi reformuler. |
| Quelles bases sont publiques | Livrées **et** clonées d'un dépôt canonique, plus `public-bases` | Le catalogue (`upstreams.yaml`) peut lister d'autres bases ; seules celles que le hub livre sont publiques par construction. |
| Quels termes | Nom, répertoire et répertoire de corpus de chaque base installée non livrée, plus `private-terms` | Déduits de la machine : une liste versionnée publierait ce qu'elle protège. Le nom de corpus compte : le test de neutralité étendu a trouvé, dès son premier passage, un nom de corpus privé que la réécriture d'historique avait laissé. |
| Correspondance | Insensible à la casse ; seuls une lettre ou un chiffre accolés l'empêchent | Un terme collé par un tiret ou un souligné (`cowork-<terme>`, `<terme>_vw`) est publié tout autant : c'était la forme d'un `submitted_by` passé. |
| Hooks git | `pre-commit` (ajouts et chemins indexés), `commit-msg`, `pre-push` (ajouts, messages, auteurs de chaque commit poussé) ; activés par `okf-hub setup` et à l'installation d'une base publique | Un test ne protège que si on le lance ; un hook protège à chaque fois. Le `pre-push` examine une branche nouvelle sur tout ce qu'aucun remote ne connaît : une vieille branche locale d'avant nettoyage ne repasse pas. Il a bloqué, à son premier usage, un commit dont l'auteur portait une adresse personnelle. |
| Les commits du hub | Inchangés : `--no-verify` et `core.hooksPath=/dev/null` | Les hooks d'un bundle ne doivent jamais tourner sur l'initiative d'une session (§ 3.2) ; le refus au dépôt couvre ce que le hub écrit. |
| `resolve` sur une suite de plans | Un commit par plan, dans l'ordre ; un plan dont toutes les propositions sont résolues est sauté ; à moitié résolu, refusé | « Une résolution = un plan = un commit » tient ; la reprise remplace les scripts reprenables écrits à la main. Un état à moitié résolu ne correspond à aucune exécution du plan : on ne le devine pas. |
| `--checks` | Contrôles hors verrou, puis commit des chemins modifiés hors `proposals/` (et hors `__pycache__`), sous le verrou, en un commit `regen:` portant un trailer `Checks:` par commande | Un `check_all` de six minutes sous verrou ferait échouer tout `kb_propose` en `BASE_BUSY` ; `kb_propose` n'écrit que dans `proposals/`. Le répertoire de travail doit être propre au départ : sinon on commiterait les brouillons de l'opérateur avec les vues. |
| Refus de `--checks` | Approbation, contrôles déclarés et arbre propre vérifiés avant la première résolution ; `--dry-run --checks` refusé (c'est `verify`) | Une commande refusée ne doit rien avoir fait. |

**Aucun écart assumé** : rév. 4.4 de la spec.

---

## 6 quinquies. Décisions d'implémentation de la navigation dans `kb_read`

Origine : un diagnostic architectural externe (propriétaire du projet, retour
d'usage réel), vérifié avant tout code contre le contenu effectif des trois
bases déployées — pas contre une hypothèse. Deux points confirmés comme des
lacunes réelles : les liens interbases (`[…](produit-x:/…)`) sont une
convention déjà massivement utilisée dans le corpus mais que `kb_read` ne
résolvait pas ; et un chemin `source_xml` de frontmatter, relatif à la racine
du bundle et pas à `corpus-dir`, avait déjà produit un `NOT_FOUND` muet en
usage réel (`referentiel-x/AGENTS.md` : « c'est arrivé »).

| Point | Décision | Motif |
|---|---|---|
| Où reconnaître le lien interbase | Dans `path` de `kb_read` uniquement, pas dans `kb_search` | La convention sert à *suivre* un lien déjà trouvé dans un contenu lu, pas à cadrer une recherche ; `kb_search` documente déjà la base de chaque résultat. |
| Portée du préfixe reconnu | Motif `^[a-z0-9-]+:/` — le même que `name` de manifeste (§ 3.3) | Aucun chemin de corpus documenté n'utilise `:` ; le motif ne peut pas confondre un vrai chemin avec un lien. |
| Préfixe qui ressemble à un lien mais ne correspond à aucune base enregistrée | Traité comme un chemin littéral (résolution normale, donc en général `NOT_FOUND`) | Un `UNKNOWN_BASE` sur un faux positif serait plus surprenant qu'utile — la spec § 5 réserve déjà ce code à un `base` explicitement fautif, pas à une coïncidence de syntaxe. |
| `base` en désaccord avec le préfixe du lien | Le préfixe du lien gagne, `base` est ignoré pour cet appel | C'est exactement le scénario d'usage : une session qui lit une base rencontre un lien vers une autre et le recopie tel quel, sans recomposer l'appel à la main. |
| Où enrichir le message `NOT_FOUND` | Seulement quand le chemin, résolu sous `corpus-dir`, n'y existe pas — jamais quand la résolution sort de `corpus-dir` (`..`, symlink) | Ces deux échecs empruntent des branches distinctes du code existant. Enrichir uniquement la première laisse le mécanisme de confinement du § 5.3 — celui que gardent `test_traversee_de_chemin_rejetee` et `test_symlink_sortant_du_corpus_rejete` — byte pour byte inchangé : aucune information sur le système de fichiers hôte ne peut fuiter par ce biais. |
| Portée de la vérification « fichier réel ailleurs » | Confinée à `self.root` (racine du bundle), par une résolution canonique et une vérification d'inclusion indépendantes — même mécanique que le confinement à `corpus-dir` | Un chemin qui, une fois recalculé depuis la racine du bundle, s'évaderait lui aussi (via `..` ou un symlink) ne déclenche pas le message enrichi : il retombe silencieusement sur le message générique. |
| Fichier « réel ailleurs » qui est dans le corpus (2026-11-02) | Si le fichier trouvé depuis la racine du bundle est sous `corpus-dir`, c'est le document lui-même, préfixe en double : le message donne son chemin relatif au corpus, après l'avoir fait passer par `resolve_document` ; un fichier exclu ou introuvable retombe sur le message générique | Le message de 2026-09-10 rangeait ce cas parmi les fichiers « source ou de travail, hors du corpus » : il aidait à trouver le bon chemin en en donnant une raison fausse (relevé par la roadmap d'`okf-hub-feedback`, reproduit sur trois bases dont `GOVERNANCE.md` montre l'arborescence du dépôt). La suggestion passe le même confinement qu'une lecture : elle ne peut désigner que ce qu'un `kb_read` lirait. |

**Aucun écart assumé.** Les deux ajouts sont strictement additifs à ce que la
spec encadre : `kb_read` reste un outil de lecture confiné à `corpus-dir`
(§ 5.3), au même plafond d'erreurs (§ 5) ; rien n'élargit ce qu'une session
peut lire, seulement ce qu'elle peut comprendre d'un échec ou enchaîner sans
recomposer un appel à la main.

Tests : `tests/test_read.py`, sections « liens interbases », « diagnostic
hors-corpus » et « chemin préfixé par corpus-dir ».

---

## 6 nonies. Décisions d'implémentation de la consultation (rév. 4.5)

Conçue sous-ensemble par sous-ensemble contre le code et les 8 bases réelles du
poste de développement (3 733 documents, 32 356 liens) le 2026-10-29 ; les
mesures ci-dessous en viennent. Le « pourquoi » d'ensemble est dans
`CONCEPTION-consultation.md`.

| Point | Décision | Motif |
|---|---|---|
| Invalidation du modèle | Signature = parcours `stat` du corpus (chemin, `mtime_ns`, taille) + profil, vérifiée au plus toutes les 2 s | 80 ms pour tout le hub. `git status` ne voit pas un fichier déjà modifié qui l'est une seconde fois (vérifié) ; il ne verrait pas non plus un fichier ignoré. |
| Lecture des frontmatters | `CSafeLoader` (chargeur sûr compilé) via `parse_document(loader=)` | 0,41 s au lieu de 2,79 s, aucune divergence sur les 3 733 frontmatters. Les outils existants gardent `safe_load` : leur sortie ne change pas d'un octet. |
| Extraction des liens | Expression régulière, par paragraphe, hors code ; liens automatiques compris | 1,8 s contre 17,4 s par le parseur du rendu. Les deux trouvent exactement les mêmes 32 356 liens, une fois relevée la limite d'imbrication du parseur. Le classement des cibles est une seule fonction (`liens.classer`), pour l'index comme pour la page. |
| Imbrication du rendu | `maxNesting` 200 ; atteinte détectée au niveau des jetons, source montrée | À 20 (défaut), markdown-it abandonne en silence la suite d'un document : une fiche réelle aux listes sur 12 niveaux était rendue à 14 Ko sur 154 Ko. La carte des jetons ne le révèle pas (le bloc englobant s'étend jusqu'à la fin) ; le niveau, si. |
| Dates de commit | Un `git log --name-only` par base, à la demande, en cache par HEAD ; `git log -1` pour une seule page | Jusqu'à 1,6 s sur un gros historique : seuls `older_than_months` et les vues de fraîcheur en ont besoin. |
| Liens entrants | Index unique, toutes bases, reconstruit quand une génération change | 0,14 s. Le filtrage par visibilité est l'affaire de l'appelant. |
| Lecteur partagé | `Lecteur.de(registry)`, attaché au registre | Les outils gardent l'interface `run(registry, arguments)` ; un test qui fabrique son registre a son lecteur. |
| Profil | Clés et rôles en anglais, vocabulaire de la base dans sa langue | Le schéma v0, le manifeste, OKF et les paramètres d'outils sont en anglais ; deux langues pour un même vocabulaire étaient une friction. Changer coûtait un module avant que les bases écrivent leur profil. |
| `kb_find` | Total exact toujours forcé hors budget ; types rappelés si un `type` ne trouve rien dans aucune base interrogée ; sortie structurée | Une absence doit être prouvable en un appel ; une faute de frappe ne doit pas passer pour une absence ; une autre interface ne doit pas analyser du texte. |
| Fraîcheur des vues | La vue `freshness` ne retient que les provenances qui déclarent une preuve, et sépare celles dont aucune date de source n'existe | Reprend la sémantique des outils de ré-audit des bases : un constat de terrain n'a pas de source à confronter, et « dernier commit » n'est pas « dernière confrontation ». `kb_find` dit l'origine de chaque date. |
| Gabarits | Jinja2, échappement automatique, `StrictUndefined` | § 1.7 en esprit : un format structuré ne se produit pas par concaténation. Les morceaux surlignés d'un extrait sont échappés par le gabarit, jamais par le moteur. |
| Points d'entrée web | Synchrones | Starlette les exécute dans son pool de fils : git et ripgrep restent hors de la boucle d'événements. |
| Re-scan du processus web | `HubServer._silent_rescan("web")`, câblé par `__main__` | Un seul mécanisme (§ 4.4.c) ; l'observateur seul ne voit pas un manifeste modifié. `web/` n'importe pas `server`. |
| Mode équipe | `trusted-proxies` (défaut : bouclage), adresse du pair TCP ; `proxy_headers=False` | Le proxy peut vivre dans un autre conteneur sans qu'un client direct puisse choisir son identité. |
| Images | Types d'image seulement, confinées comme un document, SVG sous `sandbox` | La généricité l'exige, même si aucun corpus installé n'en contient ; la politique `sandbox` empêche un SVG d'exécuter quoi que ce soit, même ouvert seul. |
| Vue `graph` | Figure SVG en cercle jusqu'à 40 documents, liste d'adjacence toujours | Aucun script ; au-delà, une figure ne se lit plus. |
| Disposition des figures (`web/figure.py`) | Ordre sur le cercle qui croise le moins d'arêtes, cherché exhaustivement jusqu'à 8 nœuds ; nœuds isolés sous le cercle ; arcs courbés vers leur gauche, épaisseur logarithmique, étiquette en pastille sur l'arc ; noms vers l'extérieur, avec halo | Relecture du 2026-10-29 : sur le hub réel, l'ordre alphabétique croisait 7 arêtes et deux étiquettes tombaient au même milieu ; l'ordre cherché n'en croise aucune. Vérifié par capture d'écran, pas seulement par le HTML. |
| Alerte du graphe | Total des références des bases qui ne déclarent pas `cites`, et la déclaration qu'impliqueraient les références observées, cycle éventuel compris | Le § 3.3 se tait sur une base qui ne déclare rien ; l'alerte d'ensemble dit ce que rien ne contrôle sans déroger à cette règle, et donne la ligne à écrire. |
| Extraits de recherche | Ligne du frontmatter → le champ et sa valeur (`title`, déjà l'intitulé, omis) ; corps débarrassé de sa syntaxe markdown, lignes repliées | Le YAML brut et le défilement horizontal des extraits masquaient l'information. |
| Pagination | Recherche : tout le classement (25 par page sur une base, aperçu de 8 et lien sur plusieurs) ; propositions : 50 par page, effectifs par statut, lues par `CSafeLoader` | 360 propositions faisaient une page de 230 Ko, ressentie comme un clic sans effet. `collect(loader=)` : l'outil MCP garde `safe_load`. |
| Formulaire de l'Explorer | `<datalist>` des valeurs présentes (types, tags, sections, dossiers), une ligne d'aide par champ, exemples cliquables tirés des données | Saisie assistée sans script ; un exemple montre un critère mieux qu'une explication. |
| 404 | Suggère `/b/<base>/` quand l'URL nomme une base ouverte au visiteur, et rappelle le schéma d'adresses | `/b/` ne se devine pas ; une base fermée n'est jamais suggérée. |
| Explorer (rév. 4.6) | Une page pour le texte et les critères ; le texte filtre en ET strict (`issue.partial` ⇒ aucun résultat) ; répartition calculée sur tout le résultat, liée à la requête qui ajoute la valeur ; critères actifs en étiquettes ; propositions en attente cherchées à part | Les deux pages de la rév. 4.5 avaient la même forme pour deux questions ; un humain veut souvent les deux à la fois. MCP garde deux outils (§ 1.5). |
| Dérive amont | Date de commit de la cible > max(dernier commit, dernière vérification) de la fiche ; un `git log` par base, en cache par HEAD, le résultat en cache par génération et HEADs ; préchauffée au démarrage de `okf-hub web` | Mesuré le 2026-10-29 : 11 fiches en dérive sur 57 dans la base d'installation, 416 dans le référentiel ; 2,6 s au premier calcul (le `git log` de la base produit), puis instantané. |
| Impact, citations | Parcours en largeur sur l'index des liens entrants, sommaires et journaux exclus comme sources ; limité aux bases visibles | Un sommaire cite tout : il ferait de chaque fiche un pilier et de chaque erreur une catastrophe. |
| Cache des propositions | Dans le `Hub` du processus web, invalidé par un parcours `stat` de `proposals/` | Chaque fiche consulte toutes les propositions de sa base pour sa généalogie ; 360 fichiers relus à chaque page coûtaient 0,4 s. |
| Avis | `Requete.avis`, rendu en tête de page | Un statut, une base, un tri, une semaine incompris sont dits, comme partout ailleurs dans le hub. |
| Chronologie | Par semaine ISO ; les dépôts de propositions masqués par défaut | Un mois du hub réel : 1 785 événements, dont 1 025 dépôts, soit une page de 575 Ko. |
| Hiérarchie visuelle (relecture du 2026-10-29) | Quatre tailles de texte et une pour les chiffres, une échelle d'espacements ; bleu pour ce qui se clique seulement, ambre pour ce qui demande une action, couleurs de statut réservées ; badges neutres | « Tout a le même poids » : la page se lisait comme un long texte, pas comme un outil. |
| Couleur par base | Six teintes, dans un ordre qui passe le validateur sur les deux fonds (séparation des voisines, daltonisme) ; un cyan au lieu de l'aqua de la palette de référence — en sombre, aqua et vert mesuraient ΔE 11,9, sous le seuil de 15 de la vision normale ; cyan et vert : 23,1 ; ni ambre ni rouge avant la septième base ; une **forme** de pastille par rang (rond, carré, losange, triangles, croix…) ; bases du hub en gris, formes creuses distinctes ; rang parmi les bases *installées* | Six teintes ne passent pas l'épreuve de toutes les paires (la palette de référence le dit : trois au plus) ; la forme et le nom portent l'identité là où la couleur ne suffit pas. L'ambre est la couleur de l'action, le rouge celle du critique. Une teinte suit son entité, jamais son rang dans une vue filtrée. |
| Script | Un seul, `static/okf.js` : palette Ctrl+K (un `<dialog>` qui lit `/aller?liste=1` pendant la frappe et en insère la liste), J/K (liens `rel=next/prev`), boutons « copier », filtres appliqués au changement (`form.auto`), champ grisé tant que celui dont il dépend est vide (`data-suppose`), section courante du sommaire ; `script-src 'self'`, rien en ligne | La page fonctionne sans : la palette est une page servie, chaque bouton reste masqué tant que le script ne l'a pas activé. Lire une page HTML que le hub sert déjà n'ouvre pas de contrat d'échange : ce n'est pas l'API que le § 1.2 exclut. |
| Saut (`/aller`) | Base, référence, identifiant de proposition, titre exact unique : redirection ; sinon la liste groupée — bases (nom ou titre), fiches (titre ou synonyme exact, début, contenu, tous les mots, chemin ; le plus court d'abord, 30 au plus), propositions (identifiant ou objet, en attente d'abord, 8 au plus), recherche plein texte ; `liste=1` la rend toujours, sans redirection ; rien ne répond : l'Explorer | Relecture du 2026-10-29 : un champ natif ne ressemblait pas à une palette, et rien ne disait comment il s'articule avec l'Explorer. |
| Revue d'une proposition (`web/revue.py`) | Relations : un id d'une autre proposition dans l'objet ou le texte, le verbe qui le précède dans l'objet en donne la nature (« corrige », « suite de », « annule ») ; à défaut, `correction` ⇒ corrige, sinon cite. Fiche visée : liens, chemins écrits nus ou en code, `integrated-into`. Fiches proches : `run_search` sur les mots de l'objet. En cache par état des propositions | Relecture du 2026-10-29 : une correction déposée dix minutes après l'ajout qu'elle corrige n'apparaissait nulle part sur la page de l'ajout. |
| Page de document | Propositions en attente qui la nomment en tête ; deux dates (fraîcheur déclarée, dernier commit) ; sommaire collant qui suit la lecture ; liens entrants et sortants en bas, repliés au-delà de dix ; permalien sur chaque titre ; liste d'une section `upstream` repliée au-delà de dix éléments | Les liens prenaient la colonne d'une fiche citée 400 fois ; vingt fiches amont en tête cachaient ce que dit la fiche. |
| Classement de l'Explorer | Sur plusieurs bases, un seul classement : titre ou synonyme égal au texte, puis titre qui le contient, puis nombre d'occurrences (`Trouve.occurrences`, comparable d'une base à l'autre, contrairement au rang) ; les tris par ancienneté, citations et ré-audit, globaux aussi ; `groupe=base` regroupe ; un extrait par fiche, les autres repliés | Base après base, le meilleur résultat d'une base attendait la fin de la précédente. |
| Vocabulaire et comptes | « À trancher » pour une proposition, « à revérifier » pour une fiche dont l'amont a changé ; des fiches (hors `index.md`, `log.md`) partout, fichiers et fiches sur la page État ; statuts, types et confiance traduits ; glossaire sur la page à propos | « À relire » désignait deux choses ; l'accueil comptait les fichiers, l'Explorer les fiches. |
| Boîte des propositions | Une page de 200 ; groupée par jour, heure dans le fuseau du poste, âge en infobulle ; une correction ou une suite repliée dans un `<details>` sous ce qu'elle vise, plus une ligne à part ; en-tête du tableau collant ; déposant entier, à la ligne ; identifiant copiable ; filtre actif coché (✓, fond teinté) | 78 propositions sur deux pages, une colonne « 28 heures » partout, et le déposant coupé là où il dit quelque chose. |
| Page d'une base, d'un dossier | Fil d'Ariane depuis « Bases », la base par son titre ; index racine replié sous les entrées ; un dossier se pagine par 200, et un index de plus de 40 Ko se lit sur sa page | Un dossier de 2 000 fiches faisait une page de 891 Ko et 12 000 éléments (son index généré : 240 Ko de markdown) ; 73 Ko après. |
| Fiche | Fiches citantes comptées comme l'impact les compte (sans elle-même, sans sommaires ni journaux, listés à part) ; au plus 50 par base, le reste dans l'Explorer ; titres du corps un cran sous le titre de page ; premier paragraphe tout en italique rendu en chapô ; `` `# Section` `` lié à la section de la fiche, sauf si le paragraphe cite un autre document | « 412 fiches la citent » et « citée par 414 fiches » sur la même page. |
| Explorer, formulaire | Critères avancés toujours repliés ; « Jusqu'au degré » grisé sans « Cite le document » ; aide visible sur la correspondance | La liste du degré envoie toujours une valeur : les critères s'ouvraient après chaque recherche et repoussaient le premier résultat à 660 px. |
| Lisibilité | Texte de 13 px au moins ; contraste de chaque couleur de texte sur chaque fond mesuré : 4,7:1 au plus bas en clair, 5,8:1 en sombre | La relecture soupçonnait le texte secondaire ; le contraste passait, la taille non. |
| Dates | Un format partout, « 29 oct. 2026 » (filtre `date`, du texte : il sert aussi dans des attributs) ; un événement (commit, dépôt, résolution, fraîcheur) en `<time datetime>` (filtre `quand`), relatif sous sept jours (« il y a 3 h », « hier »), la date et l'heure exactes au survol, dans le fuseau du poste ; calculé au rendu, sans script | Deux formats coexistaient, et toutes les cartes affichaient presque la même date de commit. |
| Affordances, glossaire | Chiffre cliquable souligné en pointillé, plein au survol et au focus ; voyant en badge (fond teinté, ⚠ ou ✖, nombre de points, raison principale) ; termes de l'interface liés à leur définition (`commun.GLOSSAIRE`, ancres `g-<clé>` de la page à propos, définition courte au survol) ; pied de page « Glossaire » ; code jamais sous 13 px (`max(.9em, .8125rem)`) ; carte d'activité à 790 px au moins, défilante | Relecture : les chiffres ne ressemblaient pas à des liens, le voyant en attention passait inaperçu, et le glossaire n'avait pour entrée que l'icône « lecture seule ». |
| Accueil | Cartes ; ordre annoncé et choisi (`ordre=` : à traiter d'abord, nom, taille, activité) ; compteurs à traiter en ambre, partout la même couleur ; zéros atténués ; description coupée à trois lignes, complète en infobulle ; bases du hub repliées, même grille ; dernier commit ; commande `okf-review inventory <base>` à copier sur chaque carte qui a de quoi trancher ; description coupée à une fin de phrase ou de membre de phrase (`commun.resume`), entière au survol si coupée ; bandeau d'information (bordure ambre, fond neutre) vers la boîte, l'ancienneté seulement au-delà de trois jours ; aiguillage commun en arbre de décision, replié (il s'adresse aux agents ; « sinon, » rattache au « non » de l'étape d'avant, ce qui précède « : » est un contexte, noté sous ce « non »), texte d'origine dépliable | Le bandeau jaune plein appelait à une action impossible ici ; une règle « si… sinon » se lisait mal en liste numérotée. |
| Voyant | Critique : bundle non chargé (du contenu manque). Attention : synchronisation remote en échec dans les 24 heures (journal partagé, qui vaut pour toutes les instances), commits non poussés, fichiers modifiés, dépendance contredite. La raison principale dans l'en-tête, tronquée, les autres comptées ; la page d'état groupe les échecs par cause, avec les processus, les bases et le remède ; en cache 30 s | Une alerte rouge permanente ne se lit plus : un échec de synchronisation laisse les bases servir leur copie locale, qui fait foi. Le 2026-10-29, deux instances en conteneur sans ssh échouaient à chaque démarrage. |
| Graphe | Rayon selon le logarithme du nombre de fiches ; épaisseur sur une échelle absolue en racine carrée (6 références : 2,2 ; 440 : 11,5 ; bornée à 14), la même dans la légende ; une étiquette qui touche une autre ou un nœud glisse le long de son arc ; liens neutres, référence observée sans déclaration atténuée, orange réservé aux contradictions ; légende dessinée ; survol par `:has()` en CSS, sur l'indice de la base | Relecture : 440 et 6 références se ressemblaient (échelle relative au maximum), deux étiquettes se touchaient au centre, et un pointillé épais devenait une échelle illisible. |
| Chronologie | Carte d'activité de 26 semaines (SVG, une colonne par semaine, chaque case mène à sa semaine), mise en cache par HEADs ; en sombre, la luminosité croît avec l'intensité ; jours à venir en pointillés ; les sept jours nommés ; semaine suivante grisée sur la semaine en cours ; heures et jours dans le fuseau du poste ; sujets de commit lisibles (`pages.sujet_lisible`) ; événements de même sorte et même base regroupés au-delà de quatre ; un seul formulaire de filtres | 1 025 dépôts en un mois ; « 61 propositions intégrées » se lit, 61 lignes non. Le formulaire des bases et celui des sortes s'effaçaient l'un l'autre. |
| État | `git status --branch` par dépôt (lecture seule) ; journal regroupé par message | Une base peut diverger de son remote sans que rien ne le dise (§ 4.5) — le jour de la mise en service : 24 commits non poussés sur une base. Chaque instance qui démarre répète le même avertissement. Une base sans remote est signalée, sauf si sa source est `bundles/` ; une synchronisation en échec dans les 24 heures l'est sur sa ligne. |

**Aucun écart assumé** : la rév. 4.5 de la spec décrit ce qui est fait.

---

## 6 sexies. Message de troncature de `kb_search` — ce que relever `max_results` ne fait pas

Origine : constat 4 du banc d'essai externe du 2026-09-09
(`docs/bancs-d-essai/2026-09-09-navigation-et-assemblage.md`) — « pas encore à ériger en
conclusion », noté à confirmer par un test contrôlé avant d'agir. C'est fait :
`tests/test_search_list.py::test_budgeted_writer_ne_retente_pas_un_bloc_plus_petit_apres_troncature`
et `::test_max_results_plus_eleve_ne_fait_pas_remonter_un_resultat_masque_par_le_budget`
isolent puis reproduisent le mécanisme.

**Le mécanisme confirmé.** `textutil.BudgetedWriter.add()` ajoute les blocs
dans l'ordre où ils lui sont donnés — pour `kb_search`, l'ordre de pertinence
du classement (`search.run_search`, indépendant de `max_results`, qui ne fait
que trancher la liste triée). Dès qu'un bloc dépasse le budget restant,
`truncated` passe à `True` **définitivement** : tout bloc suivant est rejeté
sans être essayé, quelle que soit sa taille. Relever `max_results` allonge
donc seulement la liste de candidats *derrière* un plafond déjà atteint par
les mieux classés — ça n'a jamais pu faire réapparaître un résultat masqué,
et le réduire ne le peut pas non plus (les N premiers réellement montrés ne
dépendent pas de `max_results`, seule leur *disponibilité comme candidats* en
dépend). Seule une requête reformulée change le classement, donc ce qui
arrive en tête.

| Point | Décision | Motif |
|---|---|---|
| Corriger le message qui suggérait « réduisez max_results » | Chaque appelant de `BudgetedWriter.render()` fournit sa propre note ; celle de `kb_search` nomme la reformulation comme seul levier et dit explicitement que `max_results` n'en est pas un | L'ancien message par défaut était un conseil qui ne pouvait pas marcher pour le scénario qu'il visait — `kb_list` et `kb_proposal_status` avaient déjà leur propre note, correcte pour leur paramètre (`limit`) ; seul `kb_search` héritait du défaut fautif. |
| Corriger le mécanisme d'arrêt (remplissage « meilleur effort ») | **Non retenu**, pour `kb_search` comme pour les deux autres outils | Un remplissage au mieux ferait de la taille d'un résultat un second critère de sélection, sans rapport avec sa pertinence : les résultats affichés cesseraient d'être un **préfixe du classement** — un petit résultat moins pertinent pourrait apparaître alors qu'un gros résultat mieux classé a été sauté. Décision du propriétaire : préserver cette propriété plutôt que mieux remplir le budget. Piste écartée pour l'instant (extraits bornés par résultat, indépendamment du budget global) : voir § 9, « Extraits bornés par résultat dans `kb_search` n'est pas fait » — à reprendre après lecture de la spec § 1.5 et § 5, pas tranchée ici. |
| Portée du correctif de message | `kb_search` seul ; `BudgetedWriter` (donc `kb_list`, `kb_proposal_status`) inchangé | Rien dans le diagnostic ne montre un problème pour ces deux outils ; leurs notes de troncature existantes ne renvoient pas à `max_results`. **Corrigé le 2026-11-02 :** celle de `kb_list` renvoyait à « kb_list par base », un paramètre qui n'existe pas ; elle nomme désormais `kb_search` avec `include_pending` et `kb_proposal_status` avec `submitted_by` (spec rév. 4.7, § 5.1), et un test vérifie que chaque paramètre qu'elle nomme est dans le schéma de son outil. |

**Aucun écart assumé.** § 1.5 encadre le plafond (~4000 tokens, troncature
signalée) sans prescrire l'algorithme d'arrêt ; l'arrêt définitif reste celui
d'avant, seul le message change pour ne plus recommander un remède inopérant.

---

## 6 decies. Décisions d'implémentation de la rév. 4.7 — les propositions en attente

Origine : la roadmap d'`okf-hub-feedback` (« `kb_search` ne voit pas les
propositions en attente ») et la décision du propriétaire du 2026-11-02. La spec
fixe le contrat (§ 5.1, § 5.2) ; ce qui suit est ce qu'elle laissait ouvert.

| Point | Décision | Motif |
|---|---|---|
| Nom de l'option | `include_pending`, booléen, faux par défaut | Le pendant de `include_pending_concerns` de `kb_list` : le même mot pour la même file. |
| Partage de `max_results` | Le corpus d'abord : `allocate_quota` sur le corpus avec `max_results`, puis sur les propositions avec le reliquat | La sortie normale reste un préfixe exact de la sortie avec l'option. Une part réservée aux propositions retirerait des résultats revus à qui les demande ; un classement unique mettrait du non-revu devant du revu. Coût assumé : une requête générique qui remplit le plafond ne liste aucune proposition — le nombre de celles qui répondent est dit, avec le remède (relever `max_results`, qui ici agit, ou préciser). |
| Place dans la sortie | Après tous les groupes du corpus ; une ligne d'avertissement, puis un groupe par base ; en-têtes forcés, résultats sous budget | Base par base, les propositions d'une base passeraient devant le corpus de la suivante. Forcés, les en-têtes donnent le nombre même quand le plafond de caractères est atteint. |
| Confinement | `Base.proposal_files("pending")` donne la liste ; ripgrep reçoit ces fichiers explicitement, sans glob ni parcours de répertoire ; les résultats sont refiltrés sur cette liste | La mécanique de `kb_proposal_status` (§ 4.3 ci-dessus). Les globs d'exclusion du corpus (`!**/proposals/**`) n'ont pas à être retournés : ripgrep ne cherche que ce qu'on lui nomme. |
| Résolution concurrente | ripgrep sort en code 2 **avec** un bilan (`summary`) quand un fichier nommé a disparu : accepté ; sans bilan, l'expression est en cause → `INVALID_INPUT` | Une proposition déplacée vers `accepted/` entre la liste et la lecture n'est pas une erreur d'entrée (§ 4.4.d : lecture sans verrou). Lots de 500 fichiers par appel : loin de `ARG_MAX`, même pour une file de plusieurs milliers. |
| Extraits | Corps seulement ; les champs du frontmatter touchés sont nommés (`trouvé dans le frontmatter : concerns, sources`) ; pas de `§` | L'en-tête dit déjà l'id, le type, l'objet et la date : recopier le frontmatter ajoutait une dizaine de lignes par résultat. Un `§` inviterait à un `kb_read` qui ne peut pas aboutir. |
| Moteur | `search.run_search_pending`, avec `run_search` sur une fonction commune (`_search`) ; l'Explorer l'appelle en ET strict | Un seul moteur (§ 5 bis.1). L'Explorer cherchait les propositions en Python (`re`, `casefold`) : une expression ripgrep acceptée pour le corpus y était refusée (« syntaxe Python ») et la casse ne suivait pas les mêmes règles. |
| Date de `kb_list` | `submitted-at` lu par `lecture.confiance.instant`, en UTC, le jour seul ; une proposition sans date lisible est comptée sans être datée | Les trois formes se rencontrent (chaîne quotée, horodatage non quoté que PyYAML rend en `datetime`, absente). `kb_list` lit désormais le frontmatter de chaque proposition en attente à chaque appel, et une seule fois même avec `include_pending_concerns` : 19 ms pour 28 propositions sur le poste de développement (2026-11-02), soit environ 0,2 s pour une file de 260 ; `safe_load` conservé, comme dans tous les outils. |

**Correctifs relevés sur le premier profil de base réel (2026-11-02).** Une
base pilote déclarant des provenances à preuve a fait voir trois défauts de la
rév. 4.5 :

| Point | Décision | Motif |
|---|---|---|
| Vue `freshness` et seuil | La vue appelle `filtrer` sans `older_than_months`, puis applique le seuil elle-même, aux seules dates déclarées ; une fiche à preuve sans date va dans « sans date de source » quel que soit le seuil | `filtrer` appliquait le seuil à la fraîcheur du § 5 bis.1, qui retombe sur le dernier commit : une fiche jamais confrontée mais commitée récemment sortait de la vue « à re-vérifier » (18 fiches sur 116 dans la base pilote), contre la conception (`CONCEPTION-consultation.md` : « dernier commit n'est pas dernière confrontation »). `kb_find` n'est pas touché : sa fraîcheur est celle du § 5 bis.1, dont il dit l'origine, et la notion de preuve est celle de la vue (§ 3.5). |
| Rôles de `section` dans la description de `kb_find` | Énumérés depuis `profil.ROLES_SECTION_ORDRE`, l'ordre du § 3.5 ; un test compare aussi la ligne d'`API.md` | Écrite à la main, la description avait oublié `gaps` (rév. 4.6), que le code acceptait. |
| Type déclaré sans document | Message propre (« déclaré par le profil… : aucun document de ce type ») au lieu du rappel des types présents — seulement si aucun document de la base ne porte ce type, pas quand d'autres critères les écartent | Le rappel faisait passer une absence réelle pour une faute de frappe, l'inverse de ce qu'il protège. |

**Aucun écart assumé** : la rév. 4.7 de la spec décrit ce qui est fait.

## 6 undecies. Décisions d'implémentation de la rév. 4.8 — niveaux et périmètre

Origine : décision du propriétaire du 2026-11-15 (spec § 4.6). La rév. 4.8 se
livre en plusieurs changements ; celui-ci pose le niveau d'une base et le
périmètre d'une instance, dont dépendent la publication et la réplique.

| Point | Décision | Motif |
|---|---|---|
| Où vit le niveau | `shared-bases` de `hub-config.local.yaml`, par `name` de manifeste | Hors de portée du gestionnaire (§ 4.6.a) ; le `name` est l'adresse de tous les outils, le répertoire peut différer (§ 3.3). |
| Où vit le périmètre | `HubConfig.scope`, posé par `okf-hub --scope` via `with_scope`, jamais lu d'un fichier | Deux instances d'un même hub (revue des partagées, revue des privées) ont deux périmètres sur la même configuration. |
| Où il s'applique | `Registry.scan`, après la résolution des collisions de `name` | Un seul point : tous les outils, descriptions et `instructions` lisent le registre, et une base hors périmètre se répond comme une absente (`UNKNOWN_BASE`, liste des bases valides sans elle). Après les collisions, pour qu'une base hors périmètre ne libère pas son nom au profit d'une homonyme. |
| Garde de confidentialité | `termes_prives` lit `Registry.installed()`, périmètre ignoré | Sans cela, une instance `--scope shared` aurait laissé déposer le nom d'une base privée dans une base publique. `installed` n'est lu que par la garde : aucun outil ne s'en sert. |
| Rapport de découverte | Les bases hors périmètre n'y figurent pas ; le journal en donne le nombre | Le rapport est montré par `kb_hub_rescan` et la page d'état : y nommer une base hors périmètre la révélerait. |

**Publication (§ 4.6.c).** Module `publication.py`, commande `okf-hub publish`.

| Point | Décision | Motif |
|---|---|---|
| Ce qui part | `rev-list HEAD --not --remotes=<publish-remote>`, après un `fetch` du remote | Exactement ce que la poussée enverra ; un remote injoignable est un refus, puisque ce qui part ne peut pas être établi. |
| Ce qui est examiné | Lignes ajoutées (numérotées dans le fichier d'arrivée), chemins, auteur, committer, message de chaque commit ; premier commit comparé à l'arbre vide (`--root`) | Le périmètre des hooks `pre-push` (rév. 4.4), avec le numéro de ligne en plus pour que le refus se corrige sans chercher. |
| Termes privés | `termes_prives(registry, sauf=shared_bases)`, sur un registre sans périmètre | Une base partagée cite ses voisines partagées (§ 3.6) ; une privée ne doit pas se nommer dans ce qui sort. |
| Détecteur de secrets | Formats connus (clé privée, GitHub, AWS, Anthropic, OpenAI, Google, Slack, 1Password, JWT) ; affectation à un nom de secret seulement si la valeur a l'allure d'un secret (≥ 8 caractères, lettres et chiffres mêlés, pas `op://`, `$`, `<`, `{{`) ; `secret-patterns` compilées au chargement | Aucune dépendance nouvelle. Le critère d'allure laisse passer la prose (« le token : identifiant de session ») et les références, qui sont la forme voulue d'un secret dans une base. Une expression fausse dans `secret-patterns` est une configuration invalide : une garde muette serait pire qu'un refus de démarrer. |
| Valeur | Jamais recopiée dans le refus ni le journal | Le refus s'affiche et se journalise : il ne doit pas devenir la fuite. |
| Poussée | `git push <remote> HEAD:refs/heads/<branche>`, sans `--force` ni `--no-verify` ; divergence détectée avant, après le `fetch` | Avance rapide seulement (§ 4.6.c) ; un hook de la base, s'il existe, s'applique aussi. |
| Verrou | Aucun | La base n'est pas écrite : `fetch` ne touche qu'aux références du remote. Un `kb_propose` concurrent ajoute un commit que la poussée n'emporte pas ; il part à la suivante. |
| Amont de la branche | Non posé (`push` sans `-u`) | La synchronisation au démarrage (`remote_sync`) n'avance que sur l'amont : la réplique ne doit jamais devenir une source. |

**Réplique (§ 4.6.d).** Module `replica.py`, commande `okf-hub replica`.

| Point | Décision | Motif |
|---|---|---|
| Serveur | `ReplicaServer(HubServer)` : même appel d'outil, même re-scan, mêmes erreurs ; `HubServer` gagne `outils` (la liste servie) et `_registre_pour(ctx)` (le registre que voit l'appelant) | Un seul mécanisme d'appel et de re-scan (§ 4.4.c) : la réplique change ce qu'elle sert et à qui, pas comment. |
| Transport | `Server.streamable_http_app`, sans état (`stateless_http`), réponses JSON, sous uvicorn sans `proxy_headers` | Pas de session à tenir : une requête, une réponse. Sans `proxy_headers`, l'adresse vue est celle du pair TCP, la seule que vérifie `trusted-proxies`. |
| Accès | `web.acces` réutilisé tel quel (`WebConfig`, `visiteur_de`, `bases_visibles`) ; `identity-header` obligatoire ; un filtre ASGI répond 403 avant MCP | Une seule règle de confiance pour la web et la réplique ; une connexion hors proxy ne doit même pas atteindre le protocole. |
| Visibilité | `Registry.vue(noms)` : un registre réduit, gardé par ensemble de bases visibles tant que le registre ne change pas | Tous les outils lisent le registre qu'on leur passe : une base absente de la vue est absente partout, références entre bases comprises. Garder la vue garde son moteur de lecture (`Lecteur.de`), sans recharger les modèles à chaque appel. |
| Double barrière | L'instance tourne en `--scope shared` ; `receive` refuse une base absente de `shared-bases` | Une base poussée par erreur, ou posée à la main dans `bases-dir`, n'est pas servie. |
| Copies | `git clone --no-local` dans `bases-dir/.copies/` (caché, jamais scanné), lien posé par `os.replace` ; deux copies gardées | La bascule est atomique ; une lecture qui a résolu l'ancienne copie la finit ; `--no-local` ne partage aucun objet avec le dépôt reçu, qu'un push suivant modifie. |
| Détection | Signature = nom et cible de chaque entrée de `bases-dir` (`registry.signature_bases_dir`, gardée par `Registry.signature`), comparée à chaque appel ; si elle change, re-scan silencieux sous le déclencheur `replica` | Aucun démon, aucune surveillance (§ 4.4) ; un `readlink` par base et par appel. Depuis la rév. 4.9 le cooldown ne retient plus une signature changée : une bascule très rapprochée est vue à l'appel suivant (avant, cinq secondes plus tard), et la réplique n'a plus de signature à elle. |
| `kb_list` | Celui du hub, suivi de la date de chaque copie (date du lien, posé à la bascule) | Qui lit sait de quand date ce qu'il lit. |

**Données d'une fiche (§ 3.5, § 5.8).** `lecture/profil.py` (clé `data`),
`lecture/donnees.py` (extraction), `tools/find_tool.py` (`select`).

| Point | Décision | Motif |
|---|---|---|
| Quel bloc | Le premier tableau markdown (hors blocs de code), ou le premier bloc de code `yaml`/`yml`, de la section déclarée, sous-sections comprises | La spec dit « en premier contenu » ; une phrase d'introduction avant le tableau est l'usage courant, la refuser ferait réécrire les fiches pour le hub. |
| Cellules | Texte, espaces retirés, `\|` rendu `|` ; une colonne sans en-tête est ignorée ; une ligne courte est complétée de vides | Le tableau reste du markdown que tout lecteur affiche ; aucune conversion de type n'est devinée. |
| YAML | `safe_load`, liste d'objets exigée ; dates rendues en ISO | La seule valeur YAML que JSON ne porte pas. |
| Lecture | Le fichier est relu pour chaque document projeté, pas tenu dans le modèle | Le modèle de lecture ne garde pas les corps : les y ajouter pour une projection rare grossirait chaque processus. |
| Plafond | Budget de 16 000 caractères JSON pour les lignes, sur toute la réponse ; au-delà `data_truncated` et une note | Le plafond transverse (§ 1.5) s'applique à la sortie structurée comme au texte (§ 5.8, rév. 4.8). |
| Nom non déclaré | Avertissement par base ; `INVALID_INPUT` si aucune base ne le déclare | Une faute de frappe ne doit pas passer pour un champ vide (§ 5.8). |

**Mode agent (§ 7.1 étape 5 bis, § 7.2).** Module `agent.py`, option
`okf-review resolve --agent`.

| Point | Décision | Motif |
|---|---|---|
| Où vivent les règles | Dans `okf-review resolve`, après `verify_plans` et avant la première résolution ; `--dry-run` les applique aussi | « Vérifiées par l'outil et non par le modèle » : la skill les décrit, l'outil les tient. Comme `--checks`, tout refus précède le premier commit. |
| Deux clés | `governance.review: agent` (manifeste, accepté depuis la rév. 4.8 ; `auto` reste ramené à `human`) **et** `agent-review` (configuration locale) | La base accepte, la machine approuve — le modèle de `trusted-checks`. Une base importée qui se déclarerait `agent` n'en obtient rien sans l'opérateur. |
| Intouchables | `okf-bundle.yaml`, `GOVERNANCE.md`, `schema.yaml`, `AGENTS.md`, `CLAUDE.md` par leur nom, plus le fichier de profil déclaré | Les trois premiers et `CLAUDE.md` sont déjà exclus du corpus ; `AGENTS.md` ne l'est pas — ses règles de revue sont éditables par un humain, jamais par la revue qu'elles gouvernent. |
| Suppression | Un document dont le corps devient vide est refusé | Un plan ne sait ni supprimer ni déplacer ; vider en tiendrait lieu. |
| « Ajouts seulement » | `difflib` ligne à ligne entre le fichier sur disque et le contenu final ; une ligne d'avant retirée ou remplacée est refusée, sauf dans le frontmatter sous `verified`, `stale_after` ou `last-verified` | Mécanique et vérifiable : ce qui a été revu par un humain ne change pas sans lui. Les champs de fraîcheur sont ceux de l'étape 6 et des familles OKF. |
| Sources | Pour chaque proposition acceptée, au moins une de ses `sources` figure telle quelle dans les lignes ajoutées aux documents de `integrated_into` | La seule forme vérifiable de « chaque ajout reprend les sources de sa proposition ». |
| Rejet | Permis, avec motif | Réversible : la proposition reste lisible dans `rejected/` et se redépose. |
| Trailer | `Reviewed-By: agent:<id>`, l'identifiant validé (`[A-Za-z0-9][A-Za-z0-9._/-]{0,63}`) ; le `reviewed_by` du plan est remplacé | Le préfixe distingue dans l'historique ce qu'aucun humain n'a confirmé (§ 7.2) ; le plan, écrit par le modèle, ne peut pas se signer humain. |
| Isolement des niveaux | Par `okf-ranger` pour la session qu'il lance (deux lignes plus bas) ; ailleurs, hors de l'outil : instance MCP `--scope shared`, et accès fichiers limité par l'opérateur | Une session lancée à la main lit ce qu'on lui ouvre ; `okf-review` seul ne peut pas l'en empêcher. |
| Lancement sans humain | `bin/okf-ranger` (`ranger.py`) : une session `claude -p` par base aux deux clés **qui a des propositions en attente et atteint le seuil** (`ranger-min-pending`, 5, ou la plus ancienne depuis `ranger-max-wait-hours`, 24 h ; date illisible = ancienne ; `--sans-seuil`), sauf si la dernière session a laissé les mêmes à l'humain sous les mêmes règles (`.okf-ranger.json`) ; `Bash(<chemin absolu de bin/okf-review>:*)` et la lecture seuls permis (`Read`, `Glob`, `Grep`, ou, pour une base partagée, la ligne suivante), `acceptEdits` dans un dossier de plans jetable qui sert de dossier courant, `Edit`/`Write` refusés sous le hub ; `OKF_REVIEW_AGENT` posé | Mesuré sur un poste (15/11) : sans ces permissions, la session non interactive ne range rien ; les commandes composées sont refusées même quand chaque partie est permise, d'où la consigne « une commande à la fois ». Le corpus n'est écrit que par `resolve --agent`. |
| Confinement d'une base partagée | `Read(//<base>/**)` et `Read(//<hub>/skills/kb-review/**)` au lieu de `Read`, `Glob`, `Grep` ; `--setting-sources ""`, `--strict-mcp-config` et `--tools` pour toutes les bases ; `OKF_REVIEW_BASE` fait refuser par `okf-review` toute autre base, un autre `--hub-root`, `verify --keep` ou `--workdir`, et un `--plan` hors du dossier courant ; le registre de la revue prend le périmètre `shared` ; `bin/okf-*` lancent Python avec `-P` (`tests/test_ranger_confinement.py`) | Une proposition est une donnée non fiable, et ce qu'intègre une base partagée part vers la réplique : sans ces bornes, une proposition piégée pouvait faire lire une base privée, ce que le § 7.1 étape 5 bis exclut. La copie de `verify` porte les bases voisines : gardée dans le dossier de la session, elle les y rendrait lisibles. `okf-review` ouvre `--plan` hors des permissions de lecture de la session, et un refus cite les identifiants du plan : il ne le lit que là où elle écrit. `-P` : le dossier courant est celui où la session écrit, et `python -m` y chercherait d'abord ses modules. Une base privée garde la lecture du hub : rien de ce qu'elle intègre ne se publie. Une option inconnue du `claude` installé le fait échouer : la base reste en attente, elle n'est pas revue sans bornes. |
| `OKF_REVIEW_AGENT` | Posée, `okf-review resolve` exige `--agent` de cette valeur et `reconcile --apply` est refusé | La permission « exécuter okf-review » couvrirait sinon une résolution en mode humain, signée par le plan du modèle. |

---

## 6 duodecies. Décisions d'implémentation de la rév. 4.9 — l'instance HTTP, mode local

Origine : décision du propriétaire du 02/12/2026 (spec § 4.4.f, § 4.7). La rév. 4.9
se livre en trois changements ; celui-ci est le premier : le transport HTTP de
l'instance du § 4.4, en mode local, et le re-scan que le cooldown ne retient pas.
Le mode équipe et la boîte de dépôt de la réplique suivent.

| Point | Décision | Motif |
|---|---|---|
| Une instance, pas une application de plus | `--transport http` : `__main__` fait ce qu'il faisait (configuration, bases livrées, synchronisation, journal) puis passe à `transport_http.main` au lieu de `_serve` ; `ServeurHttp(HubServer)` ne change que `notifications = False` | « Un transport de plus, pas une API » (§ 1.2) : les outils, les erreurs, le re-scan et la concurrence sont ceux de stdio, sans une ligne dupliquée. |
| Réutilisation de la réplique | `application_mcp` (le `streamable_http_app` sans état, réponses JSON) et `FiltreAcces` (le filtre ASGI de pair) sortent de `replica.py` dans `transport_http.py`, que la réplique importe | Un transport construit à un seul endroit ; un second mécanisme de refus avant MCP serait un bug. La réplique n'en prend que le garde de pair : son comportement ne change pas. |
| Gardes | Dans l'ordre : pair (`trusted-proxies`, adresse de la connexion), `Origin`, route (`/mcp`), méthode (`POST`) ; 403, 403, 404, 405 | Le pair est jugé d'abord : une connexion refusée n'apprend rien, pas même quelles routes existent. |
| `Origin` | Absente : admise (un client sans navigateur n'en envoie pas). Présente : servie si son nom d'hôte est une adresse de bouclage (nom ou IP) ou l'adresse d'écoute nommée ; `null`, tout schéma hors http(s) et tout autre nom refusés ; le port ne compte pas | « Une origine qu'elle ne sert pas » (§ 4.7) : le rebinding DNS présente l'origine de la page, jamais celle du hub. Un jocker d'écoute (`0.0.0.0`, `::`) ne nomme aucune origine. |
| Pas la validation du SDK | `TransportSecuritySettings(enable_dns_rebinding_protection=False)` passé explicitement | Celle du SDK n'existe qu'en bouclage et exige aussi un `Host` connu : elle refuserait une passerelle qui appelle l'instance par le nom de son conteneur. Sans réglage, le SDK la réactiverait seul sur `host: 127.0.0.1`. |
| `POST` seulement | `GET` et `DELETE` sur `/mcp` : 405, `Allow: POST` | Sans session, le serveur n'a ni flux à offrir au client ni session à clore ; le SDK, lui, ouvrirait sur `GET` un flux qui ne porterait jamais rien et retiendrait la connexion (constaté : un `GET` reste ouvert). 405 est la réponse que le transport prévoit pour un serveur sans flux. |
| Hôte d'écoute | Libre en mode local : la garde est le pair, pas l'adresse. Défaut bouclage | Contrairement à `okf-hub web`, qui exige le bouclage faute de pair à juger, l'instance HTTP doit pouvoir écouter dans un conteneur pour une passerelle d'un autre conteneur (§ 4.7). Écouter sur `0.0.0.0` avec le `trusted-proxies` par défaut n'admet que le bouclage. |
| `kb_hub_rescan` | Offert, comme en stdio | Mode local : l'appelant est l'opérateur (§ 4.7). Il ne notifie rien (pas de session) ; son rapport est la réponse. |
| Sans notification | `HubServer.notifications` ; `_notifier` remplace `_maybe_notify` dans `on_call_tool` | Aucun canal serveur → client hors d'une réponse (§ 4.4.f) : on n'essaie pas, plutôt que de journaliser un échec à chaque re-scan. La correction n'en dépend pas (§ 4.2). |
| Configuration | `HubConfig.http` (brute, comme `web` et `replica`), validée par `HttpConfig.depuis` au lancement en HTTP seulement ; échec = code 2 avec le motif | Une section mal écrite n'empêche ni stdio ni `okf-hub web`, et empêche l'instance HTTP (§ 4.1). |
| Re-scan et signature | `registry.signature_bases_dir` (nom et cible de lien de chaque entrée non cachée de `bases-dir`), gardée par `Registry.scan` en début de parcours ; `_silent_rescan` ne retient plus un re-scan dont la signature a changé | Une condition de plus dans le mécanisme unique (§ 4.4.c) ; la réplique perd sa copie de signature. Prise avant le parcours : une entrée qui arrive pendant lui diffère la signature au prochain appel. |
| Appelant retenu | `_scan_lock` : un parcours à la fois, et un appelant retenu par le cooldown l'attend avant de rendre la main | Avec plusieurs appelants, un registre en cours de remplacement ne doit pas être lu par celui que le cooldown dispense de scanner. La signature est posée sous le verrou de décision : le second appelant ne recommence pas le parcours, il l'attend. |
| Limite assumée | Une base dont le répertoire existe déjà (vide, clone en cours) et se remplit sans changer les entrées de `bases-dir` reste sous le cooldown | C'est la signature que fixe la spec (noms, cibles de liens), « une lecture du répertoire ». Le watcher (§ 4.4.a) et `kb_hub_rescan` couvrent ce cas. |

---

## 6 terdecies. Décisions d'implémentation de la rév. 4.11 — recevoir d'un canal

Origine : décision du propriétaire du 27/12/2026 (spec § 4.6.f). Module
`reception.py`, commande `okf-hub --scope shared receive`.

| Point | Décision | Motif |
|---|---|---|
| Écriture | `propose_tool.deposer(base, fields)`, extrait de `run` ; `kb_propose` et `receive` l'appellent | Un seul endroit écrit une proposition. `authenticated_by` et `received_from` n'y entrent que par `fields`, que `valider` ne recopie jamais des arguments d'un outil : une session ne peut pas les poser. |
| Ce que lisent les gardes | Le fichier rendu et le message de commit, puis chaque valeur telle que reçue | Contrôler les champs un à un laissait passer ce que la mise en forme crée : un sujet coupé à 60 caractères peut finir sur un nom de base privée. Les valeurs brutes en plus : l'échappement YAML peut couper un secret. |
| Champ `base` | Hors de la garde des termes privés | Y répondre `confidentiel` dirait qu'une base privée de ce nom existe ; elle a la réponse d'une base absente. |
| Pannes et refus | `refused` seulement si rejouer ne changerait rien ; base partagée illisible, modèle muet, choix hors liste, `key` ou `from` invalides : `failed` | L'appelant retire du canal une note refusée : un refus prononcé sur une panne la perdrait. |
| Aucune base partagée lisible | Sortie 2, aucun verdict | Une configuration fautive ne doit pas refuser tout un canal. |
| Rejeu | Index des `received-from`, relu à chaque passage, sous `base_lock(<racine du hub>)` | Aucun état à côté de git. Le verrou de base ne suffit pas : deux passages pourraient ranger la même note dans deux bases. Il se prend toujours avant un verrou de base. |
| Base partagée illisible | Les notes sans base attendent toutes, aucun modèle n'est lancé ; celles qui nomment une base lisible passent | Ses clés ne se relisent pas : le modèle pourrait ranger ailleurs une note qu'elle a déjà. Une note qui nomme sa base y revient toujours. |
| Plafond | Compte les dépôts ; borne aussi le lot confié au modèle | Des notes bloquées en tête n'affament pas la suite. |
| Appel du modèle | `claude -p --tools "" --setting-sources "" --strict-mcp-config --no-session-persistence --output-format json --json-schema …`, consigne sur l'entrée standard, dans un dossier vide | Aucun outil, aucun réglage ni `CLAUDE.md` de l'opérateur, aucune note gardée dans l'historique des sessions. Une option inconnue du `claude` installé le fait échouer : les notes attendent. 2 000 caractères par note suffisent à dire son sujet. |

**Aucun écart assumé** : la rév. 4.11 de la spec décrit ce qui est fait.

---

## 6 quaterdecies. Décisions d'implémentation de la rév. 4.12 — un code par rejet

Origine : décision du propriétaire du 29/12/2026 (spec § 6.2).

| Point | Décision | Motif |
|---|---|---|
| Où contrôler | `review.parse_plan`, avant le verrou et toute écriture | Toute revue y passe, humaine, en mode agent ou lancée par `okf-ranger`. Le refus donne la liste : une session corrige son plan sans relire la doc. |
| Où vit la liste | `review.REJECTION_CODES`, code et sens | Le refus en est tiré ; la spec, l'API et la skill la recopient, un essai compare. |
| `code` sur une intégration | Refusé | L'ignorer cacherait une résolution écrite à l'envers. |
| Rejets d'avant | Lus sans code, jamais réécrits | Un code déduit d'un motif libre serait inventé. |

**Aucun écart assumé.**

---

## 7. Traçabilité — exigence de test → test

La spec liste des tests obligatoires par jalon (§ 10.2). Table de correspondance,
pour vérifier la couverture sans relire la suite.

### J1 — noyau lecture

| Exigence § 10.2 | Test |
|---|---|
| bundle valide / invalide | `test_bundle_valide_enregistre`, `test_bundle_invalide_ignore_avec_motif`, `test_manifeste_non_parseable_ignore` |
| `bundle-spec` inconnu | `test_bundle_spec_inconnu_charge_avec_avertissement` |
| collision de `name` | `test_collision_de_name_deterministe` |
| `corpus-dir` racine ou contenant `proposals/` | `test_corpus_dir_racine_rejete`, `test_corpus_dir_egal_a_proposals_rejete`, `test_corpus_dir_contenant_proposals_rejete` |
| `title` avec retour à la ligne | `test_title_avec_retour_a_la_ligne_rejete`, `test_title_trop_long_rejete` |
| `description` normalisée / tronquée | `test_description_normalisee_et_tronquee` |
| confinement de chemins | `test_traversee_de_chemin_rejetee`, `test_symlink_sortant_du_corpus_rejete` |
| troncature de recherche et de `kb_list` | `test_troncature_de_recherche_signalee`, `test_budgeted_writer_signale_la_troncature`, `test_kb_list_pending_concerns` |
| repli ET→OU | `test_and_strict_prioritaire`, `test_repli_or_signale_explicitement`, `test_repli_or_classe_par_nombre_de_termes_touches` |
| `kb_search` multi-bases, plafond global réparti, résultats groupés (§ 10.3) | `test_base_liste_groupe_les_resultats_par_base`, `test_base_etoile_interroge_toutes_les_bases_enregistrees`, `test_base_liste_plafond_global_reparti_a_egalite`, `test_base_liste_reliquat_redistribue_a_l_autre_base`, `test_base_liste_nom_inconnu_leve_unknown_base`, `test_base_chaine_unique_reste_sans_entete_de_groupe`, `test_allocate_quota_*` |
| headings dupliqués et formatés | `test_headings_dupliques_premiere_occurrence_et_mention`, `test_section_correspond_malgre_le_formatage_inline`, `test_normalisation_des_headings` |
| gros document sans section | `test_gros_document_sans_section_retourne_la_table_des_headings` |
| `force: true` | `test_force_true_contourne_la_table_des_headings` |

### J2 — circuit de proposition

| Exigence § 10.2 | Test |
|---|---|
| deux instances, ≥ 50 itérations, zéro perte | `test_deux_instances_proposent_simultanement` (2 processus × 25) |
| requêtes concurrentes dans une instance (fd frais) | `test_fd_neuf_par_acquisition`, `test_requetes_concurrentes_dans_une_meme_instance` |
| mort brutale du porteur de verrou | `test_mort_brutale_du_porteur_libere_le_verrou` |
| non-destruction du tree | `test_le_commit_ne_retire_aucun_fichier_du_tree` |
| worktree sale | `test_worktree_sale_non_embarque` |
| dépôt sans HEAD | `test_depot_sans_head_premier_commit_correct` |
| collision d'`id` | `test_collision_d_id_retiree` |
| injection : `\n` rejetés | `test_retour_a_la_ligne_rejete`, `test_retour_a_la_ligne_dans_une_source_rejete`, `test_aucun_faux_trailer_n_atteint_le_journal_git` |
| injection : caractères YAML spéciaux | `test_caracteres_yaml_speciaux_produisent_un_frontmatter_fidele`, `test_contenu_avec_delimiteur_de_frontmatter` |
| interopérabilité `okf-lock` ↔ serveur | `test_okf_lock_bloque_le_serveur`, `test_le_serveur_bloque_okf_lock` |

### J3 — rôle gestionnaire

| Exigence § 10.2 | Test |
|---|---|
| fichier valide non suivi → commité `(recovered)` | `test_fichier_valide_non_suivi_est_recupere` |
| fichier malformé → signalé, non commité | `test_fichier_malforme_signale_sans_commit` |
| granularité « résolution complète » | `test_okf_lock_serialise_une_sequence_complete`, et `apply_plan` par construction |
| commits § 6.2, lot multi-trailers | `test_lot_mele_integration_et_rejet_en_un_seul_commit`, `test_lot_uniquement_de_rejets`, `test_integration_simple`, `test_rejet_avec_motif` |
| § 1.7 — fusion de frontmatter sans dégradation de représentation (§ 5.4) | `tests/test_frontmatter_merge.py` : `test_les_champs_non_cibles_restent_identiques_au_caractere_pres`, `test_le_parseur_mono_ligne_du_corpus_lit_encore_les_tags`, `test_representations_preexistantes_inchangees`, `test_une_liste_flow_ciblee_reste_en_flow` |
| § 1.7 — refus explicite plutôt que fidélité non garantie | `test_refus_explicite`, `test_refus_sur_frontmatter_trop_volumineux`, `test_refus_sur_frontmatter_trop_imbrique` |
| § 1.7 — recopie des lignes non ciblées, forme valide que ruamel ne reproduit pas (§ 5.4, 2026-11-08) | `test_un_flow_espace_non_cible_est_conserve`, `test_un_flow_espace_cible_est_reecrit_en_flow`, `test_une_mise_en_forme_non_reproduite_n_est_plus_refusee`, `test_un_assemblage_fautif_est_refuse`, `test_une_ligne_vide_supprimee_dans_l_epilogue_est_refusee` |
| § 1.7 — injection neutralisée, scalaires ambigus 1.1/1.2 | `test_injection_dans_une_valeur_neutralisee`, `test_scalaire_ambigu_relu_comme_la_chaine_demandee`, `test_valeurs_non_chaines_relues_avec_leur_type`, `test_un_point_d_interrogation_dans_une_liste_flow_est_relu`, `test_une_emission_illisible_n_accuse_pas_le_document_d_origine` |
| § 6.2 — **atomicité** d'un refus de fusion dans un plan | `test_le_refus_ne_modifie_rien_du_depot`, `test_deux_editions_du_meme_fichier_s_enchainent` |

### J5 — critère d'acceptation final

| Exigence § 10.2 | Test |
|---|---|
| cycle complet sur une base migrée | `test_cycle_de_vie_complet` (intégration + rejet + lot de 2 sur le même sujet) |
| deux sessions proposant en parallèle | `test_deux_instances_proposent_simultanement` |
| import = clone + rescan, rien d'autre | `test_import_a_chaud_et_rescan_silencieux` |
| client MCP réel de bout en bout | `test_cycle_mcp_complet` (poignée de main stdio, SDK client officiel) |

### rév. 4.1 — amendement du premier retour d'usage

| Exigence de l'amendement | Test |
|---|---|
| B1 — filtres `id` / `submitted_by` / `status` / `limit` | `test_filtre_par_contributeur`, `test_filtre_par_statut`, `test_limit_borne_la_sortie_et_signale_le_reste`, `test_limit_hors_bornes_refuse` |
| B1 — `id` ou `submitted_by` obligatoire | `test_sans_filtre_refuse` |
| B1 — `NOT_FOUND` sur `id` introuvable | `test_id_introuvable_est_un_not_found` |
| B1 — incohérence status/emplacement signalée sans échouer | `test_incoherence_status_emplacement_signalee_sans_echouer` |
| B1 — frontmatter illisible ignoré et signalé | `test_frontmatter_illisible_ignore_et_signale` |
| B1 — plafond de sortie | `test_plafond_de_sortie_respecte` |
| B1 — confinement à `proposals/`, exception limitée à cet outil | `test_lien_symbolique_sortant_ignore`, `test_proposals_reste_exclu_des_autres_outils` |
| B1 — le corps n'est pas retourné | `test_le_corps_de_la_proposition_n_est_pas_retourne` |
| B2 — deuxième instance voit un bundle importé au premier `kb_list` | `test_kb_list_voit_une_base_importee_apres_le_demarrage` |
| B2 — deux `kb_list` en < 5 s = un seul scan | `test_deux_kb_list_rapproches_ne_scannent_qu_une_fois` |
| B2 — cooldown unique de 5 s, **un compteur par déclencheur** (rév. 4.2, § 5 bis) | `test_le_cooldown_est_bien_de_cinq_secondes`, `test_un_kb_list_ne_consomme_pas_le_rescan_d_unknown_base`, `test_deux_unknown_base_rapproches_ne_scannent_qu_une_fois` |
| B2 — `tools/list_changed` et description régénérée | `test_la_liste_changee_emet_tools_list_changed`, `test_description_de_kb_list_regeneree_apres_import` |
| B3 — heading de section par extrait, `(préambule)` inclus | `test_extrait_annote_du_heading_de_sa_section`, `test_extrait_avant_tout_heading_annote_preambule` |
| B3 — ancre = ligne touchée, pas début de fenêtre | `test_le_heading_suit_la_ligne_touchee_pas_le_debut_de_fenetre` |
| B3 — `kb_read` ciblé en un appel sur un document > seuil | `test_chainage_en_un_appel_sur_un_gros_document`, `test_le_libelle_se_rejoue_tel_quel_dans_kb_read` |
| B5 — bandeau `draft`, défaut `stable`, valeur inconnue | `test_gouvernance_brouillon_prefixee_d_un_bandeau`, `test_absence_de_frontmatter_vaut_stable`, `test_status_inconnu_traite_comme_stable` |
| B5 — signalement à la revue | `test_context_signale_une_gouvernance_en_brouillon` |
| B6 — bundle de dogfooding conforme | `test_le_bundle_de_dogfooding_est_conforme` |
| Bases meta — manifeste, gouvernance stable, conventions OKF | `tests/test_bases_meta.py` : `test_manifeste_valide_et_sans_avertissement`, `test_gouvernance_stable`, `test_sommaire_et_journal_presents`, `test_chaque_document_porte_type_et_version`, `test_le_sommaire_reference_tous_les_documents` |
| Bases meta — **anti-dérive** vis-à-vis du code | `test_aucun_outil_inexistant_n_est_cite`, `test_aucun_parametre_inexistant_n_est_attribue_a_un_outil`, `test_le_guide_ne_recopie_pas_la_reference_d_api` |
| Bases meta — découvrabilité par les `instructions` | `test_les_instructions_annoncent_les_bases_meta_deployees`, `test_une_base_meta_absente_n_est_pas_annoncee` |
| Bases meta — le guide déployé ne diverge pas de sa source | `test_le_guide_deploye_est_conforme_a_sa_source` |
| Bases livrées — dépôt git autonome, pas un sous-répertoire du hub | `test_la_base_deployee_est_un_depot_git_autonome` |
| Bases livrées — **déploiements concurrents**, publication atomique | `test_deux_deploiements_concurrents_ne_produisent_qu_une_base`, `test_aucun_chantier_ne_survit`, `test_un_chantier_en_cours_n_est_pas_decouvert` |
| Bases livrées — idempotence, non-écrasement, échec non bloquant | `test_deuxieme_appel_sans_effet`, `test_une_base_existante_n_est_jamais_ecrasee`, `test_echec_de_deploiement_non_bloquant` |
| Bases livrées — installation au démarrage et interrupteur | `test_le_serveur_deploie_au_demarrage`, `test_bootstrap_bundles_false_desactive_le_deploiement` |
| Bases livrées — **dépôt canonique cloné, jamais semé** | `test_une_base_avec_amont_est_clonee_pas_semee`, `test_un_clone_impossible_ne_seme_jamais`, `test_le_journal_dit_comment_rattraper` |
| **D4 — critère d'acceptation** : contribution → revue → verdict, sans git côté contributeur | `test_boucle_complete_sans_acces_git_du_contributeur`, `test_le_rejet_est_lisible_avec_son_motif` |

### rév. 4.3 — contrôles déclarés par la base

| Exigence | Test (`tests/test_verify.py`) |
|---|---|
| § 8 — aucun contrôle lancé sans approbation, refus avant toute copie ; approbation vérifiée aussi sur les manifestes de HEAD, ceux que la copie exécute | `test_base_non_approuvee_refusee_avant_toute_copie`, `test_l_approbation_porte_sur_les_manifestes_de_head` |
| § 3.3 — `governance.checks` mal formé n'invalide pas le bundle | `test_checks_mal_formes_n_invalident_pas_le_bundle` |
| § 4.1 — `hub-config.local.yaml` surcharge, `trusted-checks` validé | `test_config_locale_surcharge_et_valide` |
| § 7.1.4 bis — plans rejoués, contrôles lancés, vraie base intacte, journal partagé muet | `test_plans_rejoues_et_controles_reussis_sans_toucher_la_base` |
| Contrôle en échec : rapporté, copie conservée | `test_controle_en_echec_rapporte_et_copie_conservee`, `test_plan_refuse_arrete_la_verification` |
| `--each` : plan fautif désigné, vues remises à HEAD | `test_each_designe_le_plan_fautif_et_restaure_les_vues` |
| Lot sur plusieurs bases ; voisines clonées, **jamais écrites** | `test_lot_multi_bases_et_voisines_clonees` |

### rév. 4.4 — dépôts publics et après-résolution

| Exigence | Test |
|---|---|
| § 4.1 — termes privés déduits de la machine, bases publiques | `test_confidentialite.py::test_termes_prives_deduits_des_bases_installees` |
| Correspondance : séparateurs oui, mot englobant non | `test_le_motif_voit_un_terme_colle_par_un_separateur`, `test_le_motif_ignore_un_terme_pris_dans_un_mot` |
| § 5.5 — base publique : refus sans rien déposer, dans chaque champ | `test_base_publique_refuse_un_terme_prive_sans_rien_deposer` |
| § 5.5 — texte neutre accepté ; base privée non concernée ; description | `test_base_publique_accepte_un_texte_neutre`, `test_base_privee_accepte_ses_propres_noms`, `test_la_description_annonce_les_bases_publiques` |
| § 8 — hooks : index, chemins, message, poussée (vieille branche, suppression) | `test_hook_index_refuse_un_ajout_prive`, `test_hook_index_voit_un_nom_de_fichier`, `test_hook_message_ignore_les_commentaires`, `test_hook_poussee_examine_messages_auteurs_et_contenus`, `test_le_vrai_hook_bloque_le_commit` |
| § 8 — activation des hooks | `test_setup_active_les_hooks_du_hub_et_des_bases_publiques`, `test_bootstrap.py::test_une_base_clonee_d_un_amont_recoit_les_hooks_de_confidentialite` |
| Neutralité du hub **et des bases publiques** (commits non poussés compris) | `test_neutralite.py` |
| § 7.1 — suite de plans, un commit chacun, reprenable ; reprise après échec ; plan à moitié résolu | `test_review.py::test_plusieurs_plans_executes_dans_l_ordre_un_commit_chacun`, `test_un_echec_en_cours_de_suite_dit_comment_reprendre`, `test_un_plan_a_moitie_resolu_est_refuse` |
| § 7.1 — `--checks` : vues commitées à part, échec sans commit, refus préalables, reprise | `test_resolve_checks.py` |

### rév. 4.5 — consultation

| Exigence | Test |
|---|---|
| § 3.6 — classement des cibles, évasions et schémas refusés | `test_lecture.py::test_classement_des_cibles_du_corpus`, `test_cibles_hors_corpus_et_schemas` |
| § 3.6 — extraction hors code, sur deux lignes, liens automatiques, notes | `test_extraction_ignore_le_code_et_les_images`, `test_extraction_libelle_sur_deux_lignes_et_liens_automatiques`, `test_extraction_definitions_de_liens_et_notes` |
| § 3.5 — profil lu, rôles, tolérance, schéma v0 | `test_profil_lu_avec_ses_roles`, `test_un_schema_v0_est_un_profil_sans_enrichissement`, `test_un_profil_illisible_ne_leve_jamais` |
| § 5 bis.1 — cache : seconde modification vue, modèle gardé, vérification espacée | `test_cache_invalide_par_une_seconde_modification`, `test_cache_garde_le_modele_tant_que_rien_ne_change`, `test_cache_espace_ses_verifications` |
| § 5 bis.1 — liens entrants entre bases, base installée après coup | `test_resolution_et_liens_entrants_entre_bases`, `test_une_base_installee_apres_coup_resout_les_references` |
| § 5 bis.1 — fraîcheur et confiance | `test_fraicheur_dans_l_ordre_declare`, `test_fraicheur_retombe_sur_le_dernier_commit`, `test_confiance_palier_statut_peremption` |
| § 3.3 — `cites` : cycles, hors cites, périmètre, champ mal formé | `test_cycles_des_cites`, `test_graphe_signale_ce_qui_sort_des_cites`, `test_graphe_ne_revele_pas_une_base_hors_du_perimetre`, `test_cites_mal_forme_ignore_avec_avertissement` |
| Lecture seule du moteur et de l'interface | `test_le_moteur_ne_cree_rien_dans_les_depots`, `test_web.py::test_l_interface_n_ecrit_rien`, `test_toute_ecriture_est_refusee` |
| § 5.8 — total exact, zéro, rappel des types, critères, rôles, sous-chemin | `test_find.py` |
| § 5.8 — sortie structurée validée par le vrai client | `test_end_to_end.py::test_cycle_mcp_complet` |
| § 5.6 — rescan : avertissements de `cites`, aucun corpus lu sans déclaration | `test_rescan_rapporte_les_dependances_declarees`, `test_rescan_sans_cites_ne_charge_aucun_corpus` |
| § 5 bis.1 — rendu : HTML brut, schémas, références, notes, sections à rôle, troncature | `test_web.py::test_document_rendu_sans_html_ni_lien_dangereux`, `test_rendu_tronque_signale_avec_sa_source` |
| § 5 bis.2 — images confinées, SVG sandboxé | `test_images_servies_confinees_et_svg_sandboxe` |
| § 5 bis.4 — connexion directe, identité, visibilité, liens masqués, proxy distant | `test_equipe_refuse_la_connexion_directe`, `test_equipe_exige_l_identite`, `test_equipe_ne_sert_que_les_bases_ouvertes`, `test_equipe_masque_les_liens_vers_et_depuis_une_base_fermee`, `test_equipe_derriere_un_proxy_distant_nomme` |
| § 4.1 — clé `web` validée | `test_configuration_web_invalide`, `test_configuration_web_par_defaut` |
| § 5 bis.2 — figure : ordre sans croisement, isolés, arcs opposés distincts ; alerte et cycle | `test_figure_ordre_sans_croisement_et_noeuds_isoles`, `test_graphe_alerte_les_references_sans_declaration` |
| § 5 bis.2 — extraits lisibles, pagination de la recherche et des propositions | `test_recherche_extraits_lisibles`, `test_recherche_pagine_une_base_et_resume_plusieurs`, `test_propositions_paginees_avec_effectifs` |
| § 5 bis.2 — aide du formulaire, 404 qui suggère sans révéler | `test_explorer_aide_suggestions_et_exemples`, `test_introuvable_suggere_l_adresse_d_une_base_ouverte` |
| § 5.8 (rév. 4.6) — texte sans repli, tris, degrés, dérive | `test_find.py::test_query_filtre_sans_repli_en_ou`, `test_tris`, `test_links_to_depth_et_ordre_par_degre`, `test_upstream_changed` |
| § 5 bis.1 (rév. 4.6) — dérive, impact, état du dépôt | `test_lecture.py::test_derive_amont_apres_la_fiche`, `test_dependants_par_degre_sans_les_sommaires`, `test_etat_du_depot` |
| § 5 bis.2 (rév. 4.6) — Explorer, propositions en attente, avis, anciennes adresses | `test_explorer_croise_texte_et_criteres_et_les_retire_d_un_clic`, `test_explorer_cherche_aussi_les_propositions_en_attente`, `test_un_filtre_incompris_est_signale`, `test_explorer_critères_et_anciennes_adresses` |
| § 5 bis.2 (rév. 4.6) — accueil en cartes et aiguillage, boîte, saut, voyant, onglets, pluriels | `test_accueil_en_cartes_avec_l_aiguillage_commun`, `test_boite_de_reception_des_propositions`, `test_aller_a_une_base_un_document_ou_l_explorer`, `test_voyant_de_sante`, `test_onglets_avec_compteurs`, `test_pluriels`, `test_figure_rayons_variables` |
| § 5 bis.2 (rév. 4.6) — gouvernance, manques, chronologie, état, à propos, généalogie | `test_gouvernance_rend_les_regles_et_le_profil`, `test_manques_documents_attendus_et_questions`, `test_chronologie_de_la_semaine`, `test_etat_dit_ce_que_voit_le_processus_et_masque_en_equipe`, `test_a_propos_dit_le_mode_d_acces`, `test_fiche_genealogie_impact_et_propositions_qui_la_nomment` |
| § 5 bis.2 (rév. 4.6) — revue d'une proposition : relations, fiche visée, précédente et suivante, fils dans la boîte | `test_revue_relations_fiche_visee_et_suivante` |
| § 5 bis.2 (rév. 4.6) — page de document : sommaire, permaliens, propositions en tête, liens en bas ; liste amont repliée | `test_document_sommaire_permaliens_et_liens_en_bas`, `test_longue_liste_amont_repliee` |
| § 5 bis.2 (rév. 4.6) — palette du saut, titre exact d'abord, classement global de l'Explorer | `test_saut_palette_et_titre_exact_d_abord`, `test_explorer_pagine_et_groupe_par_base` |
| § 5 bis.2 (rév. 4.6) — synchronisation en échec : à surveiller, groupée par cause, avec le remède | `test_synchro_en_echec_signalee_par_instance_avec_sa_cause` |
| § 5 bis.2 (rév. 4.6) — aiguillage en arbre, ordre des cartes, palette en liste groupée | `test_accueil_en_cartes_avec_l_aiguillage_commun`, `test_accueil_ordre_des_cartes`, `test_saut_palette_et_titre_exact_d_abord` |
| § 5 bis.2 (rév. 4.6) — dates relatives et format unique, coupe des descriptions, glossaire lié, voyant en badge, commande de revue par carte | `test_dates_relatives_et_format_unique`, `test_resume_coupe_a_une_fin_de_phrase`, `test_accueil_glossaire_voyant_et_commande` |
| § 5 bis.2 (rév. 4.6) — dossier paginé, index long renvoyé, fiches citantes comptées comme l'impact, sujets de commit, étiquettes d'arcs | `test_dossier_pagine_et_index_long_renvoye_a_sa_page`, `test_entrants_comptent_les_fiches_comme_l_impact`, `test_sujet_de_commit_lisible`, `test_etiquettes_d_arcs_ecartees` |

### rév. 4.7 — les propositions en attente

| Exigence | Test (`tests/test_recherche_en_attente.py`, sauf mention) |
|---|---|
| § 5.2 — sans l'option, sortie identique et `proposals/` non lu | `test_sans_l_option_la_sortie_est_identique_et_proposals_n_est_pas_lu`, `test_include_pending_doit_etre_un_booleen` |
| § 5.2 — trouvée, marquée « non intégré », id, type, concerns, date ; corps seul, sans `§` | `test_une_proposition_en_attente_est_trouvee_et_marquee`, `test_un_extrait_de_proposition_ne_porte_pas_de_section` |
| § 5.2 — le corpus d'abord : préfixe exact, plafond partagé, même budget | `test_le_corpus_passe_d_abord_et_reste_inchange`, `test_le_plafond_est_partage_et_le_corpus_le_remplit_d_abord`, `test_meme_budget_de_sortie_que_la_recherche_normale` |
| § 5.2 — même recherche (regex, repli en OU) ; absence dite | `test_regex_et_repli_en_ou_dans_les_propositions`, `test_rien_dans_les_propositions_est_dit` |
| § 5.2 — plusieurs bases : propositions après tout le corpus | `test_plusieurs_bases_propositions_apres_tout_le_corpus` |
| § 5.2 — seconde exception limitée à `pending/`, confinée, en lecture seule | `test_seules_les_propositions_en_attente_sont_cherchees`, `test_confinement_un_lien_symbolique_sortant_est_ignore`, `test_la_recherche_dans_les_propositions_n_ecrit_rien`, `test_proposal_status.py::test_proposals_reste_exclu_des_autres_outils` |
| Résolution concurrente pendant la lecture ; longue file | `test_un_fichier_disparu_pendant_la_recherche_n_est_pas_une_erreur`, `test_une_longue_file_est_cherchee_par_lots` |
| § 5.1 — date de la plus ancienne, sans date lisible, lecture seule | `test_kb_list_donne_la_date_de_la_plus_ancienne`, `test_kb_list_sans_date_lisible_compte_sans_dater`, `test_kb_list_ne_touche_pas_aux_propositions` |
| § 5.1 — la troncature de `kb_list` renvoie à des voies qui existent | `test_la_troncature_de_kb_list_conseille_une_voie_qui_existe` |
| `kb_read` — chemin préfixé par `corpus-dir` : le bon chemin, pas « source ou de travail » | `test_read.py::test_chemin_prefixe_par_corpus_dir_donne_le_bon_chemin`, `test_chemin_prefixe_par_un_corpus_dir_imbrique`, `test_chemin_prefixe_vers_un_document_absent_reste_generique`, `test_chemin_prefixe_vers_un_fichier_exclu_n_est_pas_suggere` ; de bout en bout dans `test_ce_qu_une_session_depose_est_visible_de_la_suivante_avant_la_revue` |
| § 5 bis.1 — un moteur pour l'Explorer et `kb_search` | `test_web.py::test_explorer_et_kb_search_cherchent_les_propositions_avec_le_meme_moteur`, `test_web.py::test_explorer_cherche_aussi_les_propositions_en_attente` |
| § 3.5 — vue `freshness` : fiches sans date de source quel que soit le seuil | `test_web.py::test_la_vue_fraicheur_garde_les_fiches_sans_date_de_source` |
| § 5.8 — un type déclaré sans document n'est pas une faute de frappe ; tous les rôles de section décrits | `test_find.py::test_un_type_declare_sans_document_n_est_pas_une_faute_de_frappe`, `test_la_description_de_section_enumere_tous_les_roles` |
| De bout en bout, vrai serveur en stdio : déposée par une session, vue de la suivante, intégrée après revue | `test_boucle_contribution.py::test_ce_qu_une_session_depose_est_visible_de_la_suivante_avant_la_revue` |

### rév. 4.8 — niveaux et périmètre

| Exigence | Test (`tests/test_perimetre.py`) |
|---|---|
| § 4.6.a — `shared-bases` lue dans la configuration locale, validée | `test_shared_bases_lue_dans_la_configuration_locale`, `test_shared_bases_mal_formee_refusee` |
| § 4.6.b — sans périmètre, tout ; `shared` et `private` ; base hors périmètre = base absente | `test_sans_perimetre_toutes_les_bases`, `test_perimetre_shared`, `test_perimetre_private`, `test_le_rapport_de_decouverte_ignore_le_hors_perimetre` |
| § 4.1 — hors périmètre, le nom d'une base privée reste un terme privé | `test_hors_perimetre_le_nom_reste_un_terme_prive` |
| `--scope` : valeurs fermées | `test_perimetre_inconnu_refuse`, `test_option_scope_en_ligne_de_commande` |

| Exigence (publication, § 4.6.c) | Test (`tests/test_publication.py`) |
|---|---|
| Publie une base partagée ; seuls les commits nouveaux partent ; la base n'est pas modifiée | `test_publie_une_base_partagee`, `test_seuls_les_commits_nouveaux_partent`, `test_la_base_n_est_pas_modifiee` |
| Une base privée ne se publie pas | `test_une_base_privee_ne_se_publie_pas` |
| Garde de confidentialité : contenus, chemins ; `private-terms` ; les noms des bases partagées permis | `test_un_terme_prive_bloque_l_envoi`, `test_un_terme_de_private_terms_bloque_l_envoi`, `test_un_message_ou_un_chemin_compte_aussi`, `test_le_nom_d_une_base_partagee_n_est_pas_un_terme_prive` |
| Détecteur de secrets, sans recopier la valeur ; références et prose permises ; `secret-patterns` | `test_un_secret_bloque_l_envoi_sans_etre_recopie`, `test_une_reference_ou_de_la_prose_ne_sont_pas_des_secrets`, `test_secret_patterns_de_l_operateur`, `test_secret_patterns_invalide_refuse_au_chargement` |
| Avance rapide seulement ; remote absent ; `--dry-run` | `test_divergence_jamais_forcee`, `test_sans_remote_refuse_avec_la_commande`, `test_dry_run_n_envoie_rien` |
| Lignes numérotées dans le fichier d'arrivée | `test_numerotation_des_lignes_ajoutees` |

| Exigence (réplique, § 4.6.d) | Test (`tests/test_replique.py`) |
|---|---|
| Réception : lien vers une copie, bascule, deux copies gardées | `test_reception_pose_un_lien_vers_une_copie`, `test_bascule_et_elagage` |
| Réception refusée : base non partagée, nom différent, vrai répertoire | `test_reception_refuse_une_base_non_partagee`, `test_reception_refuse_un_nom_qui_ne_correspond_pas`, `test_reception_ne_remplace_pas_un_vrai_repertoire` |
| Configuration : identité requise, clés fermées | `test_identite_obligatoire`, `test_cle_inconnue_refusee` |
| De bout en bout en HTTP : outils de lecture seulement, `propose-hint`, date des copies, base fermée = absente | `test_lecture_seule_et_visibilite`, `test_un_lecteur_nomme_voit_sa_base` |
| Bascule vue à l'appel suivant | `test_une_bascule_est_vue_a_l_appel_suivant` |
| Double barrière de niveau | `test_double_barriere_une_base_non_declaree_n_est_pas_chargee` |
| Refus avant MCP : sans identité, hors proxy de confiance | `test_sans_identite_ou_hors_proxy_refuse_avant_mcp` |

| Exigence (données d'une fiche, § 3.5, § 5.8) | Test (`tests/test_donnees.py`) |
|---|---|
| Profil : clé `data`, partie mal formée ignorée avec avertissement | `test_profil_declare_les_blocs` |
| Extraction : tableau, pipe échappé, YAML, dates, colonne manquante, bloc absent ou mal formé | `test_tableau_lignes_et_pipe_echappe`, `test_yaml_liste_d_objets_dates_en_texte`, `test_colonne_manquante_signalee_sans_rien_ecarter`, `test_section_absente_ou_sans_bloc`, `test_yaml_qui_n_est_pas_une_liste_d_objets` |
| `select` : champs et lignes en sortie structurée, effectifs seuls dans le texte | `test_select_rend_champs_et_lignes` |
| `select` : non déclaré refusé ; exclusif de `count_by` ; mal formé | `test_select_inconnu_refuse`, `test_select_et_count_by_exclusifs`, `test_select_mal_forme` |
| Plafond ; sortie conforme à `outputSchema` | `test_select_plafonne_les_lignes`, `test_sortie_structuree_valide_contre_le_schema` |

| Exigence (mode agent, § 7.1 étape 5 bis) | Test (`tests/test_mode_agent.py`) |
|---|---|
| `review: agent` accepté, `auto` ramené à `human` | `test_manifeste_accepte_review_agent`, `test_review_auto_reste_traite_comme_human` |
| Deux clés ; identifiant validé | `test_sans_approbation_de_l_operateur_refuse`, `test_sans_review_agent_au_manifeste_refuse`, `test_identifiant_invalide_refuse` |
| Base partagée : ajout sourcé accepté, fraîcheur modifiable, modification refusée, ajout sans source refusé | `test_ajout_source_dans_une_base_partagee`, `test_fraicheur_modifiable_dans_une_base_partagee`, `test_modification_refusee_dans_une_base_partagee`, `test_ajout_sans_source_refuse_dans_une_base_partagee` |
| Base privée : modification permise ; document vidé refusé ; gouvernance hors d'atteinte | `test_modification_permise_dans_une_base_privee`, `test_document_vide_refuse`, `test_fichiers_de_gouvernance_hors_d_atteinte` |
| `--dry-run` applique les règles ; rejet permis ; trailer `agent:<id>` | `test_dry_run_applique_les_regles`, `test_rejet_permis`, `test_ajout_source_dans_une_base_partagee` |
| `okf-ranger` : aucun modèle sans attente ni sous le seuil, deux clés exigées, permissions fixes, `--sec` ; `OKF_REVIEW_AGENT` interdit le mode humain (`tests/test_ranger.py`) | `test_rien_en_attente_aucun_modele_lance`, `test_sous_le_seuil_aucun_modele_lance`, `test_seuil_atteint_par_le_nombre`, `test_seuil_atteint_par_l_anciennete`, `test_sans_seuil_lance_des_une_proposition`, `test_seuil_invalide_refuse`, `test_escalade_inchangee_non_rejouee`, `test_escalade_rouverte_par_un_changement`, `test_session_en_echec_rejouee`, `test_base_sans_deux_cles_refusee`, `test_session_lancee_sous_permissions_fixes`, `test_sec_ne_lance_rien`, `test_agent_impose_interdit_le_mode_humain` |
| Base partagée confinée : la session ne lit qu'elle ; `okf-review` refuse une autre base, un autre hub, une copie gardée ; aucun module importé du dossier des plans ; proposition piégée jouée contre le moteur de permissions de `claude`, s'il est installé (`tests/test_ranger_confinement.py`) | `test_base_partagee_lecture_limitee_a_elle`, `test_ni_reglages_ni_serveurs_de_l_operateur`, `test_autre_base_refusee_sans_la_distinguer_d_une_absente`, `test_autre_hub_refuse`, `test_verify_ne_copie_aucune_base_privee`, `test_plan_lu_seulement_dans_le_dossier_courant`, `test_module_pose_dans_le_dossier_des_plans_jamais_importe`, `test_proposition_piegee_ne_produit_aucune_lecture` |

### rév. 4.9 — instance HTTP, mode local

| Exigence | Test |
|---|---|
| § 4.4.f — mêmes outils (`kb_propose`, `kb_hub_rescan` compris), mêmes sorties, mêmes erreurs, mêmes instructions, par le client officiel | `test_les_memes_outils_les_memes_sorties` (`tests/test_transport_http.py`) |
| § 4.4.f — `kb_propose` commite comme en stdio | `test_kb_propose_commite_comme_en_stdio` |
| § 4.4.f, b) — deux clients, deux requêtes concurrentes d'une instance : chacune son commit | `test_deux_clients_deposent_en_meme_temps` |
| § 4.4.f — sans session : pas d'identifiant, requêtes indépendantes, aucun flux serveur | `test_aucune_session` |
| § 4.4.f — aucune notification `tools/list_changed` | `test_aucune_notification` |
| § 4.7 — pair hors `trusted-proxies` refusé avant MCP ; un pair nommé admis | `test_pair_hors_trusted_proxies_refuse_avant_mcp`, `test_un_pair_nomme_est_admis_en_mode_local` |
| § 4.7 — `Origin` validé à chaque requête (rebinding DNS) | `test_origine_etrangere_refusee`, `test_origines_servies` |
| § 4.7 — aucune autre route que `/mcp` | `test_aucune_autre_route_que_mcp` |
| § 4.1 — clé `http` : défauts, validation, section mal écrite sans effet sur stdio | `test_defauts_du_mode_local`, `test_configuration_invalide`, `test_une_section_http_mal_ecrite_n_empeche_pas_stdio` |
| § 4.1 — clés du mode équipe refusées (écart 5.5) | `test_les_cles_du_mode_equipe_sont_refusees_pas_ignorees` |
| § 4.4.f — `--transport http` : configuration invalide = code 2 ; stdio par défaut ; sans objet pour une sous-commande | `test_transport_http_refuse_une_configuration_invalide`, `test_le_transport_par_defaut_reste_stdio`, `test_transport_ne_vaut_que_pour_le_serveur` |
| § 4.4.c — le cooldown ne retient pas une base arrivée ; compteur par déclencheur inchangé | `test_un_kb_list_dans_le_cooldown_voit_une_base_arrivee`, `test_le_rescan_d_unknown_base_consomme_par_un_autre_appelant`, `test_le_changement_est_notifie_malgre_le_cooldown`, `test_un_repertoire_inchange_laisse_le_cooldown_jouer` (`tests/test_rescan_implicite.py`) |
| § 4.4.c, § 4.6.d — la cible d'un lien repointé est un répertoire qui a changé | `test_une_cible_de_lien_changee_leve_le_cooldown` |
| § 4.4.c — un appelant retenu attend le parcours en cours | `test_un_appelant_retenu_attend_le_parcours_en_cours` |
| § 4.4.f — un autre appelant voit, dans le cooldown, la base que le premier a réclamée trop tôt | `test_une_base_arrivee_est_vue_par_un_autre_appelant_dans_le_cooldown`, `test_kb_hub_rescan_est_offert_en_mode_local` |

### rév. 4.11 — recevoir d'un canal

| Exigence (§ 4.6.f) | Test (`tests/test_reception.py`) |
|---|---|
| Une proposition au format § 6.1, un commit par note, verdicts dans l'ordre | `test_note_deposee_en_un_commit`, `test_un_commit_par_note_et_ordre_des_verdicts`, `test_sujet_absent_tire_de_l_affirmation` |
| Rejeu sans doublon, tous statuts ; `sources` ne compte pas ; un passage à la fois | `test_rejouer_ne_double_pas`, `test_note_deja_resolue_n_est_pas_redeposee`, `test_cle_citee_dans_les_sources_ne_compte_pas`, `test_note_recue_par_une_base_devenue_illisible_n_est_pas_rangee_ailleurs`, `test_deux_receptions_ne_se_croisent_pas` |
| Refus avant toute écriture, sans recopier la valeur ni le terme | `test_refus_avant_toute_ecriture`, `test_troncature_du_sujet_controlee_aussi`, `test_ce_qui_est_recu_passe_les_gardes_de_publish` |
| Bases partagées seulement ; privée et absente indiscernables ; publique exclue | `test_perimetre_partage_exige`, `test_base_privee_indiscernable_d_une_absente`, `test_base_publique_ne_recoit_pas` |
| Pannes : la note attend, les suivantes passent, rien ne reste à moitié écrit | `test_faute_du_canal_n_est_pas_un_refus`, `test_commit_en_echec_ne_laisse_rien_et_n_arrete_pas_la_suite`, `test_base_partagee_illisible_fait_attendre`, `test_aucune_base_partagee_arrete_sans_refuser` |
| Choix de la base : aucun modèle pour rien, un appel sans outil, réponse vérifiée | `test_aucun_modele_quand_toutes_nomment_leur_base`, `test_un_seul_appel_sans_outil_pour_toutes`, `test_note_refusee_ou_deja_recue_jamais_montree_au_modele`, `test_reponse_hors_liste_ou_manquante_fait_attendre`, `test_modele_en_panne_n_arrete_pas_les_notes_nommees`, `test_vrai_claude_sans_outil_rend_le_choix` (si `claude` est installé) |
| Plafond | `test_plafond_compte_les_depots_seulement`, `test_appel_borne_par_le_plafond`, `test_plafond_invalide_refuse_au_chargement` |
| § 5.5, § 6.2 : identité jamais posée par une session, gardée à la réconciliation et à la résolution, consultable | `test_kb_propose_ne_peut_pas_poser_l_identite`, `test_reconciliation_garde_l_identite`, `test_note_deja_resolue_n_est_pas_redeposee`, `test_consultation_et_inventaire_montrent_l_identite` |

### rév. 4.12 — un code par rejet

| Exigence (§ 6.2) | Test |
|---|---|
| Un rejet sans code, ou d'un code inconnu, est refusé avec la liste ; une intégration n'en porte pas | `test_rejet_sans_code_ou_au_code_inconnu_refuse`, `test_integration_avec_un_code_refusee`, `test_un_code_pose_a_la_main_ne_survit_pas_a_une_integration` |
| Le code est écrit et consultable ; un rejet d'avant reste lisible | `test_rejet_avec_motif`, `test_proposition_rejetee_expose_le_motif`, `test_un_rejet_d_avant_les_codes_reste_lisible` |
| Spec, API et skill disent la même liste que le moteur | `test_les_codes_sont_ecrits_partout_ou_un_plan_se_lit` |

Exécution :

```sh
uv run pytest -q                 # tout
uv run pytest -q -m "not slow"   # sans la boucle de stress deux processus
```

---

## 8. Ce qu'il faut savoir avant de modifier

**Les tests de concurrence ne sont pas décoratifs.** `test_fd_neuf_par_acquisition`
et `test_le_commit_ne_retire_aucun_fichier_du_tree` gardent deux erreurs qui ne
se voient pas en usage normal et détruisent des données en usage concurrent. Ne
jamais les affaiblir pour faire passer un changement.

**Le journal doit rester en un `write` par entrée.** Le module `logging` de la
stdlib bufferise et peut découper une entrée ; deux instances entrelaceraient
alors des demi-lignes, rendant `hub.log` inutilisable pour diagnostiquer
précisément un problème de concurrence. D'où `hublog.py` en `os.write` direct.

**Rien ne doit sérialiser du YAML par templating de chaînes** (§ 1.7). Si vous
ajoutez un champ au frontmatter d'une proposition, il passe par
`yaml.safe_dump`, sans exception. Les tests d'injection en dépendent.

**Le dépôt du hub est public ; les bases d'un opérateur ne le sont pas.**
Aucun nom de base privée, d'objet, de serveur ou de personne n'entre dans un
fichier versionné du hub : ni dans un exemple, ni dans un test, ni dans une
leçon de revue. Une règle propre à une base s'écrit dans la base (son
`AGENTS.md`), un nom propre à l'opérateur dans `hub-config.local.yaml`.
Trois gardes, sur les termes que `confidentialite.py` déduit de la machine :
`kb_propose` refuse de les déposer dans une base publique, les hooks de
`.githooks/` refusent de les commiter ou de les pousser, `tests/test_neutralite.py`
les cherche dans les fichiers versionnés du hub et des bases publiques.

**Une nouvelle capacité d'écriture ne va pas dans `tools/`.** La surface MCP
exposée aux sessions consommatrices se limite à `kb_propose`, confiné à
`proposals/pending/`. Tout ce qui touche au corpus vit dans `review.py`, appelé
en ligne de commande par un humain ou le gestionnaire.

**Le rendu d'un document passe par `lecture/rendu.py`, et seulement par lui.**
Un second rendu — un export, une autre interface — divergerait du premier ;
une autre interface renvoie vers la page du hub (§ 5 bis.3). Et la limite
d'imbrication de markdown-it ne se redescend pas : à sa valeur par défaut, le
parseur perd en silence la fin des documents profonds.

**Le travail bloquant passe par `anyio.to_thread.run_sync`.** Un appel git ou
ripgrep exécuté directement dans le handler bloquerait la boucle d'événements et
sérialiserait toutes les requêtes de l'instance.

**Ajouter un outil** : créer `tools/<nom>_tool.py` exposant `SCHEMA`,
`description(registry) -> str` et `run(registry, arguments) -> str`, puis
l'inscrire dans `server.TOOLS`. Un outil qui rend aussi des données expose
`OUTPUT_SCHEMA` et `run_structured() -> Sortie` (texte + `structuredContent`) :
le client MCP valide ces données contre le schéma, et refuse un résultat sans
erreur qui n'en porterait pas. La conversion des erreurs, le re-scan silencieux
et les notifications sont pris en charge par `server.py`.

---

## 9. Ce qui n'est pas fait, et pourquoi

Hors périmètre v0 par décision de la spec (§ 10.3), pas par oubli : extensions
`tools`/`skills` d'un bundle ; `review: agent|auto` ; validation automatique de
schéma ; authentification des contributeurs ; politique d'incrément de version ;
index de recherche dérivé ; revue d'import outillée ; multi-hub.

`kb_proposal_status` a quitté cette liste : livré par l'amendement rév. 4.1
(§ 5.7 de la spec).

`kb_search` multi-bases a quitté cette liste : livré (§ 6 ter), spec pré-cadrée
au § 10.3 appliquée à la lettre.

**Synchronisation remote** a quitté cette liste : la lettre du § 4.5 restait
« [v1+] : politique de synchronisation outillée » — livrée en version minimale
(§ 6 quater) : fast-forward-only, au démarrage de chaque instance, jamais de
push, divergence toujours signalée plutôt qu'écrasée. Ce que le § 4.5 laisse
explicitement à l'opérateur — une divergence, un remote durablement
injoignable — reste manuel.

**Refusé, et il faut savoir pourquoi avant de le re-proposer.** La validation du
frontmatter d'une proposition contre `schema.yaml` est un contresens du modèle
d'affirmation sémantique : le schéma décrit le corpus, la mise en forme est le
travail du gestionnaire. Le rescan « partagé au niveau du hub » supposerait un
état partagé ou un démon, contraires au § 4.4 ; le besoin est couvert par le
re-scan implicite de `kb_list`.

**Le volet template du § B5 n'est pas dans ce dépôt.** `okf-bundle-template` est
un livrable distinct, publié sur GitHub et non monté dans le devcontainer ; la
modification qui lui revenait a été livrée en patch, appliquée en amont, puis
retirée d'ici. C'est la procédure à reprendre pour toute évolution du template.

La rév. 4.3 a suivi la même procédure : `governance.checks` documenté dans le
manifeste du template et dans `INSTANTIATE.md`, appliqué en amont
(`okf-bundle-template` 8b0f5fd), puis le patch retiré d'ici. Le conteneur n'a
aucune clé pour le template : une clé de déploiement à usage unique a servi au
push, puis a été supprimée des deux côtés.

La rév. 4.5 aussi : le profil de base et `cites`, en commentaire dans
`schema.yaml` et `okf-bundle.yaml`, et l'étape 6 d'`INSTANTIATE.md`, appliqués
en amont le 2026-11-02 (`okf-bundle-template` 0aeb292, identique au patch),
puis le patch retiré d'ici. `docs/patches/README.md` garde la règle pour le
prochain.

**L'index de recherche dérivé mérite un mot** : la spec dit de ne l'ajouter que
si ripgrep devient *mesurablement* insuffisant. Mesure du 2026-10-13, sept bases
installées (3 492 documents) : sur la plus grosse (2 476 documents), découverte
+ recherche en **0,15 s** par requête (médiane de 8 requêtes × 5 passes) ; sur
toutes les bases à la fois (`base: "*"`), **0,25 s**. La mesure précédente
(0,15 s sur 856 documents) a été faite sur un corpus trois fois plus petit, et le
coût n'a pas bougé : rien ne justifie un index aujourd'hui.

**Extraits bornés par résultat dans `kb_search` n'est pas fait.** Piste
retenue par le propriétaire (2026-09-10, cf. § 6 sexies) pour traiter à la
racine ce que le correctif de message ne fait que documenter : borner la
taille de chaque extrait indépendamment de `max_results`, plutôt que de
laisser un seul résultat consommer l'essentiel du plafond de sortie. Pas
implémenté ici — à reprendre après relecture de la spec § 1.5 et § 5 et du
format de sortie existant, pas avant.
