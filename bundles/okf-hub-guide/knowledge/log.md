# Journal des mises à jour

Historique des changements du corpus, groupé par date (convention OKF § 9), le
plus récent en premier. Le gestionnaire y ajoute une ligne à chaque intégration.

## 2026-12-29

* **Proposer** : un rejet porte un code en plus de son motif (rév. 4.12).

## 2026-12-27

* **Cycle de vie** : la session d'`okf-ranger` ne lit que la base qu'elle range,
  quand cette base est partagée.
* **Rôles** et **Proposer** : des notes peuvent arriver par un canal de
  l'opérateur (`okf-hub receive`, rév. 4.11), avec leur émetteur authentifié.

## 2026-12-24

* **Cycle de vie** : le retrait d'une base refuse aussi de perdre un travail non
  commité (fichier modifié ou non suivi, `git stash`) ou un commit resté sur une
  autre branche locale.

## 2026-12-23

* **Guide en rév. 4.10** : instance servie en HTTP (mode local seulement), seuil
  avant la revue en mode agent, relecteur auteur git des commits de résolution,
  descriptions de bases abrégées quand elles sont nombreuses, extraits de
  recherche bornés. Le mode équipe et la réception de propositions par la
  réplique (rév. 4.9) sont dits spécifiés et non codés.

## 2026-11-18

* **Cycle de vie** et **Rôles** : mise à jour de suivi, livrée avec le code
  (rév. 4.8) — niveau d'une base (privée ou partagée), publication vers une
  réplique, revue en mode agent (`okf-ranger`) et ses bornes.
* **Chercher et lire** : projection `select` des données déclarées (rév. 4.8) ;
  la recherche par le sens reste non livrée.
* **Proposer** : une réplique ne reçoit pas de proposition ; une revue en mode
  agent escalade ce qui sort de ses bornes.

## 2026-11-02

* **Chercher et lire** : la recherche lit aussi, sur demande, les propositions
  en attente — après le corpus, marquées « non intégré » ; `kb_list` date la
  plus ancienne (rév. 4.7).
* **Proposer** : un doublon se vérifie par la recherche, propositions en
  attente comprises, plutôt que par la seule liste de leurs objets.
* **Chercher et lire** : un chemin part de la racine du corpus, sans son
  répertoire en tête ; la lecture qui l'oublie donne le bon chemin.

## 2026-10-29

* **Chercher et lire** : `kb_find` prend aussi le texte comme critère (`query`, en
  ET strict) et repère ce qui cite un document d'amont modifié depuis (rév. 4.6).
* **Chercher et lire** : mise à jour de suivi, livrée avec le code (rév. 4.5) —
  `kb_find` pour établir une existence ou une absence par critères, en un
  appel ; il entre dans la stratégie de repli quand rien ne sort.

## 2026-09-17

* **Chercher et lire** : mise à jour de suivi, pas de proposition — le corpus
  était en retard sur des mécanismes déjà livrés au code fin août / début
  septembre. Ajout des liens interbase dans `path` de `kb_read`
  (`<base>:/<chemin>`), de `kb_search` multi-bases (`base` en liste ou `"*"`),
  et de la nature de la troncature de `kb_search` (par volume, pas par
  nombre — relever `max_results` ne fait rien réapparaître).

## 2026-08-30

* **Initialisation** : création de la base à partir de `okf-bundle-template`.
  Elle comble une lacune structurelle — une session consommatrice ne voit ni le
  README du hub, ni sa documentation d'API, ni son CLAUDE.md.
* **Rôles** : les trois rôles et la frontière de confiance à l'écriture, avec les
  anti-patterns constatés.
* **Lecture** : séquences, mécanismes de recherche (repli ET→OU, déclassement des
  sommaires), chaînage d'un extrait vers une section.
* **Propositions** : critères de recevabilité, sémantique des types, et le
  contresens sur `schema.yaml` clarifié par la rév. 4.1.
* **Cycle de vie** : les cinq étapes, avec le rôle et le moyen de chacune, et la
  raison pour laquelle aucune opération de création ou de retrait n'est exposée
  par MCP.

## 2026-11-15

* **Rév. 4.8** : le guide rattrape le hub.
  * **Rôles** : la revue en mode agent — les deux clés, ce que l'outil borne,
    l'escalade, et ce que cela change pour une session qui propose.
  * **Cycle de vie** : le niveau d'une base (privée ou partagée) choisi à la
    création, la revue par `okf-ranger`, la publication vers une réplique et ce
    qu'une session voit de la réplique (date de copie, lecture seule,
    visibilité).
  * **Lecture** : rapatrier des valeurs avec `select` plutôt que des documents.
