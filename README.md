# OKF Bundle Hub

Serveur MCP donnant à des sessions Claude multiples et isolées un accès en
lecture à des bases de connaissance markdown, et un moyen de les **alimenter
sans jamais les modifier directement**.

Implémente la spécification « OKF Bundle Hub v0 » (identifiant de version dans
les manifestes : `bundle-spec: "0.1"`).

## Documentation

| Document | Contenu |
|---|---|
| [`docs/SPEC-okf-bundle-hub-v0.md`](docs/SPEC-okf-bundle-hub-v0.md) | **La spécification.** Elle fait autorité ; tous les renvois « § x.y » du code y renvoient. |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Conception : choix d'implémentation, mécanismes de correction, écarts assumés, traçabilité test ↔ exigence. |
| [`docs/API.md`](docs/API.md) | Contrat des huit outils `kb_*` : schémas, sorties, codes d'erreur, séquences typiques. |
| [`docs/J0-verification-okf.md`](docs/J0-verification-okf.md) | La spec OKF externe et ses trois divergences avec celle du hub. |
| [`CLAUDE.md`](CLAUDE.md) | Orientation pour une session ouvrant ce dépôt. |
| [`skills/kb-review/SKILL.md`](skills/kb-review/SKILL.md) | Déroulé de revue du rôle gestionnaire. |

## Principes

- **Git est canonique.** Tout l'état vit dans les dépôts git des bases. Aucune
  base de données. Tout index ou cache est dérivé et régénérable.
- **Frontière de confiance à l'écriture.** Les sessions consommatrices ne
  modifient jamais le corpus : elles déposent des propositions. Seul le rôle
  gestionnaire intègre.
- **Une base sans le hub reste utilisable.** Un bundle est un dépôt markdown
  lisible par un humain ou n'importe quel outil.
- **Optimisation = économie de tokens.** Les outils retournent le minimum
  pertinent ; toute sortie volumineuse est plafonnée (~4 000 tokens) avec
  troncature signalée.

## Démarrage

### Tout en une commande

Une fois les dépendances installées (`uv sync`, déjà fait par le
`post-create` du devcontainer), `okf-hub setup` enchaîne les cinq étapes
détaillées plus bas — sans en remplacer aucune : c'est le même résultat,
automatisé pour les cas qu'il peut détecter sans deviner un identifiant ou un
secret externe.

```sh
uv run okf-hub setup
```

1. **Identité git** — configurée si elle manque encore (interactif ; `--yes`
   pour sauter la saisie plutôt qu'attendre une réponse).
2. **Clé(s) SSH** — dans un devcontainer, délègue à
   `.devcontainer/deploy-keys.sh` (idempotent : relancer `okf-hub setup`
   après avoir enregistré une clé sur GitHub la valide).
3. **Client MCP** — enregistre `okf-hub` auprès de Claude Code (`claude mcp
   add`) si la commande `claude` est dans le PATH, signale une entrée restée sur
   un autre clone (que `add` ne remplace pas), et met à jour la config de
   Claude Desktop si elle est détectée sur la machine.
4. **Bases livrées** — installe ce qui manque dans `bases/` (déjà fait
   automatiquement au premier démarrage du serveur ; utile ici pour une
   confirmation immédiate, sans attendre une connexion cliente).
5. **Hooks de confidentialité** — active `.githooks/` sur le hub et ses bases
   publiques : un commit ou une poussée qui publierait un terme privé est
   refusé (voir « Configuration locale, jamais versionnée »). Le chemin posé
   est relatif, donc valable dans un devcontainer comme sur l'hôte qui partage
   le clone. Les hooks prennent l'interpréteur de `OKF_HUB_PYTHON`, à défaut
   celui de `.venv/`, à défaut `python3` : sur un hôte dont le `.venv/` est
   celui du conteneur, poser `OKF_HUB_PYTHON`, sans quoi tout commit est
   refusé.

Chaque étape sans objet dans l'environnement courant (pas de devcontainer,
aucun client MCP détecté, Claude Desktop absent, `bootstrap-bundles: false`)
est signalée comme telle dans le rapport final — jamais silencieuse — et
renvoie vers la procédure manuelle correspondante ci-dessous : hub hors
devcontainer, client MCP configuré à la main, hub derrière `docker exec`.

### Dans le devcontainer (recommandé)

Ouvrir le dépôt dans VS Code → *Reopen in Container*. Le `post-create` installe
ripgrep, `uv` et les dépendances, pose l'identité git, prépare les deploy keys,
puis lance les tests.

#### Identité git

Un commit poussé sous une adresse qui n'existe pas n'est rattaché à aucun compte
GitHub : ni auteur identifiable dans l'historique, ni contribution comptée. Le
conteneur lit donc `.devcontainer/git-identity.env`, **non versionné** — chaque
mainteneur a la sienne :

```sh
cat > .devcontainer/git-identity.env <<'EOF'
OKF_GIT_NAME="Prénom NOM"
OKF_GIT_EMAIL="<id>+<login>@users.noreply.github.com"
EOF
```

L'adresse `noreply` de GitHub (*Settings > Emails*) garantit le rattachement au
compte sans publier d'adresse personnelle. Sans ce fichier, `post-create.sh`
retombe sur une identité locale **et le signale bruyamment** : c'est un défaut
de repli, pas un réglage.

#### Pousser depuis le devcontainer

Un remote en `git@github.com:` n'a dans un conteneur ni clé ni agent —
`git push` échoue en « Permission denied (publickey) », et le commit reste sur
place sans que rien ne le signale. Les remotes en `https://` semblent marcher
sans rien faire, mais par le helper de credentials de VS Code : ils tombent dès
qu'un processus git tourne hors de cette session — `bootstrap.py` au démarrage
du serveur, un `docker exec`.

`.devcontainer/deploy-keys.sh` règle les deux cas avec **une deploy key par
dépôt**, dans un volume nommé monté sur `~/.ssh` (elles survivent aux rebuilds).
Il inventorie les dépôts — `origin` du hub, amonts de `bundles/upstreams.yaml`,
remotes des bases clonées —, génère la clé manquante de chacun, écrit le
`~/.ssh/config` associant dépôt et clé, et affiche les clés publiques restant à
enregistrer avec l'URL exacte où le faire (*Settings > Deploy keys > Add deploy
key*, cocher *Allow write access* pour pouvoir pousser). Il est idempotent :
relancez-le après chaque enregistrement.

Jamais de clé de compte (*Settings > SSH and GPG keys*) : elle ouvrirait **tous**
les dépôts du compte, en écriture, depuis un conteneur où tournent des sessions
Claude. Une deploy key ne vaut que son dépôt et se révoque seule.

Les URL versionnées ne sont pas touchées : `bundles/upstreams.yaml` doit rester
clonable depuis n'importe quelle machine. L'aiguillage vers la bonne clé passe
par des `url.<alias>.insteadOf` dans la config git **globale du conteneur**,
posés uniquement pour les deploy keys déjà acceptées par GitHub — tant qu'une
clé n'est pas enregistrée, l'accès existant continue de fonctionner. La
migration se fait donc dépôt par dépôt, sans coupure.

