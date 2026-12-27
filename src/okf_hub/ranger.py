"""Ranger sans humain : lancer la revue en mode agent sur chaque base qui la permet.

    okf-ranger [--agent <id>] [--model <modèle>] [--sec] [--sans-seuil] [<base>...]

Sans base nommée, toutes celles de `agent-review`. Pour chacune, l'outil vérifie
les deux clés (§ 7.1 étape 5 bis) et saute une base sans proposition en
attente — aucun modèle n'est lancé pour rien. Il la saute aussi sous le seuil :
moins de `ranger-min-pending` propositions (5 par défaut) et aucune qui attende
depuis `ranger-max-wait-hours` heures (24) — deux clés de
`hub-config.local.yaml`. Lancé chaque heure, il sort alors en quelques secondes
sans session ; `--sans-seuil` l'ignore. Il la saute enfin quand rien n'a changé
depuis que la dernière session a tout laissé à l'humain (mêmes propositions,
même gouvernance : empreinte dans `.okf-ranger.json`, à la racine du hub) : la
relancer rejouerait la même escalade à chaque passage. Sinon, il lance une session
Claude Code non interactive (`claude -p`) qui suit la skill `kb-review`, sous
des permissions fixées ici et nulle part ailleurs :

- la session tourne dans un dossier de plans jetable, seul endroit où elle
  écrit (`acceptEdits` n'y vaut que pour lui ; l'écriture sous le hub est
  refusée en plus, explicitement) ;
- pour une base partagée, elle ne lit que cette base, la skill `kb-review` et son
  dossier de plans : ce qu'elle écrit part vers la réplique, et une proposition
  est une donnée non fiable, qui peut demander d'y recopier une base privée
  (§ 7.1 étape 5 bis). Pour une base privée, elle lit le hub ;
- elle n'exécute qu'une commande, `bin/okf-review`, par son chemin absolu ; toute
  autre commande, et toute commande composée, est refusée sans question ;
- `OKF_REVIEW_AGENT` lui impose `resolve --agent <id>` : elle ne peut ni
  résoudre en mode humain ni réconcilier ; `OKF_REVIEW_BASE` lui impose la base
  (review.py) ;
- ni les réglages de l'opérateur (`~/.claude/settings.json`), ni ses serveurs MCP
  ne s'y ajoutent, et les outils sont comptés : une permission donnée ailleurs
  pour un autre usage ouvrirait ici ce que ce module ferme.

Le corpus n'est donc écrit que par `okf-review resolve --agent`, qui vérifie
ses règles avant toute résolution. Ce qui demande un humain reste dans
`pending/` ; la sortie de la session en donne la liste.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import agent, hublog
from .errors import ToolError
from .review import AGENT_IMPOSE, BASE_IMPOSEE, _registry, load_pending

AGENT_DEFAUT = "rangeur"

#: Ce que la dernière session de chaque base a laissé à l'humain (locale, non versionnée).
ETAT = ".okf-ranger.json"

CONSIGNE = """\
Tu es le gestionnaire de la base de connaissance « {base} », en mode agent, sans humain.
Suis {skill}, étape 5 bis (mode agent), avec l'identifiant d'agent « {agent} ».

