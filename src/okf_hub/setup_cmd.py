"""`okf-hub setup` — point d'entrée d'installation unique.

Aujourd'hui, le README documente séparément quatre étapes pour passer d'un
clone du dépôt à un hub opérationnel : préparer l'identité git du conteneur,
générer/enregistrer une clé SSH par dépôt, configurer le client MCP utilisé
(quatre variantes selon Claude Code CLI, `.mcp.json`, Claude Desktop, ou un
hub dans un devcontainer), puis installer les bases livrées. Ce module les
enchaîne en une seule commande, et y ajoute l'activation des hooks de
confidentialité (spec rév. 4.4), qu'aucun clone ne fait de lui-même.

**Ce module ne remplace aucune des procédures manuelles déjà documentées au
README** — il ne fait qu'automatiser les cas qu'il peut détecter sans deviner
un identifiant ou un secret externe. Une étape sans objet dans l'environnement
courant (pas de devcontainer, Claude Desktop non installé, aucun client MCP
détecté) est signalée comme telle, jamais silencieuse : l'opérateur retombe
alors sur la procédure documentée correspondante.

Chaque étape est idempotente : relancer `okf-hub setup` après un premier
passage réussi ne fait que confirmer l'état déjà en place.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import bootstrap, confidentialite
from .config import HubConfig

GIT_IDENTITY_ENV = Path(".devcontainer/git-identity.env")
DEPLOY_KEYS_SCRIPT = Path(".devcontainer/deploy-keys.sh")

_STATUS_MARK = {"ok": "✓", "skip": "○", "fail": "✗"}

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


@dataclass(frozen=True)
class StepResult:
    name: str
    status: str  # "ok" | "skip" | "fail"
    detail: str

    def render(self) -> str:
        return f"{_STATUS_MARK[self.status]} {self.name} — {self.detail}"


# --- 1. Identité git (§ README « Identité git ») ------------------------------


def ensure_git_identity(
    hub_root: Path,
    *,
    interactive: bool,
    ask: Callable[[str], str] = input,
    runner: Runner = subprocess.run,
) -> StepResult:
    """Configure `user.name`/`user.email` globalement s'ils manquent encore.

    Un commit poussé sous une adresse qui n'existe pas n'est rattaché à aucun
    compte GitHub (README « Identité git »). Trois sources, dans l'ordre :
    l'identité globale déjà configurée, `.devcontainer/git-identity.env`
    laissé par une session précédente (rebuild), ou une saisie interactive.
    """
    name = _git_config_get("user.name", runner=runner)
    email = _git_config_get("user.email", runner=runner)
    if name and email:
        return StepResult("identité git", "ok", f"déjà configurée : {name} <{email}>")

    env_path = hub_root / GIT_IDENTITY_ENV
    if env_path.is_file():
        depuis_env = _read_identity_env(env_path)
        if depuis_env is not None:
            name, email = depuis_env
            _git_config_set(runner, "user.name", name)
            _git_config_set(runner, "user.email", email)
            return StepResult("identité git", "ok", f"appliquée depuis {GIT_IDENTITY_ENV} : {name} <{email}>")

    if not interactive:
        return StepResult(
            "identité git", "skip",
            f"non interactif et aucune identité connue — voir README « Identité git » "
            f"ou créer {GIT_IDENTITY_ENV}",
        )

    name = ask("Nom pour les commits git (ex. « Prénom NOM ») : ").strip()
    email = ask(
        "Adresse noreply GitHub (Settings > Emails, ex. "
        "<id>+<login>@users.noreply.github.com) : "
    ).strip()
    if not name or not email:
        return StepResult("identité git", "skip", "saisie vide — voir README « Identité git »")

    _git_config_set(runner, "user.name", name)
    _git_config_set(runner, "user.email", email)
    if (hub_root / ".devcontainer").is_dir() and not env_path.is_file():
        env_path.write_text(
            f'OKF_GIT_NAME="{name}"\nOKF_GIT_EMAIL="{email}"\n', encoding="utf-8"
        )
    return StepResult("identité git", "ok", f"{name} <{email}>")


def _git_config_get(key: str, *, runner: Runner) -> str:
    result = runner(
        ["git", "config", "--global", "--get", key],
        capture_output=True, text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def _git_config_set(runner: Runner, key: str, value: str) -> None:
    runner(["git", "config", "--global", key, value], capture_output=True, text=True, check=True)


def _read_identity_env(path: Path) -> tuple[str, str] | None:
    valeurs: dict[str, str] = {}
    for ligne in path.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, _, brut = ligne.partition("=")
        valeurs[cle.strip()] = brut.strip().strip('"').strip("'")
    name, email = valeurs.get("OKF_GIT_NAME"), valeurs.get("OKF_GIT_EMAIL")
    if name and email:
        return name, email
    return None


# --- 2. Clé(s) SSH de dépôt (§ README « Pousser depuis le devcontainer ») -----


def run_ssh_keys(hub_root: Path, *, runner: Runner = subprocess.run) -> StepResult:
    """Délègue à `.devcontainer/deploy-keys.sh`, déjà idempotent.

    N'existe que dans un devcontainer (§ 4.3) : c'est le seul contexte où le
    dépôt cible documente un besoin de clé SSH dédiée. Réutilisé tel quel
    plutôt que réimplémenté, pour ne garder qu'un seul endroit qui raisonne
    sur les deploy keys (piste « automatisation des deploy keys », instance
    sœur `deploy-keys-github-app`, traite l'enregistrement automatique auprès
    de GitHub — hors périmètre ici).
    """
    script = hub_root / DEPLOY_KEYS_SCRIPT
    if not script.is_file():
        return StepResult(
            "clé(s) SSH", "skip",
            f"{DEPLOY_KEYS_SCRIPT} absent — pas de devcontainer détecté, rien à générer ici",
        )
    try:
        result = runner(
            ["bash", str(script)], cwd=str(hub_root),
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return StepResult("clé(s) SSH", "fail", f"{script} : {exc}")

    sortie = ((result.stdout or "") + (result.stderr or "")).strip()
    extrait = sortie[-500:] if sortie else "aucune sortie"
    if result.returncode != 0:
        return StepResult("clé(s) SSH", "fail", f"code {result.returncode} — {extrait}")
    return StepResult("clé(s) SSH", "ok", extrait)


# --- 3. Détection et configuration du client MCP (§ README « Connecter un client Claude ») --


def hub_python(hub_root: Path) -> str:
    venv = hub_root / ".venv" / "bin" / "python"
    return str(venv) if venv.is_file() else sys.executable


def configure_mcp_clients(
    hub_root: Path,
    *,
    runner: Runner = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
    home: Path | None = None,
) -> list[StepResult]:
    resultats: list[StepResult] = []
    python = hub_python(hub_root)

    claude_bin = which("claude")
    if claude_bin is None:
        resultats.append(
            StepResult(
                "client MCP — Claude Code", "skip",
                "commande `claude` introuvable dans PATH — voir README « Claude Code », "
                "ou « Hub dans un devcontainer » si le client tourne hors de ce conteneur",
            )
        )
    else:
        resultats.append(_register_claude_code(claude_bin, hub_root, python, runner=runner))

    home = home or Path.home()
    chemin = _claude_desktop_config_path(home)
    if not chemin.is_file():
        resultats.append(
            StepResult(
                "client MCP — Claude Desktop", "skip",
                f"config introuvable ({chemin}) — Claude Desktop non détecté sur cette machine",
            )
        )
    else:
        try:
            _write_claude_desktop_entry(chemin, python, hub_root)
        except (OSError, ValueError) as exc:
            resultats.append(StepResult("client MCP — Claude Desktop", "fail", str(exc)))
        else:
            resultats.append(StepResult("client MCP — Claude Desktop", "ok", f"{chemin} mis à jour"))

    return resultats


def _register_claude_code(claude_bin: str, hub_root: Path, python: str, *, runner: Runner) -> StepResult:
    args = ["-m", "okf_hub", "--hub-root", str(hub_root)]
    try:
        proc = runner(
            [claude_bin, "mcp", "add", "okf-hub", "--", python, *args],
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return StepResult("client MCP — Claude Code", "fail", str(exc))

    sortie = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode == 0:
        return StepResult("client MCP — Claude Code", "ok", sortie or "enregistré (claude mcp add)")
    if "already exists" in sortie.lower() or "existe déjà" in sortie.lower():
        return _verifier_entree_claude_code(claude_bin, python, args, runner=runner)
    return StepResult("client MCP — Claude Code", "fail", sortie or f"code {proc.returncode}")


def _verifier_entree_claude_code(
    claude_bin: str, python: str, args: list[str], *, runner: Runner
) -> StepResult:
    """`claude mcp add` ne remplace pas une entrée : après un déplacement du clone,
    Claude Code lance toujours l'ancienne commande. On relit donc ce qu'il a.

    Seule une entrée lue et différente est un échec. `claude mcp get` n'a pas de
    sortie structurée : illisible, en échec, ou décrivant une instance HTTP, elle
    laisse l'entrée non vérifiée, ce qui n'est pas une erreur d'installation.
    """
    nom = "client MCP — Claude Code"
    try:
        proc = runner(
            [claude_bin, "mcp", "get", "okf-hub"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        sortie = (proc.stdout or "") if proc.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        sortie = ""
    lus = dict(re.findall(r"^\s*(Command|Args):[ \t]*(.*?)\s*$", sortie, re.MULTILINE))
    if lus.keys() != {"Command", "Args"}:
        return StepResult(
            nom, "skip",
            "déjà enregistré, commande non vérifiée — la comparer à "
            f"« {shlex.join([python, *args])} » avec `claude mcp get okf-hub`",
        )
    if (lus["Command"], lus["Args"]) == (python, " ".join(args)):
        return StepResult(nom, "ok", "déjà enregistré")
    return StepResult(
        nom, "fail",
        f"déjà enregistré avec une autre commande : {lus['Command']} {lus['Args']} — "
        "`claude mcp remove okf-hub`, puis relancer `okf-hub setup`",
    )


def _claude_desktop_config_path(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else home / "AppData" / "Roaming"
        return base / "Claude" / "claude_desktop_config.json"
    return home / ".config" / "Claude" / "claude_desktop_config.json"


def _write_claude_desktop_entry(path: Path, python: str, hub_root: Path) -> None:
    brut = path.read_text(encoding="utf-8") if path.stat().st_size else ""
    charge = json.loads(brut) if brut.strip() else {}
    if not isinstance(charge, dict):
        raise ValueError(f"{path} : la racine doit être un objet JSON")
    serveurs = charge.setdefault("mcpServers", {})
    if not isinstance(serveurs, dict):
        raise ValueError(f"{path} : « mcpServers » doit être un objet JSON")
    serveurs["okf-hub"] = {
        "command": python,
        "args": ["-m", "okf_hub", "--hub-root", str(hub_root)],
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    # La config peut porter des jetons : jamais plus lisible que l'original, même le temporaire.
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as flux:
        flux.write(json.dumps(charge, indent=2, ensure_ascii=False) + "\n")
    tmp.chmod(path.stat().st_mode & 0o777)
    tmp.replace(path)


# --- 4. Bootstrap des bases livrées (README « Elles s'installent au premier lancement ») --


def bootstrap_bases(hub_root: Path) -> StepResult:
    try:
        config = HubConfig.load(hub_root)
    except (OSError, ValueError) as exc:
        return StepResult("bases livrées", "fail", f"configuration invalide : {exc}")

    if not config.bootstrap_bundles:
        return StepResult(
            "bases livrées", "skip",
            "bootstrap-bundles: false dans hub-config.yaml — opérateur maîtrise bases/ lui-même",
        )

    installees = bootstrap.deploy_missing(config)
    if installees:
        return StepResult("bases livrées", "ok", f"installées : {', '.join(installees)}")
    return StepResult("bases livrées", "ok", "déjà toutes installées")


# --- 5. Hooks de confidentialité (spec rév. 4.4) -------------------------------


def activate_hooks(hub_root: Path, *, runner: Runner = subprocess.run) -> StepResult:
    """`core.hooksPath` vers `.githooks/` pour le hub et ses bases publiques.

    Les hooks refusent un commit ou une poussée qui publierait un terme privé.
    Ils ne valent que là où ils sont activés, et un clone ne les active pas de
    lui-même : d'où cette étape, idempotente.

    Le chemin est relatif à chaque dépôt (git le résout depuis la racine de
    son arbre de travail). Absolu, il ne vaut que là où `setup` a tourné :
    posé dans un devcontainer, `/workspaces/<hub>/.githooks` n'existe pas sur
    l'hôte qui partage le clone, et git y saute alors les hooks sans rien dire.
    """
    nom = "hooks de confidentialité"
    hooks = hub_root / ".githooks"
    if not hooks.is_dir():
        return StepResult(nom, "skip", ".githooks/ absent de ce hub")
    try:
        config = HubConfig.load(hub_root)
    except (OSError, ValueError) as exc:
        return StepResult(nom, "fail", f"configuration invalide : {exc}")
    publiques = [
        config.bases_dir / n for n in sorted(confidentialite.bases_publiques(config))
        if (config.bases_dir / n / ".git").exists()
    ]
    try:
        for depot in [hub_root, *publiques]:
            runner(
                ["git", "-C", str(depot), "config", "core.hooksPath",
                 os.path.relpath(hooks, depot)],
                check=True, capture_output=True,
            )
    except (OSError, subprocess.CalledProcessError) as exc:
        return StepResult(nom, "fail", f"git config impossible : {exc}")
    detail = ", ".join(p.name for p in publiques) or "aucune base publique installée"
    return StepResult(nom, "ok", f"actifs sur le hub et : {detail}")


# --- Orchestration -------------------------------------------------------------


def run_setup(
    hub_root: Path,
    *,
    interactive: bool = True,
    ask: Callable[[str], str] = input,
    runner: Runner = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
    home: Path | None = None,
    out: Callable[[str], None] = print,
) -> int:
    """Enchaîne les cinq étapes et affiche un rapport. Code de sortie non nul
    si au moins une étape a échoué (`fail`) — une étape `skip` n'est pas un
    échec, c'est un repli documenté."""
    etapes: list[StepResult] = []

    etapes.append(ensure_git_identity(hub_root, interactive=interactive, ask=ask, runner=runner))
    etapes.append(run_ssh_keys(hub_root, runner=runner))
    etapes.extend(configure_mcp_clients(hub_root, runner=runner, which=which, home=home))
    etapes.append(bootstrap_bases(hub_root))
    etapes.append(activate_hooks(hub_root, runner=runner))

    out("Installation okf-hub — rapport :")
    for etape in etapes:
        out(f"  {etape.render()}")

    echecs = [e for e in etapes if e.status == "fail"]
    if echecs:
        out(
            f"\n{len(echecs)} étape(s) en échec — voir le détail ci-dessus et le "
            "README pour la procédure manuelle correspondante."
        )
        return 1

    sautees = [e for e in etapes if e.status == "skip"]
    if sautees:
        out(f"\n{len(sautees)} étape(s) sans objet ici — voir le README pour la suite si besoin.")
    else:
        out("\nInstallation complète.")
    return 0