**Sans aucun matériel de clé dans le conteneur** : faire tourner un `ssh-agent`
sur l'hôte *avant* d'attacher VS Code, qui en transmet la socket. Le montage
devient alors inutile et peut être retiré — mais le hub ne peut plus rien
pousser quand VS Code est détaché.

Ce montage est un écart assumé à la lettre du § 4.3 de la spec (« montage : le
répertoire du hub uniquement ») : motif, mesure de ce qu'il ouvre et manière de
l'annuler sont dans [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) § 5.3. C'est
un **volume**, jamais un bind sur un répertoire de l'hôte — la distinction est
gardée par un test.

#### Enregistrement automatique de la clé (GitHub App, optionnel)

L'enregistrement d'une deploy key reste, par défaut, la procédure manuelle
ci-dessus : coller la clé publique affichée dans *Settings > Deploy keys*.
Pour l'automatiser — utile dès qu'on ajoute plusieurs bases — installer une
**GitHub App** dédiée, une fois, **hors du conteneur** :

1. **Créer la GitHub App** (github.com → *Settings > Developer settings > GitHub
   Apps > New GitHub App*), avec la permission de dépôt **Administration :
   Read & write**, et aucune autre. C'est la permission GitHub App la plus
   étroite qui couvre la gestion des deploy keys par API — GitHub n'expose
   pas de permission plus fine dédiée aux seules deploy keys ; `Administration`
   permet aussi des actions plus larges sur le dépôt concerné (renommer,
   gérer la protection de branches, etc.). Aucun webhook n'est nécessaire.
2. **Installer l'App** sur le ou les dépôts concernés (le hub, et/ou les
   bases dont on gère aussi le dépôt) — ce choix borne exactement les dépôts
   couverts, comme pour une deploy key classique.
3. **Sur votre machine, jamais dans le conteneur**, fabriquer un jeton
   d'installation de courte durée (~1h, révocable en désinstallant l'App) à
   partir de la clé privée de l'App téléchargée à l'étape 1 :

   ```sh
   APP_ID=<identifiant de la GitHub App>
   INSTALLATION_ID=<identifiant de l'installation — visible dans l'URL après l'installation>
   PEM=<chemin vers la clé privée .pem de l'App>

   now=$(date +%s)
   b64url() { openssl base64 -A | tr '+/' '-_' | tr -d '='; }
   jwt_header=$(printf '{"alg":"RS256","typ":"JWT"}' | b64url)
   jwt_payload=$(printf '{"iat":%d,"exp":%d,"iss":"%s"}' "$((now-60))" "$((now+300))" "$APP_ID" | b64url)
   jwt_sig=$(printf '%s.%s' "$jwt_header" "$jwt_payload" | openssl dgst -sha256 -sign "$PEM" | b64url)
   jwt="$jwt_header.$jwt_payload.$jwt_sig"

   curl -sS -X POST -H "Authorization: Bearer $jwt" \
     -H "Accept: application/vnd.github+json" \
     "https://api.github.com/app/installations/$INSTALLATION_ID/access_tokens" \
     | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])'
   ```

4. **Dans le conteneur**, exporter ce jeton pour la durée d'une seule
   invocation, puis relancer l'enregistrement :

   ```sh
   export OKF_HUB_GH_APP_TOKEN=<jeton collé depuis l'étape 3>
   .devcontainer/deploy-keys.sh
   ```

   Le jeton n'est jamais écrit sur disque ni journalisé — il ne vit que dans
   cette variable, le temps de l'appel API, et expire de lui-même. Sans lui
   (cas par défaut), le script se comporte exactement comme avant : rien
   n'est cassé si vous ignorez cette section.

**Ce que ce choix n'est pas** : jamais un jeton de compte GitHub, jamais un
scope `repo` global, et surtout — la clé privée de la GitHub App elle-même
**n'entre jamais dans ce conteneur**, où tournent des sessions Claude qui
exécutent du code ; seul un jeton d'installation déjà limité et expirant y
transite, une fois, à l'initiative de l'opérateur. Détail du raisonnement et
de ce que la permission `Administration` ouvre au-delà des deploy keys :
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) § 5.3 bis.

### Sur une machine, sans conteneur