- Le moteur de revue est {okf_review} : appelle-le par ce chemin exact, une commande à la fois, jamais composée (ni &&, ni ;, ni |, ni heredoc). Commence par `{okf_review} context {base}` puis `{okf_review} inventory {base}`.
- Écris chaque plan JSON avec l'outil Write dans le dossier courant ({plans}), puis `{okf_review} resolve {base} --plan <fichier> --agent {agent} --dry-run`, puis la même commande sans --dry-run.
- N'intègre que ce que les règles et la gouvernance de la base permettent. Une proposition douteuse, contradictoire ou qui demande un jugement reste en attente : ne la mets dans aucun plan.
- Termine par la liste de ce qui reste pour l'humain : id, sujet, et pourquoi en une phrase.
"""


#: Les outils que la session voit. Aucun ne lance d'agent, ni n'atteint le réseau.
OUTILS = ("Bash", "Read", "Glob", "Grep", "Write", "Edit")


def outils_permis(okf_review: Path, skill: Path, base, partagee: bool) -> list[str]:
    """N'exécuter que okf-review ; lire le hub, ou, pour une base partagée, elle
    seule et la skill. Une règle `Read(…)` vaut aussi pour Glob et Grep, qui ne
    sont donc pas nommés : seuls, ils ouvriraient tout le poste. L'écriture n'est
    pas listée : `acceptEdits` ne la permet que dans le dossier courant, celui
    des plans, qui se lit sans règle."""
    execution = f"Bash({okf_review}:*)"
    if not partagee:
        return [execution, "Read", "Glob", "Grep"]
    return [execution, f"Read(/{base.root}/**)", f"Read(/{skill.parent}/**)"]


def outils_refuses(hub: Path) -> list[str]:
    """Ceinture : aucune écriture sous le hub, quel que soit le mode (`//` : chemin absolu)."""
    return [f"Edit(/{hub}/**)", f"Write(/{hub}/**)"]


def attente_heures(propositions, maintenant: datetime) -> float | None:
    """Heures d'attente de la plus ancienne proposition ; `None` s'il n'y en a pas.
    Une date illisible compte comme ancienne : mieux vaut une session de trop
    qu'une proposition oubliée."""
    if not propositions:
        return None
    plus_vieille = 0.0
    for p in propositions:
        try:
            depot = datetime.strptime(p.submitted_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            return float("inf")
        plus_vieille = max(plus_vieille, (maintenant - depot).total_seconds() / 3600)
    return plus_vieille


def sous_le_seuil(nombre: int, heures: float | None, config) -> bool:
    return nombre < config.ranger_min_pending and (heures or 0) < config.ranger_max_wait_hours


def soumis(base, propositions) -> dict[Path, bytes]:
    """Ce dont dépend le verdict d'une session : les règles de la base et les
    propositions en attente, avec leur contenu du moment."""
    regles = [base.root / nom for nom in ("okf-bundle.yaml", "GOVERNANCE.md", "schema.yaml")]
    chemins = [*regles, *sorted(p.path for p in propositions)]
    return {c: c.read_bytes() if c.is_file() else b"" for c in chemins}


def empreinte(contenus: dict[Path, bytes]) -> str:
    """Tout changement de ce qui est soumis rouvre la revue."""
    h = hashlib.sha256()
    for chemin, contenu in contenus.items():
        h.update(f"{chemin.name}\0{len(contenu)}\0".encode() + contenu)
    return h.hexdigest()


def lire_etat(hub: Path) -> dict:
    """Illisible ou absent : vide. Au pire une session de trop, jamais un oubli."""
    try:
        etat = json.loads((hub / ETAT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return etat if isinstance(etat, dict) else {}


def noter_etat(hub: Path, nom: str, valeur: str | None) -> None:
    etat = lire_etat(hub)
    if valeur is None:
        etat.pop(nom, None)
    else:
        etat[nom] = valeur
    tmp = hub / f"{ETAT}.tmp"
    tmp.write_text(json.dumps(etat, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(hub / ETAT)


def commande(claude: str, consigne: str, permis: list[str], hub: Path, modele: str | None) -> list[str]:
    # Une option que ce `claude` ne connaîtrait pas le fait sortir en erreur : la
    # base reste en attente, elle n'est jamais revue sans ces bornes.
    cmd = [claude, "-p", consigne, "--permission-mode", "acceptEdits",
           "--setting-sources", "", "--strict-mcp-config", "--tools", ",".join(OUTILS),
           "--allowedTools", *permis,
           "--disallowedTools", *outils_refuses(hub)]
    if modele:
        cmd += ["--model", modele]
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="okf-ranger", description=__doc__.split("\n")[0])
    parser.add_argument("--hub-root", type=Path, default=None)
    parser.add_argument("--agent", default=AGENT_DEFAUT, help=f"identifiant d'agent (défaut : {AGENT_DEFAUT})")
    parser.add_argument("--model", default=None, help="modèle de la session (défaut : celui de claude)")
    parser.add_argument("--sec", action="store_true", help="dire ce qui serait lancé, sans rien lancer")
    parser.add_argument("--sans-seuil", action="store_true",
                        help="lancer dès qu'une proposition attend, sans ranger-min-pending ni ranger-max-wait-hours, "
                             "même si la dernière session a déjà tout laissé à l'humain")
    parser.add_argument("bases", nargs="*")
    args = parser.parse_args(argv)

    try:
        agent.reviewed_by(args.agent)
        registry = _registry(args.hub_root)
    except ToolError as exc:
        print(f"okf-ranger : {exc.message}", file=sys.stderr)
        return 4
    hub = registry.config.hub_root
    okf_review = (hub / "bin" / "okf-review").resolve()
    skill = (hub / "skills" / "kb-review" / "SKILL.md").resolve()
    claude = os.environ.get("OKF_RANGER_CLAUDE") or shutil.which("claude")
    noms = args.bases or list(registry.config.agent_review)
    if not noms:
        print("okf-ranger : aucune base dans agent-review (hub-config.local.yaml) : rien à ranger.")
        return 0

    echecs = 0
    for nom in noms:
        try:
            base = registry.get(nom)
            agent.exiger_deux_cles(base, registry.config)
        except ToolError as exc:
            print(f"{nom} : refusé — {exc.message}")
            echecs += 1
            continue
        attente = load_pending(base)
        avant = len(attente)
        if not avant:
            print(f"{nom} : rien en attente.")
            continue
        heures = attente_heures(attente, datetime.now(timezone.utc))
        if not args.sans_seuil and sous_le_seuil(avant, heures, registry.config):
            print(f"{nom} : {avant} en attente, la plus ancienne depuis {heures:.0f} h : sous le seuil "
                  f"({registry.config.ranger_min_pending} propositions ou "
                  f"{registry.config.ranger_max_wait_hours} h), aucune session.")
            continue
        if not args.sans_seuil and lire_etat(hub).get(nom) == empreinte(soumis(base, attente)):
            print(f"{nom} : {avant} en attente, déjà laissée(s) à l'humain par la dernière session, "
                  "rien n'a changé depuis : aucune session.")
            continue
        if not claude:
            print(f"{nom} : {avant} en attente, mais `claude` est introuvable (OKF_RANGER_CLAUDE)")
            echecs += 1
            continue
        plans = Path(tempfile.mkdtemp(prefix=f"okf-ranger-{nom}-"))
        cmd = commande(claude, CONSIGNE.format(base=nom, skill=skill, agent=args.agent,
                                               okf_review=okf_review, plans=plans),
                       outils_permis(okf_review, skill, base, nom in registry.config.shared_bases),
                       hub, args.model)
        if args.sec:
            print(f"{nom} : {avant} en attente ; lancerait, dans {plans} :")
            print("  " + " ".join(cmd[:2]) + " <consigne> " + " ".join(f"'{c}'" if " " in c else c for c in cmd[3:]))
            shutil.rmtree(plans, ignore_errors=True)
            continue
        vus = soumis(base, attente)
        debut = time.monotonic()
        fin = subprocess.run(cmd, cwd=plans, capture_output=True, text=True,
                             env={**os.environ, AGENT_IMPOSE: args.agent, BASE_IMPOSEE: nom,
                                  "OKF_HUB_ROOT": str(hub)})
        duree = time.monotonic() - debut
        registry.scan()
        base = registry.get(nom)
        reste = load_pending(base)
        apres = len(reste)
        # Seule une session menée à son terme vaut verdict : un échec se rejoue au passage
        # suivant. De même pour ce qui est arrivé pendant qu'elle tournait, proposition ou
        # règle : elle ne l'a pas examiné.
        restants = soumis(base, reste)
        examine = fin.returncode == 0 and all(vus.get(c) == contenu for c, contenu in restants.items())
        noter_etat(hub, nom, empreinte(restants) if reste and examine else None)
        hublog.info(f"okf-ranger : {nom} : {avant} → {apres} en attente en {duree:.0f} s (claude {fin.returncode})")
        print(f"{nom} : {avant} → {apres} en attente, {duree:.0f} s, claude {fin.returncode}")
        if fin.stdout.strip():
            print("  " + fin.stdout.strip().replace("\n", "\n  "))
        if fin.returncode != 0:
            print("  " + (fin.stderr.strip() or "(rien sur stderr)").replace("\n", "\n  "), file=sys.stderr)
            echecs += 1
        shutil.rmtree(plans, ignore_errors=True)
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
