---
type: Procédure
title: Déposer une proposition recevable, et en relire le verdict
description: >
  Ce qui fait qu'une proposition est intégrée plutôt que rejetée, le contresens
  le plus fréquent sur schema.yaml, et comment retrouver la résolution.
tags: [kb_propose, kb_proposal_status, kb_governance]
applies-to: "rév. 4.10"
generated:
  by: "claude-code/opus-5"
  at: 2026-08-30T00:00:00Z
verified:
  - by: claude-code/opus-5.5
    at: 2026-11-02T00:00:00Z
    note: >-
      vérifier un doublon par la recherche, propositions en attente comprises
      (rév. 4.7), plutôt que par la seule liste de leurs objets
  - by: claude-code/opus-5.5
    at: 2026-11-18T00:00:00Z
    note: >-
      rév. 4.8 : une réplique ne reçoit pas de proposition, ses instructions
      disent où proposer ; une base en mode agent peut être revue sans humain
  - by: claude-code/sonnet-5.6
    at: 2026-12-23T00:00:00Z
    note: >-
      relu contre la rév. 4.10 : réplique toujours sans dépôt (la réception
      prévue par la rév. 4.9 n'est pas codée), seuil de la revue en mode agent
---

# Déposer une proposition, et en relire le verdict

Une proposition est une **affirmation sémantique** : tu affirmes un fait, avec
sa provenance. Tu ne rédiges pas un document, tu ne proposes pas un diff, tu ne
mets rien en forme. La mise en forme est le travail du gestionnaire.

## La séquence

```
kb_governance  → ce que cette base exige d'une proposition
kb_search      → que dit le corpus aujourd'hui sur ce sujet ?
                 et, propositions en attente comprises : quelqu'un l'a-t-il déjà signalé ?
kb_propose     → le dépôt. Note l'identifiant retourné.
```

`kb_governance` n'est pas une formalité : les règles d'intégration varient d'une
base à l'autre. Certaines rejettent une affirmation sans seconde source ;
d'autres exigent la version du produit sur laquelle le constat a été fait. Tu ne
peux pas deviner.

`kb_search` avant de proposer sert à deux choses : savoir si ton fait **contredit**
un document existant — ce qui change le type de ta proposition — et pouvoir citer
le document concerné, ce qui fait gagner du temps à la revue.

Demande-lui aussi les **propositions en attente** : la même recherche lit alors
ce que d'autres sessions ont déposé et qu'aucune revue n'a encore intégré. Ces
résultats viennent après ceux du corpus, chacun marqué « non intégré ». Si ton
fait y figure déjà, ne le redépose pas tel quel : un doublon coûte une revue.
Dépose seulement ce qui manque — une source de plus, une correction —, en citant
l'identifiant de la proposition existante dans tes sources. La liste des objets
en attente que donne `kb_list` aide aussi, mais elle ne lit que les objets, pas
le texte, et c'est elle qui est coupée la première quand la file est longue.

## Choisir la base avant de déposer

Une proposition ne se dépose que dans **une** base, et le gestionnaire de cette
base ne la déplace pas : hors périmètre, elle est rejetée avec le nom de la base
qui l'accueillerait, et c'est à toi — ou à l'humain — de la redéposer. Chaque
aller-retour coûte une revue. Lis la section « Périmètre » que `kb_governance`
retourne pour chaque base candidate **avant** le dépôt, pas après le rejet :
quand plusieurs bases couvrent un même sujet, c'est elle qui dit laquelle prend
quoi, et souvent l'une renvoie explicitement à l'autre.

Un constat relevé sur plusieurs objets ou plusieurs documents appartient souvent
à **deux** bases à la fois : la règle générale à l'une, le détail de chaque cas à
l'autre. Dépose alors deux propositions, une par base, plutôt qu'une seule que le
gestionnaire devra découper.

## Le contresens le plus fréquent

**Le `schema.yaml` d'une base décrit le frontmatter de son corpus, pas celui des
propositions.** Ta proposition n'a pas à s'y conformer. N'essaie pas de produire
un document conforme au schéma : soumets l'information, le gestionnaire la mettra
en forme à l'intégration. Les champs de l'outil de proposition sont le seul
format requis.

Ce contresens est assez fréquent pour avoir motivé une clarification de la
spécification. Si tu te surprends à construire un frontmatter, arrête-toi.

## Ce qui fait la différence entre intégré et rejeté

**Une provenance exploitable.** « J'ai constaté que » ne se vérifie pas. Une URL,
un numéro d'incident, une référence de ticket, un constat daté et localisé : si
personne ne peut aller vérifier, la proposition est invérifiable et sera rejetée
par la plupart des bases.

**Un sujet qui permet le regroupement.** Le sujet déclaré sert au gestionnaire à
rapprocher les propositions qui parlent de la même chose — doublons,
contradictions, compléments. Un sujet précis fait bien regrouper ; un sujet vague
isole ta proposition et lui fait perdre son contexte.

**Le bon type.** Quatre valeurs, qui ne veulent pas dire la même chose au
gestionnaire :

| Type | Quand |
|---|---|
| `observation` | Un fait constaté, sans présumer d'un document existant |
| `correction` | Le corpus dit le contraire, et tu peux dire lequel |
| `addition` | Le sujet est couvert, tu le complètes |
| `question` | Une lacune : tu n'as pas la réponse, tu signales qu'elle manque |

Une `question` ne sera jamais intégrée telle quelle — c'est normal, ce n'est pas
un échec. Elle déclenche une enquête ou un rejet motivé.

**Une confiance honnête.** Surestimer la confiance ne fait pas passer une
proposition : les règles de la base croisent confiance et sources. Une confiance
basse assumée, avec une bonne source, passe mieux qu'une confiance haute qu'on ne
peut pas vérifier.

## Si c'est une réplique qui te sert

Une réplique ne fait que lire : `kb_propose` n'y existe pas, et ce n'est pas une
panne. La source de chaque base est sur la machine de l'opérateur, et c'est là
seulement qu'une proposition peut être verrouillée, commitée puis revue. Les
instructions de la réplique disent par quelle voie proposer : suis-la, ne
cherche pas à écrire ailleurs.

La spécification (rév. 4.9) prévoit qu'une réplique puisse un jour recevoir des
propositions dans une boîte que l'opérateur relève, et les signer de l'identité
de l'appelant. **Rien de cela n'est codé** : aujourd'hui, une réplique ne reçoit
aucune proposition.

La voie indiquée peut être un canal où tu laisses une note : une affirmation et
au moins une source, sans avoir à choisir la base (rév. 4.11). Une note qui porte
un secret ou un terme privé, ou qu'aucune base partagée ne couvre, est refusée
avec son motif ; les autres deviennent des propositions, revues comme la tienne.

## Après le dépôt

**Rien n'est intégré.** Le corpus n'a pas bougé. Ta proposition attend une revue,
qui peut prendre des jours. Ne raisonne pas comme si le fait était désormais dans
la base. Dans une base revue en mode agent, la revue passe sans humain mais dans
des bornes fixes : ce qui en sort est escaladé et reste en attente. Elle attend
aussi un seuil (plusieurs propositions ou une attente maximale) : par défaut,
une proposition seule peut attendre vingt-quatre heures (voir `roles-et-ecriture.md`).

**Note l'identifiant** retourné au dépôt. C'est lui qui te permettra de retrouver
le verdict, dans cette session ou dans une autre :

```
kb_proposal_status  → en attente / intégrée / rejetée
kb_read             → si intégrée, les documents cités par la résolution
```

Une proposition rejetée porte son motif, et depuis la rév. 4.12 un code qui dit
pourquoi en un mot (`doublon`, `sans-source`, `hors-perimetre`…). Lis-les : ils
t'apprennent la règle que tu as manquée, et c'est ce qui te fait proposer mieux
la fois suivante. Un rejet n'est pas un échec du circuit, c'est le circuit qui
fonctionne.