Prérequis : Python ≥ 3.11, git, [ripgrep](https://github.com/BurntSushi/ripgrep).

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh    # si uv n'est pas installé
uv sync
uv run pytest -q
```

## Outils MCP

| Outil | Rôle |
|---|---|
| `kb_list` | Bases disponibles, avec titre, objet, nombre de documents et de propositions en attente, et date de la plus ancienne. `include_pending_concerns` ajoute les sujets en attente. |
| `kb_search` | Recherche plein texte dans une ou plusieurs bases. Mode `keyword` (ET strict, repli automatique en OU signalé) ou `regex` (dialecte ripgrep). Chaque extrait porte le heading de sa section, après `§`, à reporter tel quel dans `kb_read`. `include_pending` cherche aussi dans les propositions en attente, après le corpus, résultats marqués « non intégré ». |
| `kb_read` | Lecture d'un document, ou d'une seule section. Au-delà du seuil, retourne la table des headings — `force: true` pour passer outre. |
| `kb_find` | Documents par critères structurés — texte, type, tags, champs, présence ou absence d'une section, sous-chemin, documents qui en citent un autre (jusqu'au 3e degré), amont modifié depuis, ancienneté — triés au besoin par citations ou priorité de ré-audit, ou effectifs par valeur (`count_by`). Total exact par base : zéro est une réponse. Sortie structurée en plus du texte. |
| `kb_governance` | Golden rules et schéma de frontmatter d'une base. Signale par un bandeau une gouvernance en `status: draft`. |
| `kb_propose` | Dépose une proposition dans `proposals/pending/`. Seul outil d'écriture, et il ne touche jamais au corpus. |
| `kb_proposal_status` | État et résolution des propositions : intégrée (avec les documents modifiés) ou rejetée (avec le motif). Lecture pure. `id` ou `submitted_by` requis. |
| `kb_hub_rescan` | Rapport de découverte : bundles rejetés avec motif, collisions de `name`. La découverte elle-même est déjà déclenchée par `kb_list`. |

Le paramètre `base` est toujours le champ `name` du manifeste, jamais le nom du
répertoire dans `bases/` — les deux diffèrent dès qu'un clone est renommé.

**Le `schema.yaml` d'une base décrit le frontmatter de son corpus, pas celui des
propositions.** Une proposition n'a pas à s'y conformer : soumettez
l'information, sa mise en forme conforme au schéma relève du gestionnaire à
l'intégration. Les champs de `kb_propose` sont le seul format requis.

## Consulter les bases dans un navigateur

```sh
uv run okf-hub web              # http://127.0.0.1:8077/, lecture seule
uv run okf-hub web --port 9000
```

Un processus à part des instances MCP, sur le même moteur de lecture que
`kb_find` : liste des bases, navigation dans le corpus, documents rendus avec
leurs sources, leurs liens entrants et sortants — entre bases compris —, leur
histoire (propositions intégrées, commits, propositions en attente qui les
nomment), leur impact et la dérive de ce qu'ils citent. L'**Explorer** réunit
recherche plein texte et critères de `kb_find`, avec la répartition du résultat,
et cherche aussi dans les propositions en attente, par le même moteur que
`kb_search` avec `include_pending` ;
s'y ajoutent les vues déclarées par le profil d'une base, sa gouvernance, ses
manques, ses propositions et son journal, une chronologie de tout le hub, le
graphe des bases, l'état de la découverte et des dépôts, et une page « à
propos ».
Toutes les routes sont en `GET`, rien n'est jamais écrit. Ctrl+K saute vers une
base, un document ou une proposition depuis n'importe quelle page, et propose
les titres qui répondent quand rien n'est unique ; la boîte des propositions
réunit celles en attente de toutes les bases, et la page de chacune montre ce
qu'il faut pour la trancher. Les adresses
(`/b/<base>/<chemin>`, `/b/<base>/-/propositions`…) sont stables : une autre
interface y renvoie pour la lecture et passe par MCP pour les données
(spec § 5 bis).

**Mode local** (défaut) : pas d'authentification, toutes les bases visibles,
écoute sur une adresse de bouclage seulement. **Mode équipe** : un proxy inverse
authentifie (SSO) et transmet l'identité dans un en-tête ; dans
`hub-config.local.yaml` :

```yaml
web:
  host: 0.0.0.0                       # hors bouclage : mode équipe seulement
  identity-header: X-Forwarded-User
  groups-header: X-Forwarded-Groups   # facultatif
  trusted-proxies: [172.18.0.5]       # défaut : le bouclage
  visibility:                         # une base absente n'est servie à personne
    ma-base: ["*"]
    mon-autre-base: [equipe-a]
```

L'en-tête n'est cru que sur une connexion venue d'un proxy de
`trusted-proxies` ; toute autre connexion est refusée. Un lien entrant n'est
montré que si le visiteur peut lire la base qui cite.

**Au démarrage de la session**, par un service systemd utilisateur — à adapter
aux chemins de la machine :

```ini
# ~/.config/systemd/user/okf-hub-web.service
[Unit]
Description=okf-hub : consultation web des bases (lecture seule)

[Service]
# ripgrep doit être dans ce PATH : celui des services utilisateur est minimal.
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=<venv du hub>/bin/okf-hub --hub-root <racine du hub> web
Restart=on-failure
RestartPreventExitStatus=2     # configuration invalide : relancer n'y change rien

[Install]
WantedBy=default.target
```

```sh
systemctl --user enable --now okf-hub-web
```

Le processus lit la copie de travail du hub : après une mise à jour, le
relancer. Sous WSL, une écoute sur `127.0.0.1` est joignable depuis Windows par
`http://localhost:<port>/`.

Une base améliore son affichage en déclarant un **profil** dans son
`schema.yaml` — provenance et sa preuve, facettes de tags, sections à rôle,
vues (spec § 3.5) — et ses dépendances dans `cites` (§ 3.3). Sans profil, tout
s'affiche quand même.

## Connecter un client Claude

Deux transports, pour la même instance : **stdio** (défaut) — chaque client
connecté lance sa propre instance du serveur — ou **HTTP** (`--transport http`,
rév. 4.9) — un processus permanent que les clients joignent par une adresse
(« Une instance HTTP », plus bas).

### Claude Code

```sh
claude mcp add okf-hub -- /chemin/vers/okf-hub/.venv/bin/python -m okf_hub \
    --hub-root /chemin/vers/okf-hub
```

Ou dans `.mcp.json` à la racine d'un projet :

```json
{
  "mcpServers": {
    "okf-hub": {
      "command": "/chemin/vers/okf-hub/.venv/bin/python",
      "args": ["-m", "okf_hub", "--hub-root", "/chemin/vers/okf-hub"],
      "env": { "PYTHONPATH": "/chemin/vers/okf-hub/src" }
    }
  }
}
```

### Claude Desktop

Dans `claude_desktop_config.json` : mêmes `command` et `args`.

### Depuis Windows, hub dans WSL

La commande doit traverser la frontière WSL. `wsl.exe` prend le relais :

```json
{
  "mcpServers": {
    "okf-hub": {
      "command": "wsl.exe",
      "args": [
        "-d", "Ubuntu", "--cd", "/home/<utilisateur>/okf-hub", "--",
        "/home/<utilisateur>/okf-hub/.venv/bin/python", "-m", "okf_hub"
      ]
    }
  }
}
```

Points de vigilance : utiliser des chemins **Linux** après `--`, et vérifier le
nom de la distribution avec `wsl.exe -l -q`.

### Hub dans un devcontainer

Le client doit lancer le serveur *à l'intérieur* du conteneur :

```json
{
  "mcpServers": {
    "okf-hub": {
      "command": "docker",
      "args": [
        "exec", "-i", "<nom-ou-id-du-conteneur>",
        "/workspaces/okf-hub/.venv/bin/python", "-m", "okf_hub"
      ]
    }
  }
}
```

`-i` est indispensable : sans lui, stdin est fermé et la poignée de main MCP
échoue sans message.

### Une instance HTTP (un processus permanent)

```sh
okf-hub --hub-root <racine du hub> --transport http        # http://127.0.0.1:8079/mcp
```

C'est la même instance que celle de stdio — mêmes outils (`kb_propose` et
`kb_hub_rescan` compris), mêmes sorties, mêmes erreurs, même périmètre
(`--scope`) —, servie en MCP *streamable HTTP* sur `/mcp`, et sur rien d'autre.
Un seul processus, quel que soit le nombre de clients : c'est la réponse aux
clients, ou aux passerelles MCP, qui ne ferment pas leur session et laissent
s'accumuler une instance stdio par session. Adresse, port et pairs admis se règlent
dans la clé `http` de `hub-config.local.yaml` (jamais versionné) :

```yaml
http:
  host: 127.0.0.1                # défaut ; 0.0.0.0 dans un conteneur
  port: 8079                     # défaut
  trusted-proxies: [172.18.0.5]  # défaut : 127.0.0.0/8 et ::1
```

Connexion d'un client :

```sh
claude mcp add --transport http okf-hub http://127.0.0.1:8079/mcp    # Claude Code
```

ou, dans `.mcp.json` : `{"mcpServers": {"okf-hub": {"type": "http", "url": "http://127.0.0.1:8079/mcp"}}}`.
Une passerelle MCP y pointe de même son entrée `okf-hub`.

