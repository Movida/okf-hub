---
type: Procédure
title: Cycle de vie d'une base — créer, déployer, alimenter, réviser, publier, retirer
description: >
  Les six étapes de la vie d'une base, avec à chaque fois le rôle qui l'exécute
  et le moyen employé. Aucun outil MCP ne crée ni ne supprime une base, et c'est
  délibéré.
tags: [kb_hub_rescan, kb_propose, kb-review, okf-review]
applies-to: "rév. 4.10"
generated:
  by: "claude-code/opus-5"
  at: 2026-08-30T00:00:00Z
verified:
  - by: claude-code/sonnet-5.6
    at: 2026-12-23T00:00:00Z
    note: >-
      relu contre la rév. 4.10 : instance HTTP (mode local), seuil du rangeur,
      auteur des commits de résolution ; réception par la réplique et collect
      dits non codés
---

# Cycle de vie d'une base

Une confusion à dissiper d'emblée : **il n'existe pas d'API de gestion des
bases.** Les outils MCP lisent et proposent. Créer une base, la retirer,
intégrer une proposition — ce sont des opérations de shell et de git, faites par
un rôle qui a accès à la machine du hub.

Ce n'est pas une lacune. Toute capacité d'écriture nouvelle exposée par MCP
serait, par construction, offerte à toutes les sessions connectées — y compris
celles qui n'ont aucun mandat pour l'exercer.

| Étape | Rôle | Moyen |
|---|---|---|
| Créer | opérateur, ou session avec shell | template + questionnaire d'instanciation |
| Déployer | opérateur | `git clone` dans `bases/` (ou `okf-hub catalog import`), puis découverte |
| Alimenter | toute session | `kb_propose` |
| Réviser | gestionnaire, humain ou agent | `okf-review`, en ligne de commande ; `okf-ranger` en mode agent |
| Publier | opérateur | `okf-hub publish`, vers la réplique — bases partagées seulement |
| Retirer | opérateur | `okf-hub catalog retire` (garde-fous), puis découverte |

## 1. Créer

Une base est un **bundle** : un dépôt git contenant un corpus markdown, un
manifeste, et des règles de gouvernance. On n'en écrit pas un de zéro : on part
du dépôt template, qui porte le manifeste pré-rempli, un `GOVERNANCE.md`
d'exemple, un schéma de frontmatter et un document modèle.

Le template contient un `INSTANTIATE.md` : une checklist **conçue pour être
déroulée par une session qui interroge l'humain**, question par question. Si tu
es cette session, suis-la sans inventer de valeur par défaut sur les points
marqués « demander ».

Deux points d'attention, parce qu'ils sont ratés une fois sur deux :

- **La description du manifeste est rédigée pour le routage.** Elle sera injectée
  dans les descriptions d'outils de toutes les sessions connectées, et c'est sur
  elle qu'un agent décidera d'interroger cette base plutôt qu'une autre.
  « Documentation de X » ne suffit pas : dis ce qu'on y trouve.
- **Les golden rules doivent être décidables.** Si en lisant une règle tu ne peux
  pas dire si une proposition donnée passe ou non, elle est trop vague et le
  gestionnaire ne pourra pas s'en servir.

Le `GOVERNANCE.md` du template est livré en `status: draft`. Tant qu'il l'est,
les outils le signalent : les règles affichées sont des exemples que personne n'a
validés. Le passage à `stable` est une étape explicite du questionnaire, à faire
une fois les règles arbitrées avec l'humain. Rien n'est bloqué en brouillon — les
propositions sont acceptées, la revue fonctionne.

Décide aussi de son **niveau**, avant d'y verser quoi que ce soit. Une base est
**privée** par défaut : elle ne quitte pas la machine du hub. Elle n'est
**partagée** que si l'opérateur la nomme dans `shared-bases` de la configuration
locale ; elle pourra alors être publiée vers une réplique (étape 5). Le niveau
se choisit à la création parce qu'il dit ce que la base a le droit de contenir :
une base partagée ne cite ni une base privée, ni un terme privé, ni un secret —
et la publication le vérifie à chaque envoi. Deux sujets qui n'ont pas le même
niveau font deux bases.

Enfin : **retire l'`origin` du template** avant de commiter. Un dépôt instancié
qui pointe encore sur le template expose à un `push` qui écraserait le livrable.

## 2. Déployer

Cloner le bundle dans le répertoire des bases du hub, sous le nom que tu veux —
le nom du répertoire n'a pas d'importance, c'est le champ `name` du manifeste qui
sert partout de paramètre `base`. Les deux diffèrent dès qu'un clone est renommé.

Si la base figure déjà dans `bundles/upstreams.yaml` (le catalogue de bases
connues, nommées/tagué/décrites), `okf-hub catalog import <nom>` exécute
exactement ce même `git clone` — rien d'autre, seulement l'URL exacte à ne plus
connaître ou taper. `okf-hub catalog list` montre ce qui est connu et déjà
déployé.

La découverte est ensuite automatique : toute session qui liste les bases relit
le disque avant de répondre. L'outil de rescan reste utile pour une autre raison
— il rend le **rapport** d'import : bundles rejetés avec leur motif, collisions
de nom, avertissements de compatibilité. Si une base que tu viens de déployer
n'apparaît pas, c'est là que tu apprendras pourquoi.

