"""Catalogue des bases connues (`bundles/upstreams.yaml`, format étendu).

Avant ce module, `upstreams.yaml` ne servait qu'à une chose : dire à
`bootstrap.deploy_missing` qu'une base *livrée avec le hub* (présente dans
`bundles/<nom>/`) devait être clonée depuis un dépôt canonique plutôt que
semée. Une seule entrée y a jamais figuré (`okf-hub-feedback`), tapée à la
main, sans nom lisible ni description ni tag : rien n'aidait à *découvrir* une
base au-delà de celles dont on connaît déjà l'URL git exacte.

Ce module étend le même fichier en un vrai catalogue, sans changer son usage
existant : une valeur simple (chaîne) reste une URL nue, exactement comme
avant. Une valeur objet ajoute des métadonnées de découverte
(`title`, `description`, `tags`). `bootstrap.upstreams()` continue de
retourner `{nom: url}` en déléguant son analyse ici — le comportement de
`bootstrap.deploy_missing` est inchangé.

**Ce que ce module n'est pas.** Il ne remplace ni n'étend l'invariant du
produit (spec § 4.2, README « Importer une base ») : « importer une base =
`git clone <url> bases/<nom>` + rescan, aucune autre étape ». `import_entry`
exécute exactement ce clone ; choisir un nom dans `catalog list` remplace
seulement le besoin de connaître ou taper l'URL exacte, rien de plus.

**Le retrait d'une base** n'était, avant ce module, qu'un paragraphe de prose
dans `okf-hub-guide` (§5 : « supprimer le répertoire, puis laisser la
découverte constater »), jamais outillé. `retire` ajoute trois garde-fous
avant cette même suppression — propositions en attente, travail non commité,
confirmation best-effort que le dépôt a été poussé — sans inventer de nouveau mécanisme.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import hublog
from .config import HubConfig
from .locking import LOCK_FILENAME
from .manifest import DESCRIPTION_MAX, NAME_PATTERN, TITLE_MAX
from .textutil import YAML_ILLISIBLE

CATALOG_RELATIVE_PATH = ("bundles", "upstreams.yaml")

GIT_TIMEOUT_S = 60


class CatalogError(Exception):
    """Une opération de catalogue est refusée — jamais une exception interne."""


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    url: str
    title: str | None = None
    description: str | None = None
    tags: tuple[str, ...] = ()


@dataclass
class RetireReport:
    removed: bool
    blocked_reasons: list[str] = field(default_factory=list)


def path(hub_root: Path) -> Path:
    p = hub_root
    for part in CATALOG_RELATIVE_PATH:
        p = p / part
    return p


def load(hub_root: Path) -> dict[str, CatalogEntry]:
    """Catalogue connu, tolérant aux entrées invalides (avertissement, jamais
    bloquant — même philosophie que la découverte de bundles, § 3.3).

    Une valeur chaîne est une URL nue (format historique, préservé à
    l'identique pour la compatibilité de `bootstrap.upstreams`). Une valeur
    objet ajoute `url` (requis) et `title`/`description`/`tags` (optionnels).
    """
    chemin = path(hub_root)
    if not chemin.is_file():
        return {}
    try:
        charge = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    except (OSError, *YAML_ILLISIBLE) as exc:
        hublog.warning(f"{chemin} illisible, catalogue ignoré : {exc}")
        return {}
    if not isinstance(charge, dict):
        return {}

    entries: dict[str, CatalogEntry] = {}
    for nom_brut, valeur in charge.items():
        nom = str(nom_brut)
        if isinstance(valeur, str):
            if valeur.strip():
                entries[nom] = CatalogEntry(name=nom, url=valeur)
            continue
        if isinstance(valeur, dict):
            url = valeur.get("url")
            if not isinstance(url, str) or not url.strip():
                hublog.warning(f"catalogue : entrée '{nom}' sans url valide, ignorée")
                continue
            title = valeur.get("title")
            description = valeur.get("description")
            tags_raw = valeur.get("tags")
            tags = (
                tuple(str(t) for t in tags_raw)
                if isinstance(tags_raw, list)
                else ()
            )
            entries[nom] = CatalogEntry(
                name=nom,
                url=url,
                title=str(title) if isinstance(title, str) else None,
                description=str(description) if isinstance(description, str) else None,
                tags=tags,
            )
            continue
        hublog.warning(f"catalogue : entrée '{nom}' de forme inattendue, ignorée")
    return entries


def _read_raw(chemin: Path) -> dict:
    if not chemin.is_file():
        return {}
    charge = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    return charge if isinstance(charge, dict) else {}


def add(
    hub_root: Path,
    name: str,
    url: str,
    *,
    title: str | None = None,
    description: str | None = None,
    tags: tuple[str, ...] = (),
    overwrite: bool = False,
) -> None:
    """Ajoute (ou remplace, avec `overwrite`) une entrée du catalogue.

    Sérialisation exclusivement via `yaml.safe_dump` (§ 1.7 de la spec) :
    jamais de templating de chaînes, même pour un fichier local non exposé aux
    sessions MCP.
    """
    if not NAME_PATTERN.match(name):
        raise CatalogError(f"nom invalide '{name}' : attendu {NAME_PATTERN.pattern}")
    if not url.strip() or "\n" in url or "\r" in url:
        raise CatalogError("url requise, non vide, sans retour à la ligne")
    if title is not None:
        if "\n" in title or "\r" in title:
            raise CatalogError("title : sans retour à la ligne")
        if len(title) > TITLE_MAX:
            raise CatalogError(f"title : {TITLE_MAX} caractères maximum")
    if description is not None and len(description) > DESCRIPTION_MAX:
        raise CatalogError(f"description : {DESCRIPTION_MAX} caractères maximum")

    chemin = path(hub_root)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    brut = _read_raw(chemin)

    if name in brut and not overwrite:
        raise CatalogError(
            f"'{name}' existe déjà dans le catalogue (--overwrite pour remplacer)"
        )

    if title is None and description is None and not tags:
        brut[name] = url
    else:
        entree: dict = {"url": url}
        if title is not None:
            entree["title"] = title
        if description is not None:
            entree["description"] = description
        if tags:
            entree["tags"] = list(tags)
        brut[name] = entree

    chemin.write_text(
        yaml.safe_dump(brut, sort_keys=True, allow_unicode=True), encoding="utf-8"
    )


def remove(hub_root: Path, name: str) -> bool:
    """Oublie une entrée du catalogue. Ne touche jamais à `bases/` — c'est le
    rôle distinct de `retire`."""
    chemin = path(hub_root)
    brut = _read_raw(chemin)
    if name not in brut:
        return False
    del brut[name]
    chemin.write_text(
        yaml.safe_dump(brut, sort_keys=True, allow_unicode=True), encoding="utf-8"
    )
    return True


def import_entry(
    config: HubConfig, entries: dict[str, CatalogEntry], name: str
) -> Path:
    """`git clone <url> bases/<nom>` — exactement l'invariant du produit
    (spec § 4.2.3), rien de plus. Choisir `name` dans le catalogue remplace le
    besoin de connaître ou taper l'URL exacte."""
    entree = entries.get(name)
    if entree is None:
        raise CatalogError(f"'{name}' inconnu du catalogue")
    cible = config.bases_dir / name
    if cible.exists():
        raise CatalogError(f"'{cible}' existe déjà")
    config.bases_dir.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            ["git", "clone", "--quiet", "--", entree.url, str(cible)],
            capture_output=True,
            check=True,
            timeout=GIT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        # git tué par SIGKILL ne nettoie pas : la base partielle bloquerait la relance.
        shutil.rmtree(cible, ignore_errors=True)
        raise CatalogError(
            f"clone de '{name}' interrompu : délai de {GIT_TIMEOUT_S} s dépassé"
        ) from exc
    return cible


# --- retrait --------------------------------------------------------------


def _pending_proposals(base_root: Path) -> list[Path]:
    pending = base_root / "proposals" / "pending"
    if not pending.is_dir():
        return []
    return sorted(p for p in pending.iterdir() if p.is_file() and p.suffix == ".md")


class _GitIllisible(Exception):
    """git n'a pas répondu : l'état du dépôt n'est pas connu, donc pas « rien à perdre »."""


def _git(base_root: Path, *args: str) -> str | None:
    """Sortie d'une commande git de lecture, `None` si elle échoue."""
    try:
        result = subprocess.run(
            # `--no-optional-locks` : un `git status` n'écrit pas l'index d'une
            # base où une autre instance travaille peut-être.
            ["git", "--no-optional-locks", "-C", str(base_root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _git_sur(base_root: Path, *args: str) -> str:
    """Comme `_git`, pour une commande dont l'échec ne doit pas passer pour un vide."""
    sortie = _git(base_root, *args)
    if sortie is None:
        raise _GitIllisible(f"`git {args[0]}` a échoué")
    return sortie


def _push_status(base_root: Path) -> tuple[str, int]:
    """État de synchronisation avec l'amont, **sans aucun accès réseau** (pas de
    `git fetch`) : uniquement ce que ce dépôt sait déjà localement.

    - `"aucun-remote"` : dépôt purement local, rien à pousser nulle part —
      aucun avertissement pertinent.
    - `"sans-suivi"` : un remote existe mais aucune branche amont n'est
      configurée (`@{u}` indéfini) — impossible de confirmer un push.
    - `"en-avance"` (avec le compte) : des commits locaux ne sont pas sur
      l'amont suivi.
    - `"a-jour"` : rien de local en avance sur l'amont suivi.

    Lève `_GitIllisible` si les remotes ne peuvent pas être lus.
    """
    if not _git_sur(base_root, "remote").strip():
        return ("aucun-remote", 0)
    amont = _git(base_root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if amont is None:
        return ("sans-suivi", 0)
    compte = _git(base_root, "rev-list", "--count", f"{amont.strip()}..HEAD")
    if compte is None:
        return ("sans-suivi", 0)
    n = int(compte)
    return ("en-avance", n) if n > 0 else ("a-jour", 0)


def _travail_local(base_root: Path) -> list[str]:
    """Ce que la suppression du répertoire ferait perdre, en raisons de refus.

    Un état que git ne sait pas rendre est lui-même une raison : le prendre pour
    « rien à perdre » causerait la perte que ce contrôle empêche. Les fichiers
    ignorés par git ne comptent pas.
    """
    # Sans `.git`, `git -C` remonterait au dépôt englobant — le clone du hub —
    # et répondrait pour lui.
    if not (base_root / ".git").exists():
        return ["ce n'est pas un dépôt git : rien de son contenu n'est commité"]

    raisons: list[str] = []
    try:
        # Les propositions en attente ont leur propre raison, quel que soit leur
        # état git : elles ne se comptent pas deux fois.
        modifies = _git_sur(
            base_root, "status", "--porcelain", "--untracked-files=all", "--no-renames",
            "--", ".", ":(exclude)proposals/pending/*.md", f":(exclude){LOCK_FILENAME}",
        ).splitlines()
        if modifies:
            raisons.append(f"{len(modifies)} fichier(s) modifié(s) ou ajouté(s), non commité(s)")
        remises = _git_sur(base_root, "stash", "list").splitlines()
        if remises:
            raisons.append(f"{len(remises)} remise(s) de côté (`git stash`)")

        statut, n = _push_status(base_root)
        if statut == "en-avance":
            raisons.append(f"{n} commit(s) local(aux) non poussé(s) vers l'amont suivi")
        elif statut == "sans-suivi":
            raisons.append(
                "un remote est configuré mais aucune branche amont n'est suivie — "
                "impossible de confirmer que le dépôt a été poussé"
            )
        if statut in ("en-avance", "a-jour"):
            # Exclure HEAD : ses commits sont déjà comptés ci-dessus.
            ailleurs = int(_git_sur(
                base_root, "rev-list", "--count", "--branches", "--not", "--remotes", "HEAD"
            ))
            if ailleurs:
                raisons.append(
                    f"{ailleurs} commit(s) d'autres branches locales, sur aucun remote"
                )
    except _GitIllisible as exc:
        raisons.append(f"état git impossible à vérifier ({exc})")
    return raisons


def retire(config: HubConfig, name: str, *, force: bool = False) -> RetireReport:
    """Cycle de retrait explicite d'une base déployée.

    Avant cette fonction, retirer une base n'était qu'une suppression manuelle
    de répertoire (documentée en prose dans `okf-hub-guide` § 5, jamais
    outillée). Trois garde-fous, jamais bloquants avec `force=True` :

    - aucune proposition ne doit dormir dans `proposals/pending/` — la revue
      passe avant le retrait ;
    - aucun travail non commité : fichier modifié ou non suivi, `git stash`, ou
      répertoire qui n'est pas un dépôt ;
    - si le dépôt a un remote configuré, tout commit de ses branches locales doit
      y être (vérification **locale uniquement**, aucun nouvel accès réseau — les
      commits d'un dépôt purement local ne sont jamais concernés).

    Si git ne peut pas répondre, le retrait est refusé : l'absence de réponse
    n'est pas une absence de travail.

    La suppression elle-même reste ce qu'elle a toujours été : le répertoire du
    bundle sous `bases/`. Rien n'est perdu tant que le dépôt existe ailleurs.
    """
    # "", ".", ".." ou un chemin viseraient autre chose qu'une base, que rmtree
    # effacerait ; un nom en « . » n'est jamais une base (§ 4.2), et `.copies`
    # porte celles d'une réplique.
    if not name or name.startswith(".") or Path(name).name != name:
        raise CatalogError(f"nom de base invalide '{name}'")
    cible = config.bases_dir / name
    if not cible.is_dir():
        raise CatalogError(f"'{name}' n'est pas déployée dans {config.bases_dir}")

    raisons: list[str] = []

    pendantes = _pending_proposals(cible)
    if pendantes:
        raisons.append(
            f"{len(pendantes)} proposition(s) en attente dans proposals/pending/ — "
            f"la revue passe avant le retrait"
        )

    raisons += _travail_local(cible)

    if raisons and not force:
        return RetireReport(removed=False, blocked_reasons=raisons)

    shutil.rmtree(cible)
    return RetireReport(removed=True, blocked_reasons=raisons)