**Mode local, le seul servi pour l'instant.** Aucune authentification : l'appelant
est l'opérateur, qui voit toutes les bases du périmètre. La garde est
l'adresse du pair : seules les connexions venues d'une adresse de
`trusted-proxies` sont acceptées, les autres refusées avant MCP. Par défaut, le
bouclage ; pour une **passerelle dans un autre conteneur**, l'instance écoute
sur une adresse que le conteneur joint (`host: 0.0.0.0`) et `trusted-proxies`
nomme l'adresse de la passerelle — et d'elle seule : nommer un pair remplace le
défaut. Ne jamais ouvrir `trusted-proxies` à un réseau où une machine tierce
peut se connecter : elle lirait et alimenterait toutes les bases. L'en-tête
`Origin` est validé à chaque requête (une page ouverte dans le navigateur du
poste ne peut pas appeler l'instance : rebinding DNS) ; un client sans navigateur
n'en envoie pas. Seule la méthode `POST` de `/mcp` répond.

Les clés du mode équipe (`identity-header`, `groups-header`, `visibility`,
`propose`) sont refusées au démarrage avec leur motif : l'identité des appelants
est l'étape suivante de la rév. 4.9, et servir sans elle ouvrirait toutes les
bases à qui joindrait le port.

**Sans session.** Rien n'est gardé par client : chaque requête porte un appel et
reçoit sa réponse. Un redémarrage de l'instance ne coûte au client que l'appel en
cours, sans reconnexion à faire ; l'arrêter ne laisse rien à expirer. Hors d'une
réponse, il n'y a pas de canal du serveur vers le client : **aucune notification
`tools/list_changed`** n'est émise, et la description de `kb_list` d'un client qui
ne redemande pas la liste des outils peut rester périmée (cosmétique, comme avec
stdio). Les *contenus* sont toujours à jour : les re-scans ci-dessous tiennent.

**Exploitation.** Un processus à relancer à la main ou par une unité de service,
sur le modèle de `okf-hub web` :

```ini
# ~/.config/systemd/user/okf-hub-http.service
[Unit]
Description=okf-hub : instance MCP en HTTP (mode local)

[Service]
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=<venv du hub>/bin/okf-hub --hub-root <racine du hub> --transport http
Restart=on-failure
RestartPreventExitStatus=2     # configuration invalide : relancer n'y change rien

[Install]
WantedBy=default.target
```

Après une mise à jour du hub, la relancer. Une exception dans un outil reste une erreur de
cet appel (`IO_ERROR`) ; la mort du processus interrompt les appels en cours de
tous les clients, et ne laisse que ce qu'elle laissait déjà : un verrou libéré par
le noyau, au pire une proposition écrite et non commitée, rattrapée par la
réconciliation. Le journal est `hub.log`, comme pour stdio ; `--verbose` le
duplique sur la sortie d'erreur, et fait parler uvicorn.

### Vérifier

```sh
.venv/bin/python -m okf_hub --hub-root . --verbose
```

Le serveur attend sur stdin ; le journal part sur stderr. `Ctrl-D` pour sortir.
Si rien n'apparaît, `hub.log` porte la trace du démarrage.

## Importer une base

```sh
git clone <url> bases/<nom>
```

Puis `kb_hub_rescan` depuis une session connectée. **Il n'y a pas d'autre
étape** — c'est un invariant du produit.

Pour créer une base : partir du template
[`okf-bundle-template`](https://github.com/Movida/okf-bundle-template) et dérouler son
`INSTANTIATE.md`.

### Choisir dans un catalogue plutôt que taper une URL

`bundles/upstreams.yaml` peut porter, en plus de l'URL, un titre, une
description et des tags par base connue :

```sh
uv run okf-hub catalog list                    # ce qui est connu, déployé ou non
uv run okf-hub catalog list --tag rh           # filtré par tag
uv run okf-hub catalog show <nom>              # détail d'une entrée
uv run okf-hub catalog add <nom> <url> --title "…" --description "…" --tag rh
uv run okf-hub catalog import <nom>            # git clone <url> bases/<nom> — rien d'autre
```

`catalog import` exécute exactement la commande ci-dessus : c'est le même
invariant, seulement l'URL exacte à ne plus connaître ou taper. `catalog
add`/`remove` ne font qu'éditer `bundles/upstreams.yaml` ; une entrée sans
titre ni description ni tag reste une simple URL, comme avant ce catalogue
(compatibilité intégrale avec le format historique).

### ⚠ Avant d'importer un bundle tiers

Importer un bundle en v0 est sans risque d'**exécution** — `tools/` et
`skills/` ne sont pas chargés — mais pas sans risque d'**influence**. Trois
vecteurs d'injection de prompt existent :

1. `title` et `description` du manifeste, injectés dans les descriptions
   d'outils MCP, donc dans le contexte de **toutes** les sessions connectées,
   sans même que quiconque ouvre le bundle ;
2. `GOVERNANCE.md`, injecté dans le contexte du gestionnaire ;
3. `CLAUDE.md`, dans celui de toute session ouvrant le dépôt.

La validation du manifeste limite la surface (pas de retour à la ligne dans
`title`, `description` normalisée et plafonnée à 500 caractères) sans
l'éliminer.

**Consigne v0 : n'importer que des bundles de confiance, et relire le
manifeste, `GOVERNANCE.md` et `CLAUDE.md` avant le premier usage de tout
bundle tiers.**

## Retirer une base

Avant ce cycle, retirer une base n'était qu'une suppression manuelle de
répertoire, documentée en prose (`okf-hub-guide`, cycle de vie § 5), jamais
outillée :

```sh
uv run okf-hub catalog retire <nom>            # garde-fous, puis suppression
uv run okf-hub catalog retire <nom> --forget   # + oublie l'entrée du catalogue
```

Trois garde-fous, jamais bloquants avec `--force` : aucune proposition ne doit
dormir dans `proposals/pending/` de la base ; aucun travail ne doit y être non
commité (fichier modifié ou non suivi, `git stash`) ; et — si elle a un remote —
tous les commits de ses branches locales doivent y être (vérification **locale
uniquement**, sans nouvel accès réseau ; les commits d'un dépôt purement local
ne sont jamais concernés). Si git ne peut pas répondre, le retrait est refusé
aussi. La suppression elle-même reste ce qu'elle a toujours été : le
répertoire du bundle sous `bases/`, jamais l'entrée du catalogue (séparée,
`--forget` pour l'oublier aussi) ni le dépôt distant. Rien n'est perdu tant que
le dépôt existe ailleurs — un bundle est un dépôt git autonome. Le retrait est
visible dès le prochain `kb_list` ou `kb_hub_rescan`.

## Modèle multi-instances — à lire avant d'exploiter

Le transport stdio implique qu'**une instance du serveur tourne par client
connecté**. Plusieurs processus opèrent donc simultanément sur les mêmes dépôts
git. Conséquences pratiques (une instance HTTP, elle, sert tous ses clients : mêmes
règles, voir « Une instance HTTP » et ci-dessous) :

### Chaque instance découvre les bases pour elle-même

Il n'y a ni état partagé ni démon : la vérité est sur le disque, chaque instance
la relit. Deux déclencheurs automatiques, chacun sous un **cooldown de 5 s par
instance**, font qu'une base importée après le démarrage d'une session lui
devient visible sans intervention :

- **tout `kb_list` déclenche la découverte** avant de répondre ;
- une erreur `UNKNOWN_BASE` déclenche un re-scan silencieux, puis retente
  l'appel.

Les deux comptent leur cooldown séparément : lister puis appeler dans la foulée
une base importée entre-temps fonctionne, le premier appel ne consomme pas le
re-scan du second.

**Le cooldown ne retient pas une base arrivée** (rév. 4.9) : un re-scan qu'il
retiendrait a lieu quand même si les entrées de `bases-dir` ont changé depuis le
dernier parcours — leurs noms, et la cible de celles qui sont des liens. Le
cooldown d'une instance HTTP vaut pour tous ses appelants, et le re-scan
d'`UNKNOWN_BASE` consommé par l'un aurait rendu l'erreur à l'autre, la base
pourtant sur le disque. Une base dont le répertoire existait déjà (vide, en cours
de clonage) et se remplit sans que ses entrées de `bases-dir` changent reste, elle,
sous le cooldown : cinq secondes, ou `kb_hub_rescan`.

`kb_hub_rescan` reste utile pour *voir le rapport* d'un import — bundles rejetés
avec leur motif, collisions de `name` — pas pour rafraîchir.

Un rescan « partagé au niveau du hub » a été demandé et **refusé** : il
supposerait précisément l'état partagé que ce modèle exclut.

### Certains clients ignorent `tools/list_changed`

Le serveur émet la notification MCP `tools/list_changed` quand la liste des
bases change. Claude Desktop l'a historiquement ignorée. **L'implémentation ne
compte pas dessus** : ce sont les re-scans ci-dessus qui garantissent le
fonctionnement.

Conséquence visible, et purement cosmétique : la *description* de `kb_list`,
qui énumère les bases connues, peut rester périmée dans le contexte d'une
session. Le *contenu* que l'outil retourne, lui, est à jour.

### Les écritures sont sérialisées, les lectures ne le sont pas

Toute écriture git prend un verrou `flock()` exclusif sur
`bases/<nom>/.okf-hub.lock` — libéré automatiquement à la mort du processus, et
partagé entre le serveur et le script `okf-lock`. Au-delà de 15 s d'attente, une
erreur `BASE_BUSY` invite à réessayer.

Les lectures (`kb_search`, `kb_read`) ne prennent aucun verrou. Une lecture
pendant une intégration peut donc voir un état intermédiaire du worktree.
Accepté en v0.

## Le rôle gestionnaire

Le gestionnaire n'est pas un démon : c'est une session Claude invoquée à la
demande, outillée par la skill [`kb-review`](skills/kb-review/SKILL.md).

Installer la skill pour Claude Code :

```sh
mkdir -p ~/.claude/skills
ln -s "$PWD/skills/kb-review" ~/.claude/skills/kb-review
```

Puis, dans une session : « passe en revue les propositions de la base `<name>` ».

Le moteur sous-jacent est utilisable seul :

```sh
bin/okf-review reconcile <base>            # étape 0, rattrapage
bin/okf-review reconcile <base> --apply
bin/okf-review context   <base>            # golden rules + schéma + corpus
bin/okf-review inventory <base> --full     # propositions en attente
bin/okf-review resolve   <base> --plan plan.json --dry-run
bin/okf-review resolve   <base> --plan 01.json --plan 02.json --dry-run
bin/okf-review verify    <base> --plan 01.json --plan 02.json   # sur une copie
bin/okf-review resolve   <base> --plan plan.json
bin/okf-review resolve   <base> --plan 01.json --plan 02.json --checks
```

`--dry-run` fait tous les contrôles de l'exécution sans rien écrire :
propositions présentes dans `pending/`, sections trouvées, fusion de frontmatter
acceptée. Répété, `--plan` vérifie une **cascade** de plans comme s'ils étaient
exécutés dans l'ordre ; l'exécution, elle, n'accepte qu'un plan à la fois.

`verify` va plus loin : il rejoue les plans **pour de vrai** sur une copie
jetable de tout le hub (chaque base clonée depuis son HEAD), puis lance les
contrôles que la base déclare dans son manifeste — ce qu'aucun `--dry-run` ne
peut voir, puisque ces règles sont propres à la base :

```yaml
# okf-bundle.yaml de la base
governance:
  rules: ./GOVERNANCE.md
  checks:
    - python3 _work/scripts/gen_index.py
    - python3 _work/scripts/check_all.py
```

Rien n'est lancé sans l'accord de l'opérateur : la base doit figurer dans
`trusted-checks` de `hub-config.local.yaml` (voir « Configuration »), après
relecture de ses scripts. Le serveur MCP ne lance jamais ces commandes. Les
contrôles tournent après le dernier plan ; `--each` les lance après chaque plan
pour désigner le fautif ; `--plan <base>:<chemin>` vérifie un lot qui touche
plusieurs bases, dans l'ordre d'exécution. En cas d'échec, la copie est
conservée avec un journal par commande.

`resolve` exécute ensuite la même suite pour de vrai : **un commit par plan**,
dans l'ordre, en sautant ceux dont les propositions sont déjà résolues — après
une interruption, on relance la même commande. Avec `--checks`, les contrôles
approuvés tournent ensuite dans la base, et ce qu'ils ont régénéré est commité
à part (`regen:`), sous le verrou. Le répertoire de travail doit être propre
hors `proposals/` ; un contrôle en échec ne commite rien de plus.

`resolve` et `reconcile --apply` prennent eux-mêmes le verrou, à la granularité
imposée : **une résolution complète = une acquisition**. Ne pas les envelopper
dans `okf-lock`.

Pour toute autre séquence git sur une base, passer par le wrapper :

```sh
root=$(bin/okf-base-path ma-base root)
bin/okf-lock ma-base -- sh -c "git -C '$root' … && git -C '$root' commit -m '…'"
```

Le verrou doit couvrir la séquence **complète**, jamais commande par commande.

### Sans confirmation : le mode agent

Une base peut être revue sans confirmation humaine (spec § 7.1, étape 5 bis) si
**deux clés** sont tournées : son manifeste déclare `governance.review: agent`, et
l'opérateur l'inscrit dans `agent-review` de `hub-config.local.yaml`. La revue
passe alors par :

```sh
okf-review resolve <base> --plan plan.json --agent <identifiant>
```

L'outil — pas le modèle — refuse tout le lot avant la première résolution si un
plan touche à la gouvernance, au profil ou au manifeste, vide un document, ou,
dans une base partagée, retire ou modifie une ligne hors des champs de fraîcheur,
ou intègre une proposition sans reprendre une de ses sources. Le reste
s'escalade : la proposition reste en attente, et la skill en dresse la liste.
Chaque commit porte `Reviewed-By: agent:<identifiant>`. Pour qu'une revue des
bases partagées ne lise jamais une base privée, branchez sa session sur une
instance `okf-hub --scope shared`, et ne lui donnez accès qu'aux répertoires de
ces bases.

Pour ranger sans personne, d'une tâche planifiée :

```sh
bin/okf-ranger                 # toutes les bases de agent-review ; --sec : dire sans lancer
bin/okf-ranger --agent rangeur --model <modèle> <base>
```

Pour chaque base aux deux clés qui a des propositions en attente — et seulement
celles-là : aucun modèle n'est lancé pour rien —, et qui atteint le seuil — au
moins `ranger-min-pending` propositions (5 par défaut), ou une qui attend depuis
`ranger-max-wait-hours` heures (24) ; `--sans-seuil` l'ignore —, `okf-ranger`
(sauf si la dernière session a déjà laissé ces mêmes propositions à l'humain,
sous les mêmes règles : il le dit et n'en rejoue pas)
lance une session
`claude -p` qui suit la skill `kb-review`, sous des permissions qu'il fixe, sans
vos réglages ni vos serveurs MCP : elle lit le hub — **pour une base partagée,
cette base seulement** —, n'exécute que `bin/okf-review` (par son chemin absolu ;
une commande composée est refusée), n'écrit que dans un dossier de plans jetable,
`OKF_REVIEW_AGENT` lui interdit de résoudre autrement qu'en mode agent sous cet
identifiant, ou de réconcilier, et `OKF_REVIEW_BASE` de nommer une autre base. Il donne pour chaque base le nombre de
propositions en attente avant et après, la durée, et la liste des escalades.

## Limitations v0 assumées

### Le corps d'une proposition résolue n'est pas relisible via MCP

`kb_proposal_status` rend l'état, la résolution, `integrated-into` et le motif de
rejet — c'est la boucle complète du contributeur, sans accès git. Ce qu'il ne
rend **pas**, délibérément, c'est le **corps** de la proposition : il peut peser
16 Ko, et une fois intégrée, ce qui compte est le corpus, lisible par `kb_read`
en suivant `integrated-into`.

Pour relire le texte exact d'une proposition rejetée :

```sh
git -C bases/<nom> log --grep "Proposal: prop-2026-08-30-a3f2"
cat bases/<nom>/proposals/rejected/prop-2026-08-30-a3f2.md
```

### `submitted_by` n'est pas authentifié

C'est un champ déclaratif. Il ne doit peser dans aucune décision d'intégration.
Une instance HTTP en mode local n'y change rien : elle n'authentifie personne.

### Aucun push automatique

Le clone présent dans `bases/` est la copie canonique. Au démarrage, chaque
instance avance une base sur son remote **en fast-forward seulement** (voir
« Elles se synchronisent avec leur remote au démarrage ») ; elle ne pousse
jamais, et une divergence est signalée, jamais résolue. Pousser reste manuel et
**hors garanties**.

Pratique recommandée : pousser après chaque session de revue.

```sh
git -C bases/<nom> push
```

Une exception, dans un seul sens : la publication d'une base partagée vers sa
réplique, sous gardes (ci-dessous).

## Publier une base partagée

Une base nommée dans `shared-bases` (voir « Configuration locale ») peut être
poussée vers une **réplique** — une copie en lecture, sur une autre machine,
qui la sert quand celle-ci est éteinte (spec § 4.6). Une fois par base, le
remote :

```sh
git -C bases/<nom> remote add replica <url du dépôt de la réplique>
```

Puis, après chaque revue :

```sh
okf-hub publish <nom>             # ou --dry-run pour seulement passer les gardes
```

Rien ne part si la base n'est pas partagée, si un commit à envoyer porte un
terme privé (nom d'une base privée, `private-terms` ; les noms des bases
partagées sont permis), ou si le détecteur voit un secret : clé privée, jeton
aux formats connus, valeur affectée à un nom de secret (`password: …`), plus
les expressions de `secret-patterns`. Une référence (`op://…`, `${VAR}`) n'est
pas un secret. Le refus donne le commit, le fichier, la ligne et la règle, sans
recopier la valeur. La poussée se fait en avance rapide seulement : si la
réplique a divergé, rien n'est forcé. Rien n'est tiré de la réplique : ce qu'elle a déjà se lit
dans son annonce de réception, la publication n'a besoin que du droit de pousser. Le remote se change par
`publish-remote`.

### Recevoir des notes d'un canal

Des sessions qui n'atteignent pas le hub peuvent laisser ce qu'elles apprennent
dans un canal à vous (une file, un courrier). Un script le relève et passe les
notes au hub, une par ligne (spec § 4.6.f) :

```sh
okf-hub --scope shared receive --submitted-by process:mon-releveur < notes.jsonl
```

```json
{"key": "file#42", "from": "equipe-x", "claim": "Le bouton est dans le menu profil.", "sources": ["https://exemple.org/note"], "base": "ma-base-partagee", "subject": "reconnexion"}
```

`from` est l'émetteur **que le canal a authentifié**, jamais ce que la note dit
d'elle-même. `base` et `subject` sont facultatifs : `claude` choisit la base des
notes qui n'en nomment pas, en un seul appel (`--model` pour le choisir ;
`OKF_RANGER_CLAUDE` donne son chemin hors d'un shell de connexion). Le hub rend
une ligne par note, dans le même ordre :

| `verdict` | Que faire de la note |
|---|---|
| `deposited`, `already` | La retirer du canal : elle est dans `base`, sous `id` |
| `refused` | Répondre à l'émetteur avec `code` et `reason`, puis la retirer |
| `failed` | La laisser : elle se rejoue sans risque de doublon. `code: plafond` n'est pas une panne, son tour viendra |

Rien n'est commité avant que la note ait passé les gardes de `publish`. Une base
privée, publique ou inconnue répond la même chose : `hors-perimetre`.

### La réplique, sur l'autre machine

`okf-hub replica` sert les bases partagées en **MCP sur HTTP** (`/mcp`), en
lecture seule : `kb_list` (avec la date de chaque copie), `kb_search`,
`kb_read`, `kb_find`, `kb_governance`, `kb_proposal_status`. Elle se place
derrière un proxy inverse qui authentifie et transmet l'identité, comme le mode
équipe de l'interface web ; chaque base n'est servie qu'aux identités que sa
ligne de `visibility` nomme, et une base fermée se répond comme une base
absente. Elle ne charge que les bases de sa propre `shared-bases`.

```yaml
# hub-config.local.yaml de la machine de la réplique
shared-bases: [ma-base-partagee]
replica:
  host: 0.0.0.0
  port: 8078
  identity-header: X-Forwarded-User     # requis
  trusted-proxies: [172.18.0.5]         # défaut : le bouclage
  visibility:
    ma-base-partagee: ["*"]
  propose-hint: "Pour proposer : …"     # repris dans les instructions du serveur
```

Chaque base y arrive par `git push` dans un dépôt nu, dont le hook
`post-receive` bascule la copie servie :

```sh
git init --bare /srv/depots/ma-base-partagee.git
cat > /srv/depots/ma-base-partagee.git/hooks/post-receive <<'HOOK'
#!/bin/sh
exec okf-hub --hub-root /srv/okf-hub replica receive ma-base-partagee
HOOK
chmod +x /srv/depots/ma-base-partagee.git/hooks/post-receive
```

`receive` tire un clone neuf dans `bases/.copies/` et bascule le lien
`bases/ma-base-partagee` vers lui d'un seul `rename()` ; la copie précédente
reste pour une lecture en cours, les plus anciennes sont supprimées. Le
premier appel qui suit voit la nouvelle copie. Le répertoire `bases/` de la
réplique n'a pas à être sauvegardé : une publication le reconstruit.

## Bases par défaut

Deux bases documentent le hub lui-même. Ce sont des **bundles ordinaires** —
aucun traitement de faveur dans le code, et le hub tourne sans elles — mais elles
comblent une lacune structurelle : une session connectée en MCP ne voit ni ce
README, ni `docs/API.md`, ni `CLAUDE.md`. Elle ne dispose que des outils et de
leurs descriptions.

Le serveur les annonce dans son champ `instructions`, le seul texte qu'une
session reçoit sans dépenser d'appel — et seulement si elles sont déployées.

### `okf-hub-guide` — mode d'emploi pour une session

Séquences d'appels, stratégie de recherche et de lecture, rôles et frontière de
confiance à l'écriture, ce qu'est une proposition recevable, et le cycle de vie
complet d'une base : créer, déployer, alimenter, réviser, retirer — avec à chaque
étape le rôle qui l'exécute et le moyen employé.

**Elle ne contient aucun schéma d'outil**, par golden rule. La référence vit dans
les descriptions d'outils et dans `docs/API.md` ; une troisième copie serait la
seule qu'aucun test ne garde, et une base se met à jour par le circuit de
propositions quand une référence d'API doit bouger en verrou avec le code.

Cette exclusion n'est pas qu'une intention : `tests/test_bases_meta.py` lit les
`SCHEMA` du code et échoue si un corpus meta cite un outil inexistant, attribue à
un outil un paramètre absent de son schéma, ou introduit un tableau de référence.

### `okf-hub-feedback` — retours sur l'outillage

Le hub est son propre premier cas d'usage : les retours sur **les outils** — pas
sur le contenu métier des autres bases — arrivent par le circuit standard.

```
kb_governance      base=okf-hub-feedback        → ce qu'un retour recevable contient
kb_propose         base=okf-hub-feedback …      → le dépôt
kb_proposal_status base=okf-hub-feedback id=…   → le verdict, plus tard
```

Deux golden rules décident de la recevabilité : **citer l'outil concerné** et
**décrire le comportement observé** (entrées, base, sortie obtenue, sortie
attendue) avant toute demande d'évolution. Son corpus porte la roadmap des
évolutions — décidées, reportées, refusées, avec le motif de chaque arbitrage —
et les limitations connues.

### Elles s'installent au premier lancement

Leur **source** est versionnée dans [`bundles/`](bundles/). Au démarrage, le
serveur installe dans `bases/` celles qui manquent : un `git clone` du hub suffit
donc à disposer du guide, sans second dépôt à cloner.

```sh
bin/okf-bootstrap --list     # ce qui est livré, et ce qui est déployé
bin/okf-bootstrap            # installe ce qui manque, sans rien écraser
```

Pour maîtriser entièrement le contenu de `bases/`, mettre
`bootstrap-bundles: false` dans `hub-config.yaml`.

### Elles se synchronisent avec leur remote au démarrage

Une base clonée depuis un dépôt canonique (`bundles/upstreams.yaml`, ou
importée manuellement avec son propre remote) est mise à jour en
**fast-forward-only** à chaque démarrage d'une instance de serveur, avant sa
première découverte. Jamais de push : le § 4.5 de la spec confie toute
synchronisation à l'opérateur, ce mécanisme ne fait qu'automatiser le pull
quand il est sûr.

Une divergence — des propositions locales commitées par `kb_propose` mais
jamais poussées, pendant que le dépôt canonique a lui aussi avancé — n'est
**jamais écrasée** : elle est signalée dans `hub.log`, et la synchronisation de
cette base attend une résolution manuelle. Un remote absent, injoignable, ou
une base occupée par une écriture en cours ne bloque jamais le démarrage.

Désactivable par `sync-on-start: false` dans `hub-config.yaml`, pour un
opérateur qui gère ses pulls lui-même.

**Pourquoi deux emplacements.** Une base doit être **son propre dépôt git**. Si
elle n'était qu'un sous-répertoire du dépôt du hub, `gitops.commit_paths`
exécuterait `git -C` dans le dépôt englobant, et un `kb_propose` de n'importe
quelle session **commiterait sur la branche `main` du hub** — sans erreur. Le
détail est dans [`bundles/README.md`](bundles/README.md).

La source de vérité diffère ensuite selon la base.

**`okf-hub-guide`** est rédigée par les mainteneurs, en verrou avec le code :
`bundles/` fait foi, elle est semée de là, et un test vérifie que la copie
déployée n'en diverge pas.

**`okf-hub-feedback`** est alimentée par les sessions : son dépôt publié est
l'original, et elle est donc **clonée**, pas semée.

<https://github.com/Movida/okf-hub-feedback>

Semer une base qui a un dépôt canonique produirait sur chaque machine une
histoire git sans rapport avec la sienne, et les propositions qu'on y déposerait
seraient irrécupérables. Les dépôts canoniques sont déclarés dans
[`bundles/upstreams.yaml`](bundles/upstreams.yaml) ; si le clone échoue, la base
n'est pas installée et le journal dit comment rattraper — absente vaut mieux
qu'orpheline.

## Configuration

Le hub lit `hub-config.yaml` à sa racine (§ 4.1 de la spec). Cinq paramètres
configurables : `bases-dir` (emplacement des bundles), `read-toc-threshold`
(seuil pour retourner la table des matières au lieu du contenu complet),
`log-file` (journal partagé par toutes les instances), `bootstrap-bundles` et
`sync-on-start` (mentionnés plus haut).

### Profils de configuration

Plutôt que de configurer chaque paramètre individuellement, on peut choisir un
**profil** prédéfini via le champ `profile` de `hub-config.yaml` :

```yaml
profile: dev
```

Profils disponibles :

- **`solo`** (par défaut) : comportement actuel — bases dans `./bases`,
  seuil 8 Ko, journal activé, bootstrap et sync automatiques au démarrage.
- **`dev`** : développement local — `bootstrap-bundles: false`,
  `sync-on-start: false` ; reste identique à `solo`.
- **`ci`** : CI/tests — seuil 16 Ko, `log-file` désactivé ; reste identique
  à `solo`.

Chaque paramètre explicite dans `hub-config.yaml` surcharge la valeur du profil.
Un opérateur qui ne configure rien (fichier absent ou vide) bénéficie du profil
`solo`, garantissant le comportement actuel.

Exemple combinant profil et surcharge :

```yaml
profile: dev
read-toc-threshold: 4096  # surcharge du profil dev
```

### Configuration locale, jamais versionnée

`hub-config.local.yaml`, à côté de `hub-config.yaml`, est ignoré par git : ses
clés remplacent celles du fichier versionné. Il porte ce qui appartient à
l'opérateur de la machine — et **nomme ses bases**, qui n'ont rien à faire dans
le dépôt public du hub :

```yaml
# Bases dont `okf-review verify` peut lancer les contrôles, après relecture.
trusted-checks: [ma-base, mon-autre-base]

# Termes qu'aucun dépôt public ne doit contenir, en plus des noms des bases
# privées installées (déduits d'office).
private-terms: [MonOrganisation, NOM_DE_PROJET]

# Bases publiques en plus de celles livrées avec le hub (facultatif).
public-bases: []

# Bases partagées (spec § 4.6). Toute autre base est privée.
shared-bases: [ma-base-partagee]

# Publication (voir « Publier une base partagée ») : remote de la réplique, et
# expressions de secrets propres à l'opérateur.
publish-remote: replica
secret-patterns: ['MONORG-[0-9A-F]{32}']

# Revue sans humain (« Ranger sans personne ») : bases approuvées, et seuil
# sous lequel `okf-ranger` ne lance aucune session (défauts : 5 et 24).
agent-review: [ma-base-partagee]
ranger-min-pending: 5
ranger-max-wait-hours: 24

# Notes déposées au plus par passage de `okf-hub receive` (défaut : 20).
receive-max-notes: 20

# Instance servie en HTTP (« Une instance HTTP ») : lue par `--transport http`
# seulement, une section mal écrite n'empêche ni stdio ni `okf-hub web`.
http:
  host: 127.0.0.1
  port: 8079
  trusted-proxies: [172.18.0.5]
```

Le niveau d'une base se décide ici, jamais dans la base : le gestionnaire écrit
dans les bases, il ne doit pas pouvoir en partager une. Une instance peut se
limiter à un niveau — `okf-hub --scope shared` ne voit que les bases
partagées, `okf-hub --scope private` que les autres —, ce qui permet de
brancher une revue ou un client sur un seul niveau. Hors de son périmètre, une
base n'existe pas pour l'instance ; son nom reste un terme privé pour les
gardes ci-dessous.

Sont publics le hub et ses bases livrées qui ont un dépôt canonique
(`okf-hub-feedback`). Trois gardes y tiennent les termes privés à l'écart :
`kb_propose` refuse de les déposer dans une base publique, les hooks de
`.githooks/` (activés par `okf-hub setup`) refusent de les commiter ou de les
pousser, et `tests/test_neutralite.py` les cherche dans les fichiers versionnés.

## Invariants d'audit

Toute proposition apparaît dans **exactement deux commits** : un de soumission,
un de résolution (éventuellement partagé avec d'autres propositions du même
sujet).

```sh
git -C bases/<nom> log --grep "Proposal: <id>"          # histoire d'une proposition
git -C bases/<nom> log --grep "Submitted-By: <qui>"     # contributions d'un auteur
```

Ces invariants reposent sur le rejet des retours à la ligne dans `concerns`,
`submitted_by` et `sources` : sans cette validation, un contributeur pourrait
forger de faux trailers.

## Architecture

```
src/okf_hub/
├── __main__.py     point d'entrée : stdio, ou HTTP avec --transport http
├── transport_http.py  instance servie en HTTP : clé `http`, gardes (pair, Origin, route)
├── server.py       câblage MCP, re-scan (kb_list et UNKNOWN_BASE), notifications
├── config.py       hub-config.yaml
├── registry.py     découverte, corpus, exclusions, confinement des chemins
├── manifest.py     validation de okf-bundle.yaml
├── locking.py      flock() — fd neuf par acquisition
├── gitops.py       index git temporaire initialisé depuis HEAD, identité explicite
├── search.py       ripgrep, ET strict puis repli OU
├── bootstrap.py    installation des bases livrées (bundles/ → bases/)
├── remote_sync.py  synchronisation fast-forward-only avec le remote, au démarrage
├── governance.py   statut draft/stable d'un GOVERNANCE.md
├── mdutil.py       frontmatter, headings, sections
├── frontmatter.py  fusion de frontmatter à représentation préservée, ou refus
├── textutil.py     plafonnement des sorties
├── review.py       moteur du rôle gestionnaire
└── tools/          un module par outil kb_*
```

Langage, SDK, bibliothèque YAML, accès git, forme du wrapper de verrouillage :
ces choix étaient laissés ouverts par la spec (§ 10.1). Le raisonnement derrière
chacun, la carte détaillée des modules et les parcours d'appel sont dans
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Écarts assumés par rapport à la spec

Trois, tous mesurés, documentés et réversibles :

1. **Déclassement de `index.md` et `log.md` dans `kb_search`** — sur un corpus
   réel de 856 documents, 28 % des résultats étaient des sommaires générés ;
   2 % après déclassement.
2. **Synchronisation de l'index git partagé après commit** — sans elle,
   `git status` affiche toutes les propositions commitées comme supprimées, et
   l'étape de réconciliation les re-commite, cassant l'invariant d'audit.
3. **`ruamel.yaml` pour fusionner un frontmatter** — le principe § 1.7 exige
   une bibliothèque YAML, pas nommément PyYAML ; réémettre tout le frontmatter
   avec `safe_dump` reformatait les champs non ciblés (`tags: [a, b]` repassé
   en style bloc, timestamp ISO réécrit), ce qui égarait sans erreur les
   parseurs mono-ligne des corpus réels. La fidélité est **vérifiée avant
   écriture** ; ce qui n'est pas vérifiable est refusé.

Motif complet, mesure et manière de les annuler :
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), section « Écarts assumés ».

## Tests

```sh
uv run pytest -q                # tout, dont la boucle de stress
uv run pytest -q -m "not slow"  # sans le test deux instances × 25 itérations
```

Couvre notamment : validation de manifeste et collisions de `name`, confinement
des chemins et symlinks sortants, repli ET→OU, headings dupliqués et formatés,
plafonnement des sorties, non-destruction du tree, worktree sale, dépôt sans
HEAD, collision d'identifiant, tentatives d'injection de trailers, exclusion
mutuelle entre `okf-lock` et le serveur, et deux instances proposant en
parallèle. Pour la consultation (rév. 4.5) : classement et extraction des liens,
profil, invalidation du cache, liens entrants entre bases, `kb_find`, rendu
sans HTML ni lien dangereux, images confinées, mode équipe (connexion directe,
identité, visibilité, liens masqués), et lecture seule de bout en bout.

`tests/test_boucle_contribution.py` déroule le **critère d'acceptation** de la
rév. 4.1 : dépôt d'une proposition par un vrai client MCP en stdio, résolution
par `okf-review`, puis relecture du verdict — intégration ou motif de rejet —
toujours en MCP seul. Il tourne sur une copie du bundle `okf-hub-feedback`
réellement déployé quand il est présent.

## Hors périmètre v0

Extensions `tools`/`skills` ; `review: agent|auto` ; validation automatique de
schéma ; authentification des contributeurs ; politique d'incrément de version ;
index de recherche dérivé ; revue d'import outillée ; synchronisation remote ;
multi-hub. Reporté en v1 optionnelle : `kb_search` multi-bases.

## Licence

[Apache 2.0](LICENSE). Voir [`NOTICE`](NOTICE).

La spécification transcrite dans `docs/` est de David Morvan et suit la même
licence. Le format OKF auquel le hub se réfère est publié séparément par
Google Cloud Platform, également sous Apache 2.0.

## Contribuer

[`CONTRIBUTING.md`](CONTRIBUTING.md) — et lire d'abord la section « Ce qui ne se
négocie pas ».

Vulnérabilité : [`SECURITY.md`](SECURITY.md), advisory privée, jamais d'issue
publique.