Vérifie ensuite, depuis une session : la base apparaît dans la liste avec son
nombre de documents ; ses règles sortent ; une recherche sur un mot du premier
document le trouve ; une proposition d'essai se dépose et se relit.

### Servir le hub : stdio ou HTTP

Par défaut, chaque client lance sa propre instance (stdio). L'opérateur peut
aussi lancer une seule instance permanente servie en HTTP (rév. 4.9) : mêmes
outils, mêmes sorties. Elle n'envoie
aucune notification : la liste des bases d'un client peut rester ancienne dans
les descriptions, mais une base arrivée est trouvée dès qu'on la nomme ou qu'on
liste. Seul le **mode local** est codé ; le mode équipe est spécifié, pas codé.

## 3. Alimenter

Par des propositions, et seulement par elles. Voir `proposer.md`.

## 4. Réviser

Le gestionnaire est une session invoquée à la demande, outillée par la skill
`kb-review`. Il ne reproduit jamais le protocole de verrouillage à la main : il
passe par le moteur `okf-review`, qui prend le verrou de la base à la bonne
granularité — **une résolution complète = une acquisition** — applique les
éditions, déplace les propositions et produit un commit unique portant les
trailers d'audit.

Trois choses qu'un gestionnaire ne fait pas : écrire dans le dépôt avec ses
propres outils d'édition ; envelopper le moteur dans le wrapper de verrouillage,
qu'il utilise déjà lui-même ; commiter avant confirmation explicite de l'humain.

Une base aux deux clés du mode agent (voir `roles-et-ecriture.md`) se revoit
sans confirmation humaine : `okf-ranger`, lancé par une tâche planifiée, ouvre
une session pour chaque base qui a des propositions en attente, et pour celles-là
seulement, une fois le seuil de l'opérateur atteint (par défaut cinq
propositions, ou une attente de vingt-quatre heures). Pour une base partagée, cette
session ne lit que la base qu'elle range. L'outil borne ce qu'elle peut intégrer ; le reste attend l'humain.
La réconciliation, elle, reste un geste humain : le mode agent la refuse.

Le commit d'une résolution a pour auteur le relecteur, humain ou
`agent:<identifiant>`, et pour committer le hub : l'historique dit qui a décidé.

La première étape d'une revue humaine est la **réconciliation**, et elle ne se saute
pas : elle rattrape les propositions écrites sur disque dont le commit n'a pas
abouti. Sans elle, l'historique d'audit de la base est incomplet.

## 5. Publier — bases partagées seulement

Une base partagée peut être servie par une **réplique** : une copie en lecture,
sur une autre machine, qui répond quand la machine du hub est éteinte. Après
chaque revue, l'opérateur la publie (`okf-hub publish <nom>`). Rien ne part si
la base n'est pas partagée, si un commit à envoyer porte un terme privé, ou si le
détecteur voit un secret ; une référence (`op://…`, `${VAR}`) n'en est pas un.
La poussée se fait en avance rapide seulement : rien n'est jamais forcé.

Si c'est la réplique qui te sert, tu le vois : `kb_list` donne pour chaque base
la date de sa copie. Elle lit (`kb_search`, `kb_read`, `kb_find`,
`kb_governance`, `kb_proposal_status`) mais ne reçoit **aucune** proposition :
ses instructions disent où proposer. Une base ne t'y est servie que si ton
identité figure dans sa visibilité ; une base fermée se répond comme une base
absente.

La rév. 4.9 prévoit que la réplique reçoive des propositions de personnes
autorisées, puis que `okf-hub collect` les relève sur la machine du hub. **Ni la
réception ni la commande n'existent encore.**

## 6. Retirer

`okf-hub catalog retire <nom>` : vérifie qu'aucune proposition n'est en attente
dans `proposals/pending/`, qu'aucun travail n'y est non commité (fichier modifié
ou non suivi, `git stash`), et — si la base a un remote — que tous les commits de
ses branches locales y sont (vérification locale, sans nouvel accès réseau), puis
supprime le répertoire du bundle sous `bases/`. `--force` passe
outre ces garde-fous ; `--forget` oublie en plus l'entrée du catalogue. Rien
d'autre que la suppression manuelle qu'il automatise : rien n'est perdu tant
que le dépôt existe ailleurs, et **une base se lit sans le hub** — c'est un
répertoire de markdown. La découverte suivante (`kb_list` ou
`kb_hub_rescan`) constate le retrait.

## Pourquoi l'invariant d'audit tient

Toute proposition apparaît dans **exactement deux commits** : un de soumission,
un de résolution — éventuellement partagé avec d'autres propositions du même
sujet. C'est ce qui permet de reconstituer l'histoire complète d'une affirmation
depuis l'historique git, sans base de données annexe.

Cet invariant est la raison de la plupart des contraintes ci-dessus : le verrou,
la granularité d'une résolution, l'interdiction d'écrire hors circuit, l'étape de
réconciliation. Ce ne sont pas des précautions abstraites — chacune garde une
manière précise de le casser.
