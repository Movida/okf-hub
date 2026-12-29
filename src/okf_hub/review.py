"""Moteur du rôle gestionnaire (§ 6.2, § 7) — support déterministe de la skill kb-review.

Ce module porte tout ce qui doit être *mécaniquement* correct dans une revue :
acquisition du verrou à la bonne granularité, mise à jour du frontmatter,
déplacement des propositions, message de commit et trailers d'audit. La session
Claude apporte le jugement (pertinence, golden rules, regroupement) ; elle ne
reproduit jamais le protocole de verrouillage à la main — c'est le genre de
consigne qui échoue silencieusement (§ 7).

Usage :
    python -m okf_hub.review context   <base>
    python -m okf_hub.review inventory <base> [--full]
    python -m okf_hub.review reconcile <base> [--apply]
    python -m okf_hub.review resolve   <base> --plan <plan.json>... [--dry-run | --checks]
    python -m okf_hub.review verify    <base> --plan <plan.json>... [--each] [--keep]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import agent, gitops, hublog
from .config import LOCAL_CONFIG_FILENAME, SCOPE_SHARED, HubConfig
from .errors import INVALID_INPUT, NOT_FOUND, ToolError
from .frontmatter import merge_frontmatter
from .governance import DRAFT, status_of_text
from .locking import base_lock, ensure_git_exclude
from .mdutil import PREAMBLE_LABEL, extract_section, parse_document, parse_headings
from .registry import ACCEPTED_SUBDIR, PENDING_SUBDIR, REJECTED_SUBDIR, Base, Registry

RESOLUTIONS = ("accepted", "rejected")
#: Pourquoi une proposition est rejetée (§ 6.2, rév. 4.12), écrit dans son
#: `rejection-code`. Liste fermée : un outil de l'opérateur la lit sans lire le
#: motif, qui peut citer la proposition. En ajouter un code change la spec.
REJECTION_CODES = {
    "doublon": "déjà dans la base, ou dans une autre proposition",
    "sans-source": "aucune source vérifiable",
    "sans-parade": "un problème décrit sans ce qui le règle ou l'évite, là où la base le demande",
    "secret": "porte un secret ou une donnée confidentielle, que le motif ne recopie pas",
    "hors-perimetre": "la gouvernance de la base ne couvre pas ce sujet",
    "inexact": "faux, ou périmé",
    "autre": "aucun des précédents : le motif dit lequel",
}
REJECTION_REASON_MAX = 500
SUMMARY_MAX = 60


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- inventaire ---------------------------------------------------------------


@dataclass
class Proposal:
    id: str
    path: Path
    frontmatter: dict
    body: str
    tracked: bool
    """Présente dans le tree de HEAD — donc couverte par un commit de soumission."""

    @property
    def submitted_at(self) -> str:
        return str(self.frontmatter.get("submitted-at") or "")

    @property
    def submitted_by(self) -> str:
        return str(self.frontmatter.get("submitted-by") or "")

    @property
    def trailers_identite(self) -> list[tuple[str, str]]:
        """Qui l'a déposée : la valeur déclarée, puis l'identité vérifiée si elle
        en porte une (§ 6.2)."""
        trailers = [("Submitted-By", _one_line(self.submitted_by))]
        if self.frontmatter.get("authenticated-by"):
            trailers.append(("Authenticated-By", _one_line(self.frontmatter["authenticated-by"])))
        return trailers

    @property
    def concerns(self) -> str:
        return str(self.frontmatter.get("concerns") or "")

    @property
    def malformed(self) -> bool:
        """Frontmatter absent, ou dépourvu des champs indispensables à l'audit."""
        return not (self.frontmatter.get("id") and self.frontmatter.get("submitted-by"))


def _dans_head(base: Base, sous_dossier: str) -> set[str]:
    """Chemins d'un répertoire de propositions présents dans le tree de HEAD.

    On interroge HEAD plutôt que l'index : c'est HEAD qui porte l'invariant
    d'audit (§ 6.2), et un index partagé peut être désynchronisé par n'importe
    quel outil git tiers agissant sur le dépôt.
    """
    if not gitops.has_head(base.root):
        return set()
    out = gitops.git_output(base.root, ["ls-tree", "-r", "-z", "HEAD", "--name-only", "--", sous_dossier])
    # `-z` : sans lui, git échappe un nom accentué, qui ne se retrouverait pas.
    return {chemin for chemin in out.split("\0") if chemin}


def load_pending(base: Base) -> list[Proposal]:
    """Propositions en attente, triées par date de soumission (§ 7.1.3)."""
    suivis = _dans_head(base, PENDING_SUBDIR)
    out: list[Proposal] = []
    for path in base.pending_files():
        rel = path.relative_to(base.root).as_posix()
        try:
            doc = parse_document(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            hublog.warning(f"proposition illisible {rel} : {exc}")
            continue
        fm = doc.frontmatter or {}
        out.append(
            Proposal(
                id=str(fm.get("id") or path.stem),
                path=path,
                frontmatter=fm,
                body=doc.body.strip(),
                tracked=rel in suivis,
            )
        )
    out.sort(key=lambda p: (p.submitted_at, p.id))
    return out


# --- étape 0 : réconciliation (§ 7.1.0) ---------------------------------------


@dataclass
class ReconcileReport:
    recovered: list[str] = field(default_factory=list)
    malformed: list[str] = field(default_factory=list)
    already_tracked: int = 0
    applied: bool = False


def reconcile(base: Base, apply: bool) -> ReconcileReport:
    """Rattrape la fenêtre de crash du § 5.5.

    Un crash entre le `rename()` et le commit laisse un fichier de proposition
    valide mais absent de l'histoire git. Le commit de récupération tient alors
    lieu de commit de soumission et restaure l'invariant d'audit (§ 6.2).
    """
    report = ReconcileReport(applied=apply)
    pending = load_pending(base)
    a_commiter: list[Proposal] = []

    for prop in pending:
        if prop.tracked:
            report.already_tracked += 1
            continue
        if prop.malformed:
            # Signalé à l'humain, jamais commité : on ne fabrique pas une
            # identité de contributeur pour un fichier qu'on ne comprend pas.
            report.malformed.append(prop.path.name)
            continue
        a_commiter.append(prop)

    if not apply:
        report.recovered = [p.id for p in a_commiter]
        return report

    for prop in a_commiter:
        with base_lock(base.root):
            ensure_git_exclude(base.root)
            subject = (
                f"proposal: {prop.id} ({prop.frontmatter.get('type', 'observation')}) — "
                f"{prop.concerns[:SUMMARY_MAX].rstrip()} (recovered)"
            )
            message = gitops.build_message(subject, prop.trailers_identite)
            gitops.commit_paths(base.root, [prop.path], message)
        report.recovered.append(prop.id)
        hublog.info(f"proposition récupérée : {prop.id}")

    return report


def _one_line(value: str) -> str:
    """Défense en profondeur : le frontmatter d'un fichier déposé à la main
    peut contenir un retour à la ligne que kb_propose aurait refusé (§ 5.5)."""
    return " ".join(str(value).split())


# --- résolution (§ 6.2) -------------------------------------------------------


@dataclass
class Resolution:
    id: str
    resolution: str
    integrated_into: list[str] = field(default_factory=list)
    code: str = ""
    reason: str = ""


@dataclass
class Edit:
    path: str
    """Chemin relatif à corpus-dir."""
    content: str | None = None
    append: str | None = None
    section: str | None = None
    """Avec `content` : remplace cette section au lieu du fichier entier.
    `(préambule)` vise le texte entre le frontmatter et le premier heading."""
    frontmatter: dict = field(default_factory=dict)
    """Champs à fusionner dans le frontmatter (fraîcheur, § 7.1.7)."""


@dataclass
class Plan:
    summary: str
    reviewed_by: str
    resolutions: list[Resolution]
    edits: list[Edit]


def parse_plan(raw: dict) -> Plan:
    if not isinstance(raw, dict):
        raise ToolError(INVALID_INPUT, "le plan doit être un objet JSON")

    summary = _require(raw, "summary", str)
    reviewed_by = _require(raw, "reviewed_by", str)
    for label, value in (("summary", summary), ("reviewed_by", reviewed_by)):
        if "\n" in value or "\r" in value:
            raise ToolError(INVALID_INPUT, f"{label} ne doit pas contenir de retour à la ligne")

    raw_res = raw.get("resolutions")
    if not isinstance(raw_res, list) or not raw_res:
        raise ToolError(INVALID_INPUT, "resolutions doit être une liste non vide")

    resolutions: list[Resolution] = []
    for i, item in enumerate(raw_res):
        if not isinstance(item, dict):
            raise ToolError(INVALID_INPUT, f"resolutions[{i}] doit être un objet")
        rid = _require(item, "id", str, f"resolutions[{i}].")
        kind = _require(item, "resolution", str, f"resolutions[{i}].")
        if kind not in RESOLUTIONS:
            raise ToolError(
                INVALID_INPUT,
                f"resolutions[{i}].resolution doit valoir {' ou '.join(RESOLUTIONS)}",
            )
        reason = item.get("reason", "")
        if kind == "rejected" and not str(reason).strip():
            # § 6.2 : un rejet porte toujours son motif — c'est la seule trace
            # que le contributeur pourra retrouver.
            raise ToolError(INVALID_INPUT, f"resolutions[{i}] : un rejet exige un motif (reason)")
        code = item.get("code")
        if kind == "rejected" and (not isinstance(code, str) or code not in REJECTION_CODES):
            raise ToolError(
                INVALID_INPUT,
                f"resolutions[{i}] : un rejet exige un code (code), un de : "
                + " ; ".join(f"{c} ({sens})" for c, sens in REJECTION_CODES.items()),
            )
        if kind == "accepted" and code is not None:
            raise ToolError(INVALID_INPUT, f"resolutions[{i}] : code ne vaut que pour un rejet")
        if len(str(reason)) > REJECTION_REASON_MAX:
            raise ToolError(
                INVALID_INPUT, f"resolutions[{i}].reason dépasse {REJECTION_REASON_MAX} caractères"
            )
        into = item.get("integrated_into") or []
        if not isinstance(into, list) or not all(isinstance(p, str) for p in into):
            raise ToolError(INVALID_INPUT, f"resolutions[{i}].integrated_into : liste de chemins")
        resolutions.append(
            Resolution(id=rid, resolution=kind, integrated_into=into, code=code or "", reason=str(reason))
        )

    ids = [r.id for r in resolutions]
    if len(set(ids)) != len(ids):
        raise ToolError(INVALID_INPUT, "une proposition apparaît deux fois dans le plan")

    edits: list[Edit] = []
    for i, item in enumerate(raw.get("edits") or []):
        if not isinstance(item, dict):
            raise ToolError(INVALID_INPUT, f"edits[{i}] doit être un objet")
        edit = Edit(
            path=_require(item, "path", str, f"edits[{i}]."),
            content=item.get("content"),
            append=item.get("append"),
            section=item.get("section"),
            frontmatter=item.get("frontmatter") or {},
        )
        if edit.content is None and edit.append is None and not edit.frontmatter:
            raise ToolError(
                INVALID_INPUT, f"edits[{i}] : fournir content, append ou frontmatter"
            )
        if edit.content is not None and edit.append is not None:
            raise ToolError(INVALID_INPUT, f"edits[{i}] : content et append sont exclusifs")
        # `append` écrit en fin de fichier : accepter `section` l'ignorerait en silence.
        if edit.section and edit.append is not None:
            raise ToolError(INVALID_INPUT, f"edits[{i}] : section exige content, pas append")
        if not isinstance(edit.frontmatter, dict):
            raise ToolError(INVALID_INPUT, f"edits[{i}].frontmatter doit être un objet")
        edits.append(edit)

    return Plan(summary=summary, reviewed_by=reviewed_by, resolutions=resolutions, edits=edits)


def _require(data: dict, key: str, kind: type, prefix: str = ""):
    value = data.get(key)
    if not isinstance(value, kind) or (kind is str and not value.strip()):
        raise ToolError(INVALID_INPUT, f"champ requis manquant ou mal typé : {prefix}{key}")
    return value.strip() if kind is str else value


def _compose_edit(base: Base, edit: Edit, en_cours: dict[Path, str]) -> tuple[Path, str]:
    """Calcule (cible, contenu) d'une édition du corpus, **sans rien écrire**.

    Le confinement est celui de kb_read (§ 5.3). La séparation calcul/écriture
    est ce qui rend un refus atomique : la fusion de frontmatter peut refuser
    (`frontmatter.merge_frontmatter`), et un refus sur la troisième édition
    d'un plan ne doit pas laisser les deux premières sur le disque. `en_cours`
    porte les contenus déjà calculés, pour que deux éditions du même fichier
    s'enchaînent comme si la première avait été écrite.
    """
    candidate = Path(edit.path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ToolError(INVALID_INPUT, f"chemin d'édition refusé : {edit.path}")
    target = (base.corpus_dir / candidate).resolve()
    if base.corpus_dir not in target.parents:
        raise ToolError(INVALID_INPUT, f"chemin d'édition hors du corpus : {edit.path}")
    if base.is_excluded(target, is_dir=False):
        raise ToolError(INVALID_INPUT, f"chemin d'édition exclu du corpus : {edit.path}")

    if target in en_cours:
        existing = en_cours[target]
    else:
        existing = target.read_text(encoding="utf-8") if target.is_file() else ""

    if edit.content is not None and edit.section == PREAMBLE_LABEL:
        # Le chapeau d'une fiche n'est sous aucun heading : sans cette cible, le
        # corriger obligeait à réécrire tout le fichier, frontmatter compris —
        # le templating que § 1.7 interdit. Le frontmatter reste intact octet
        # pour octet ; seul ce qui le sépare du premier heading est remplacé.
        if not existing:
            raise ToolError(NOT_FOUND, f"préambule d'un document absent : {edit.path}")
        lines = existing.split("\n")
        debut = parse_document(existing).body_offset
        fin = next((h.line for h in parse_headings(existing) if h.line >= debut), len(lines))
        corps = edit.content.strip().split("\n") if edit.content.strip() else []
        tete = [""] if debut else []
        nouveau = "\n".join(
            lines[:debut] + tete + corps + ([""] if corps else []) + lines[fin:]
        )
    elif edit.content is not None and edit.section:
        match = extract_section(existing, edit.section)
        if match is None:
            raise ToolError(
                NOT_FOUND, f"section '{edit.section}' introuvable dans {edit.path}"
            )
        lines = existing.split("\n")
        fin = len(lines)
        for h in parse_headings(existing):
            if h.line > match.heading.line and h.level <= match.heading.level:
                fin = h.line
                break
        nouveau = "\n".join(
            lines[: match.heading.line] + edit.content.rstrip().split("\n") + [""] + lines[fin:]
        )
    elif edit.content is not None:
        nouveau = edit.content
    elif edit.append is not None:
        separateur = "" if not existing or existing.endswith("\n\n") else (
            "\n" if existing.endswith("\n") else "\n\n"
        )
        nouveau = existing + separateur + edit.append.rstrip() + "\n"
    else:
        nouveau = existing

    if edit.frontmatter:
        nouveau = merge_frontmatter(nouveau, edit.frontmatter)

    return target, nouveau if nouveau.endswith("\n") else nouveau + "\n"


def _destination(base: Base, prop: Proposal, res: Resolution) -> Path:
    sous_dossier = ACCEPTED_SUBDIR if res.resolution == "accepted" else REJECTED_SUBDIR
    return base.root / sous_dossier / prop.path.name


def _resolve_proposal(base: Base, prop: Proposal, res: Resolution) -> None:
    """Enrichit le frontmatter et déplace le fichier."""
    fm = dict(prop.frontmatter)
    fm["status"] = res.resolution
    fm["resolution"] = res.resolution
    fm["resolved-at"] = _now()
    if res.resolution == "accepted":
        fm["integrated-into"] = list(res.integrated_into)
        fm.pop("rejection-code", None)
        fm.pop("rejection-reason", None)
    else:
        fm["rejection-code"] = res.code
        fm["rejection-reason"] = res.reason
        fm.pop("integrated-into", None)

    block = yaml.safe_dump(
        fm, allow_unicode=True, default_flow_style=False, sort_keys=False, width=10_000
    )
    contenu = f"---\n{block}---\n\n{prop.body}\n"

    destination = _destination(base, prop, res)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(contenu, encoding="utf-8")
    prop.path.unlink()


def build_subject(plan: Plan) -> str:
    """Sujet de commit de résolution (§ 6.2)."""
    accepted = [r for r in plan.resolutions if r.resolution == "accepted"]
    n = len(plan.resolutions)
    verbe = "integrate" if accepted else "reject"
    if n == 1:
        return f"{verbe}: {plan.resolutions[0].id} — {plan.summary}"
    return f"{verbe}: {n} proposals — {plan.summary}"


def verify_plans(
    base: Base, plans: list[Plan], planifie: dict[Path, str] | None = None
) -> tuple[dict[Path, str], list[str]]:
    """Vérifie une suite de plans contre l'état de la base, **sans rien écrire**.

    Mêmes contrôles que l'exécution, dans le même ordre : propositions présentes
    dans `pending/`, confinement des chemins, sections trouvées, fusion de
    frontmatter acceptée par sa garde. Les plans s'enchaînent comme s'ils avaient
    été exécutés l'un après l'autre — une proposition résolue par le premier
    n'est plus en attente pour le second, et un fichier édité par le premier est
    vu édité par le second. C'est ce qui permet de vérifier des plans rédigés en
    cascade sur les mêmes sections. Retourne les contenus calculés et des
    avertissements (ce qui passerait mais mérite un regard).
    """
    en_attente = {p.id for p in load_pending(base)}
    planifie = {} if planifie is None else planifie
    avertissements: list[str] = []
    for n, plan in enumerate(plans, 1):
        prefixe = f"plan {n} : " if len(plans) > 1 else ""
        manquantes = [r.id for r in plan.resolutions if r.id not in en_attente]
        if manquantes:
            raise ToolError(
                NOT_FOUND,
                f"{prefixe}propositions absentes de pending/ : {', '.join(manquantes)}",
            )
        en_attente -= {r.id for r in plan.resolutions}
        edites: set[str] = set()
        for edit in plan.edits:
            existant = planifie.get((base.corpus_dir / edit.path).resolve())
            if edit.content is not None and edit.section and edit.section != PREAMBLE_LABEL:
                source = existant
                cible = base.corpus_dir / edit.path
                if source is None and cible.is_file():
                    source = cible.read_text(encoding="utf-8")
                trouve = extract_section(source or "", edit.section)
                if trouve is not None and trouve.duplicates:
                    avertissements.append(
                        f"{prefixe}{edit.path} : {trouve.duplicates + 1} sections "
                        f"« {edit.section} » — seule la première (ligne "
                        f"{trouve.heading.line + 1}) sera remplacée"
                    )
            cible, contenu = _compose_edit(base, edit, planifie)
            if not cible.is_file() and cible not in planifie:
                avertissements.append(f"{prefixe}{edit.path} : document créé")
            planifie[cible] = contenu
            edites.add(edit.path)
        for res in plan.resolutions:
            for chemin in res.integrated_into:
                if chemin not in edites:
                    avertissements.append(
                        f"{prefixe}{res.id} : integrated_into cite {chemin}, "
                        "qu'aucune édition du plan ne touche"
                    )
    return planifie, avertissements


def apply_plan(base: Base, plan: Plan) -> str:
    """Exécute une résolution complète sous UNE seule acquisition du verrou.

    Granularité imposée § 4.4.b.3 : éditions du corpus, déplacements et commit
    dans la même section critique. Une résolution par lot produit un unique
    commit portant un trailer `Proposal:` par proposition — jamais des commits
    séparés, qui laisseraient le corpus dans des états intermédiaires
    incohérents (§ 6.2).
    """
    with base_lock(base.root):
        ensure_git_exclude(base.root)

        index = {p.id: p for p in load_pending(base)}

        # Calcul d'abord, écriture ensuite : un refus de fusion de frontmatter
        # (§ 1.7, `frontmatter.merge_frontmatter`) laisse le dépôt intact,
        # quelles que soient les éditions déjà calculées avant lui. Le même
        # calcul sert au --dry-run, qui ne peut donc pas diverger de l'exécution.
        planifie, _ = verify_plans(base, [plan])

        trailers: list[tuple[str, str]] = []
        for res in plan.resolutions:
            trailers.append(("Proposal", res.id))
            trailers += index[res.id].trailers_identite
        trailers.append(("Reviewed-By", plan.reviewed_by))
        message = gitops.build_message(build_subject(plan), trailers)

        touches = list(planifie)
        for res in plan.resolutions:
            prop = index[res.id]
            touches += [prop.path, _destination(base, prop, res)]
        avant = {p: p.read_bytes() if p.is_file() else None for p in touches}
        tete = gitops.tete(base.root)
        try:
            for cible, contenu in planifie.items():
                cible.parent.mkdir(parents=True, exist_ok=True)
                cible.write_text(contenu, encoding="utf-8")
            for res in plan.resolutions:
                _resolve_proposal(base, index[res.id], res)
            # Rév. 4.10, § 4.4.e : l'auteur est le relecteur — l'humain qui a
            # confirmé, ou `agent:<id>` ; le hub reste le committer.
            return gitops.commit_paths(
                base.root, touches, message,
                author=(plan.reviewed_by, gitops.REVIEW_EMAIL),
            )
        except BaseException:
            # Sans commit, la résolution n'a pas eu lieu : le répertoire de travail
            # revient à son état d'avant, et la même commande peut être relancée.
            # Si HEAD a bougé, le commit est passé et c'est son contenu qui vaut.
            if gitops.tete(base.root) == tete:
                _restaurer(avant)
            raise


def _restaurer(avant: dict[Path, bytes | None]) -> None:
    for chemin, contenu in avant.items():
        if contenu is None:
            chemin.unlink(missing_ok=True)
        else:
            chemin.write_bytes(contenu)


# --- vérification sur copie jetable (rév. 4.3, § 7.1 étape 4 bis) -------------

#: Lignes de journal reproduites quand un contrôle échoue ; le journal entier
#: reste dans la copie, conservée en cas d'échec.
CHECK_TAIL_LINES = 40


@dataclass
class Etape:
    base: str
    fichier: Path
    plan: Plan


def _copie_jetable(registry: Registry, racine: Path) -> Registry:
    """Clone chaque base enregistrée sous `racine/bases/` et y ouvre un registre.

    Toutes les bases, pas seulement celles que les plans touchent : un contrôle
    lit souvent ses voisines par chemin relatif (`../<base>/…`), et un lien
    symbolique vers les vraies lui permettrait d'y écrire. Le clone local partage
    les objets par liens physiques : quelques secondes pour tout un hub. Il part
    de HEAD — ce qui n'est pas commité n'est pas vérifié.
    """
    bases = racine / "bases"
    bases.mkdir(parents=True)
    for base in registry.ordered():
        subprocess.run(
            ["git", "clone", "-q", str(base.root), str(bases / base.dir_name)],
            check=True, capture_output=True, text=True,
        )
    (racine / "hub-config.yaml").write_text(
        yaml.safe_dump({
            "bases-dir": "./bases", "log-file": None,
            "bootstrap-bundles": False, "sync-on-start": False,
        }),
        encoding="utf-8",
    )
    copie = Registry(HubConfig.load(racine))
    copie.scan()
    return copie


def _controler(base: Base, journaux: Path, etiquette: str) -> bool:
    """Lance les `governance.checks` de `base` dans sa copie, dans l'ordre déclaré.

    S'arrête au premier échec : une vue générée qui n'a pas pu l'être rendrait
    les contrôles suivants trompeurs.
    """
    if not base.manifest.checks:
        print(f"  {base.name} : aucun contrôle déclaré (governance.checks)")
        return True
    for k, argv in enumerate(base.manifest.checks, 1):
        commande = shlex.join(argv)
        journal = journaux / f"{etiquette}-{base.name}-{k}.log"
        print(f"  {base.name} → {commande}", flush=True)
        debut = time.monotonic()
        try:
            with journal.open("w", encoding="utf-8") as sortie:
                code = subprocess.run(
                    argv, cwd=base.root, stdout=sortie, stderr=subprocess.STDOUT
                ).returncode
        except OSError as exc:
            print(f"    ✗ lancement impossible : {exc}")
            return False
        duree = time.monotonic() - debut
        if code != 0:
            lignes = journal.read_text(encoding="utf-8", errors="replace").splitlines()
            print(f"    ✗ code {code} ({duree:.0f} s) — journal : {journal}")
            for ligne in lignes[-CHECK_TAIL_LINES:]:
                print(f"    | {ligne}")
            return False
        print(f"    ✓ ({duree:.0f} s)")
    return True


def _supprimer_copie(racine: Path) -> None:
    # Le hub tout entier est cloné : aucun lien ne sort de la copie, la
    # suppression ne peut rien atteindre au-dehors.
    shutil.rmtree(racine, ignore_errors=True)


def cmd_verify(
    registry: Registry, etapes: list[Etape], chaque: bool, garder: bool,
    workdir: Path | None,
) -> int:
    """Rejoue les plans pour de vrai sur une copie du hub, puis lance les
    contrôles que chaque base déclare. Rien n'est écrit dans les vraies bases.

    Ce que le `--dry-run` ne peut pas voir — les règles propres à une base,
    portées par ses scripts — se voit ici avant toute résolution réelle.
    """
    touchees = list(dict.fromkeys(e.base for e in etapes))
    # Approbation d'abord, avant toute copie : lancer le code d'une base est une
    # décision de l'opérateur du hub (§ 8), jamais un effet de son manifeste.
    _exiger_approbation(registry, touchees, registry.config.trusted_checks)

    if workdir is not None:
        workdir.mkdir(parents=True, exist_ok=True)
    racine = Path(tempfile.mkdtemp(prefix="okf-verify-", dir=workdir))
    print(f"Copie jetable du hub, depuis HEAD de chaque base : {racine}", flush=True)
    journaux = racine / "journaux"
    journaux.mkdir()
    # Le journal partagé du hub ne doit jamais dire « commit … dans <base> » pour
    # un commit de la copie : on y lirait une intégration qui n'a pas eu lieu.
    hublog.configure(journaux / "hub.log")
    try:
        try:
            copie = _copie_jetable(registry, racine)
            # Ce qui tourne, ce sont les manifestes de HEAD, pas ceux du
            # répertoire de travail : un manifeste modifié sans être commité ne
            # doit pas faire lancer des commandes que personne n'a vues.
            _exiger_approbation(copie, touchees, registry.config.trusted_checks)
        except BaseException:
            _supprimer_copie(racine)
            raise
        ok = _rejouer(copie, etapes, chaque, journaux)
    finally:
        hublog.configure(registry.config.log_file)

    if ok and not garder:
        _supprimer_copie(racine)
        print("Vérification réussie. Copie supprimée.")
    else:
        print(f"{'Vérification réussie' if ok else 'ÉCHEC'}. Copie conservée : {racine}")
    return 0 if ok else 1


def _exiger_approbation(registry: Registry, noms: list[str], approuvees) -> None:
    for nom in noms:
        base = registry.get(nom)
        illisible = [w for w in base.manifest.warnings if w.startswith("governance.checks")]
        if illisible:
            raise ToolError(INVALID_INPUT, f"{nom} : {illisible[0]}")
        if base.manifest.checks and nom not in approuvees:
            commandes = "\n".join(f"  {shlex.join(a)}" for a in base.manifest.checks)
            raise ToolError(
                INVALID_INPUT,
                f"la base '{nom}' déclare des contrôles que ce hub n'a pas approuvés :\n"
                f"{commandes}\n"
                f"Relisez ces scripts, puis ajoutez '{nom}' à `trusted-checks` dans "
                f"{LOCAL_CONFIG_FILENAME}, à la racine du hub (jamais versionné).",
            )


def _rejouer(copie: Registry, etapes: list[Etape], chaque: bool, journaux: Path) -> bool:
    for n, etape in enumerate(etapes, 1):
        base = copie.get(etape.base)
        libelle = f"plan {n} ({etape.fichier.name}, {etape.base})"
        try:
            _, avertissements = verify_plans(base, [etape.plan])
            apply_plan(base, etape.plan)
        except ToolError as exc:
            print(f"✗ {libelle} refusé — {exc.code}: {exc.message}")
            return False
        print(f"✓ {libelle} : {build_subject(etape.plan)}")
        for message in avertissements:
            print(f"  AVERTISSEMENT : {message}")
        if chaque:
            if not _controler(base, journaux, f"{n:02d}"):
                return False
            # Les plans suivants ont été rédigés contre le corpus commité : on y
            # revient, vues régénérées comprises.
            for args in (["reset", "-q", "--hard", "HEAD"], ["clean", "-fdq"]):
                subprocess.run(["git", "-C", str(base.root), *args], check=True)
    if chaque:
        return True
    print("Contrôles, après le dernier plan :", flush=True)
    ok = True
    for nom in dict.fromkeys(e.base for e in etapes):
        ok = _controler(copie.get(nom), journaux, "final") and ok
    return ok


# --- suite de plans, puis contrôles sur la vraie base (rév. 4.4) ---------------


def _deja_resolu(base: Base, plan: Plan) -> bool:
    """Le plan a-t-il déjà été exécuté ? Ce qui rend une suite reprenable.

    Toutes ses propositions ont quitté `pending/` pour `accepted/` ou
    `rejected/`, et ce déplacement est dans HEAD : sauté. Aucune n'en est sortie :
    à exécuter. Entre les deux, l'état ne correspond à aucune exécution complète
    du plan — refusé plutôt que deviné.
    """
    en_attente = {p.id for p in load_pending(base)}
    ids = [r.id for r in plan.resolutions]
    restantes = [i for i in ids if i in en_attente]
    if len(restantes) == len(ids):
        return False
    if restantes:
        raise ToolError(
            INVALID_INPUT,
            f"plan à moitié résolu : {', '.join(restantes)} encore en attente, "
            f"{', '.join(i for i in ids if i not in en_attente)} déjà sorties — "
            "à régénérer contre l'état actuel",
        )
    resolues = {
        f.stem for sous in (ACCEPTED_SUBDIR, REJECTED_SUBDIR)
        if (base.root / sous).is_dir() for f in (base.root / sous).glob("*.md")
    }
    absentes = [i for i in ids if i not in resolues]
    if absentes:
        raise ToolError(NOT_FOUND, f"propositions introuvables : {', '.join(absentes)}")
    commitees = {
        Path(c).stem for sous in (ACCEPTED_SUBDIR, REJECTED_SUBDIR) for c in _dans_head(base, sous)
    }
    en_suspens = [i for i in ids if i not in commitees]
    if en_suspens:
        # Processus tué entre les écritures et le commit : `apply_plan` n'a pas pu
        # défaire. Sauter le plan ferait passer pour faite une résolution absente
        # de l'historique.
        raise ToolError(
            INVALID_INPUT,
            f"résolution jamais commitée : {', '.join(en_suspens)} — un passage précédent "
            f"a été interrompu avant son commit. Examiner `git -C {base.root} status`, puis : "
            "soit commiter à la main le corpus modifié et les propositions déplacées ; soit "
            "annuler, en remettant d'abord ces propositions dans proposals/pending/ sans leurs "
            "champs de résolution, puis en restaurant les seuls fichiers du corpus touchés. "
            "Pas de `git clean` : une proposition jamais commitée y serait perdue",
        )
    return True


def _modifications(base: Base) -> list[str]:
    """Chemins modifiés, supprimés ou non suivis, hors `proposals/` — où
    `kb_propose` peut écrire à tout moment sans rien devoir aux contrôles."""
    sortie = gitops.git_output(base.root, ["status", "--porcelain=v1", "-z", "--untracked-files=all"])
    entrees = sortie.split("\0")
    chemins: list[str] = []
    i = 0
    while i < len(entrees):
        entree = entrees[i]
        i += 1
        if len(entree) < 4:
            continue
        etat, chemin = entree[:2], entree[3:]
        if "R" in etat or "C" in etat:
            i += 1                              # le chemin d'origine suit
        # Un .pyc laissé par un script de contrôle n'est jamais une vue, même
        # dans une base qui oublierait de l'ignorer.
        if chemin.startswith("proposals/") or "__pycache__/" in chemin or chemin.endswith(".pyc"):
            continue
        chemins.append(chemin)
    return chemins


def _regenerer(base: Base, resolus: int) -> int:
    """Lance les contrôles approuvés dans la vraie base, puis commite ce qu'ils
    ont régénéré, sous le verrou, en un commit distinct des résolutions.

    Les contrôles tournent hors verrou : ils peuvent durer des minutes, et
    `kb_propose` n'écrit que dans `proposals/`, que rien ici ne lit ni ne commite.
    """
    journaux = Path(tempfile.mkdtemp(prefix="okf-checks-"))
    print(f"Contrôles de {base.name}, dans la base :", flush=True)
    if not _controler(base, journaux, "base"):
        print(
            "ÉCHEC des contrôles : rien n'est commité au-delà des résolutions. Les "
            "fichiers régénérés sont laissés en place pour examen.", file=sys.stderr,
        )
        return 1
    shutil.rmtree(journaux, ignore_errors=True)
    chemins = _modifications(base)
    if not chemins:
        print("Contrôles réussis ; aucune vue à recommiter.")
        return 0
    message = gitops.build_message(
        f"regen: vues régénérées après {resolus} résolution(s)",
        [("Checks", shlex.join(argv)) for argv in base.manifest.checks],
    )
    with base_lock(base.root):
        ensure_git_exclude(base.root)
        sha = gitops.commit_paths(base.root, [base.root / c for c in chemins], message)
    print(f"Contrôles réussis ; vues régénérées commitées : {sha} ({len(chemins)} fichier(s))")
    return 0


def cmd_resolve(base: Base, registry: Registry, fichiers: list[Path], plans: list[Plan],
                checks: bool) -> int:
    """Exécute les plans dans l'ordre, un commit chacun (§ 6.2), en sautant ceux
    qui l'ont déjà été ; avec `checks`, lance ensuite les contrôles approuvés."""
    if checks:
        # Tout ce qui peut refuser refuse avant la première résolution.
        _exiger_approbation(registry, [base.name], registry.config.trusted_checks)
        if not base.manifest.checks:
            raise ToolError(INVALID_INPUT, f"la base '{base.name}' ne déclare aucun contrôle")
        sales = _modifications(base)
        if sales:
            raise ToolError(
                INVALID_INPUT,
                "--checks commite ce que les contrôles régénèrent : le répertoire de "
                "travail doit être propre hors proposals/, ce qui n'est pas le cas "
                f"({', '.join(sales[:5])}{' …' if len(sales) > 5 else ''})",
            )
    executes = 0
    for fichier, plan in zip(fichiers, plans):
        try:
            if _deja_resolu(base, plan):
                print(f"Déjà résolu, sauté : {fichier.name}")
                continue
            sha = apply_plan(base, plan)
        except ToolError as exc:
            if executes:
                raise ToolError(
                    exc.code,
                    f"{fichier.name} : {exc.message} — {executes} plan(s) déjà commité(s) ; "
                    "relancer la même commande reprend après eux",
                ) from exc
            raise
        executes += 1
        suffixe = f" ({fichier.name})" if len(plans) > 1 else ""
        print(f"Résolution commitée : {sha}{suffixe}", flush=True)
    # Les plans sautés comme déjà résolus comptent : les vues suivent leurs
    # résolutions, exécutées par un appel précédent sans --checks (rév. 4.10).
    return _regenerer(base, len(plans)) if checks else 0


# --- CLI ----------------------------------------------------------------------


def _registry(hub_root: Path | None, imposee: str | None = None) -> Registry:
    """Le registre d'une revue. Une base partagée imposée (`BASE_IMPOSEE`) le
    limite à son niveau (§ 4.6.b) : la copie de `verify` ne porte alors aucune
    base privée, et aucun message n'en donne le nom."""
    from .__main__ import _default_hub_root

    root = (hub_root or _default_hub_root()).resolve()
    config = HubConfig.load(root)
    if imposee in config.shared_bases:
        config = config.with_scope(SCOPE_SHARED)
    hublog.configure(config.log_file, echo_stderr=False)
    reg = Registry(config)
    reg.scan()
    return reg


def _corpus_outline(base: Base, limit: int = 300) -> str:
    lignes = []
    for path in base.iter_documents()[:limit]:
        doc = parse_document(path.read_text(encoding="utf-8", errors="replace"))
        lignes.append(f"- {base.rel_path(path)} — {doc.title or '(sans titre)'}")
    total = base.count_documents()
    if total > limit:
        lignes.append(f"[… {total - limit} documents supplémentaires non listés]")
    return "\n".join(lignes) or "(corpus vide)"


def cmd_context(base: Base) -> str:
    m = base.manifest
    regles = m.governance_rules.read_text(encoding="utf-8")
    parts = [f"# Contexte de revue — {m.name} ({m.title})"]
    # § B5 : la skill doit prévenir l'humain avant de lui faire arbitrer selon
    # des règles que personne n'a encore validées.
    if status_of_text(regles, source=str(m.governance_rules)) == DRAFT:
        parts.append(
            "\n⚠ GOUVERNANCE EN BROUILLON (`status: draft`) — les règles appliquées "
            "dans cette revue ne sont pas validées. Signale-le à l'humain avant "
            "de présenter tes recommandations."
        )
    parts += [
        f"\nrépertoire : {base.root}",
        f"corpus : {base.corpus_dir}",
        f"\n## {m.governance_rules.name}\n",
        regles,
    ]
    if m.frontmatter_schema:
        parts += [
            f"\n## {m.frontmatter_schema.name}\n",
            "```yaml\n" + m.frontmatter_schema.read_text(encoding="utf-8").rstrip() + "\n```",
        ]
    else:
        parts.append("\n[aucun schema.yaml : aucune contrainte de frontmatter documentée]")
    parts += ["\n## Structure du corpus\n", _corpus_outline(base)]
    return "\n".join(parts)


def cmd_inventory(base: Base, full: bool) -> str:
    pending = load_pending(base)
    if not pending:
        return f"Aucune proposition en attente dans '{base.name}'."
    parts = [f"# {len(pending)} proposition(s) en attente — {base.name}"]
    for p in pending:
        entete = [
            f"\n## {p.id}",
            f"- type : {p.frontmatter.get('type', '?')}",
            f"- concerns : {p.concerns}",
            f"- confidence : {p.frontmatter.get('confidence', '?')}",
            f"- submitted-by : {p.submitted_by}",
            *([f"- authenticated-by : {_one_line(p.frontmatter['authenticated-by'])}"]
              if p.frontmatter.get("authenticated-by") else []),
            f"- submitted-at : {p.submitted_at}",
            f"- sources : {p.frontmatter.get('sources', [])}",
        ]
        if not p.tracked:
            entete.append("- ⚠ absente du tree de HEAD (voir `reconcile`)")
        if p.malformed:
            entete.append("- ⚠ frontmatter incomplet")
        parts.append("\n".join(entete))
        if full:
            parts.append(f"\n### corps de {p.id}\n\n{p.body}")
    if not full:
        parts.append("\n[corps des propositions omis — relancer avec --full]")
    return "\n".join(parts)


def cmd_reconcile(base: Base, apply: bool) -> str:
    report = reconcile(base, apply)
    verbe = "Récupérée(s)" if apply else "À récupérer"
    lignes = [
        f"# Réconciliation — {base.name}",
        f"propositions déjà couvertes par un commit : {report.already_tracked}",
        f"{verbe} : {len(report.recovered)}" + (
            " — " + ", ".join(report.recovered) if report.recovered else ""
        ),
    ]
    if report.malformed:
        lignes += [
            "",
            "⚠ Fichiers au frontmatter incomplet, NON commités — à examiner à la main :",
            *(f"- proposals/pending/{n}" for n in report.malformed),
        ]
    if not apply and report.recovered:
        lignes += ["", "Relancer avec --apply pour créer les commits de récupération."]
    return "\n".join(lignes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="okf-review", description=__doc__.split("\n")[0])
    parser.add_argument("--hub-root", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("context", "inventory", "reconcile"):
        p = sub.add_parser(name)
        p.add_argument("base")
    sub.choices["inventory"].add_argument("--full", action="store_true")
    sub.choices["reconcile"].add_argument("--apply", action="store_true")

    p_resolve = sub.add_parser("resolve")
    p_resolve.add_argument("base")
    p_resolve.add_argument(
        "--plan", type=Path, required=True, action="append",
        help="répétable : une cascade de plans, exécutés dans l'ordre, un commit "
        "chacun ; un plan déjà résolu est sauté",
    )
    p_resolve.add_argument("--dry-run", action="store_true")
    p_resolve.add_argument(
        "--agent", metavar="IDENTIFIANT", default=None,
        help="mode agent (§ 7.1 étape 5 bis) : sans confirmation humaine, sous règles "
        "fixes vérifiées avant toute résolution ; Reviewed-By devient agent:<id>. "
        "La base doit déclarer `review: agent` et figurer dans `agent-review`.",
    )
    p_resolve.add_argument(
        "--checks", action="store_true",
        help="après le dernier plan, lancer les contrôles approuvés de la base et "
        "commiter les vues régénérées",
    )

    p_verify = sub.add_parser("verify")
    p_verify.add_argument(
        "base", nargs="?",
        help="base des plans non préfixés ; facultative si tous le sont",
    )
    p_verify.add_argument(
        "--plan", required=True, action="append",
        help="répétable, dans l'ordre d'exécution ; `<base>:<chemin>` vise une "
        "autre base (lot sur plusieurs bases)",
    )
    p_verify.add_argument(
        "--each", action="store_true",
        help="contrôles après chaque plan (désigne le plan fautif, mais plus long)",
    )
    p_verify.add_argument("--keep", action="store_true", help="conserver la copie")
    p_verify.add_argument("--workdir", type=Path, default=None)

    args = parser.parse_args(argv)

    try:
        _exiger_agent_impose(args)
        imposee = _exiger_base_imposee(args)
        registry = _registry(args.hub_root, imposee)
        if args.command == "verify":
            etapes = _etapes(registry, args.base or imposee, args.plan, imposee)
            if imposee and any(e.base != imposee for e in etapes):
                raise ToolError(
                    INVALID_INPUT, f"{BASE_IMPOSEE}={imposee} : cette session ne revoit que cette base"
                )
            return cmd_verify(registry, etapes, args.each, args.keep, args.workdir)
        base = registry.get(args.base)

        if args.command == "context":
            print(cmd_context(base))
        elif args.command == "inventory":
            print(cmd_inventory(base, args.full))
        elif args.command == "reconcile":
            print(cmd_reconcile(base, args.apply))
        elif args.command == "resolve":
            plans = [_lire_plan(f, imposee) for f in args.plan]
            if args.agent is not None:
                _mode_agent(base, registry, plans, args.agent)
            if args.dry_run and args.checks:
                raise ToolError(
                    INVALID_INPUT,
                    "--checks ne se combine pas à --dry-run : `okf-review verify` "
                    "rejoue les plans et lance les contrôles sur une copie",
                )
            if args.dry_run:
                _, avertissements = verify_plans(base, plans)
                for fichier, plan in zip(args.plan, plans):
                    print(f"Plan vérifié ({fichier.name}), sans écriture. Sujet du commit :")
                    print(f"  {build_subject(plan)}")
                    for res in plan.resolutions:
                        detail = (
                            ", ".join(res.integrated_into) if res.resolution == "accepted"
                            else res.reason
                        )
                        print(f"  - {res.id} → {res.resolution} : {detail}")
                    for edit in plan.edits:
                        quoi = "contenu" if edit.content is not None else (
                            "ajout" if edit.append is not None else "frontmatter"
                        )
                        print(f"  - édition {edit.path} ({quoi})")
                for message in avertissements:
                    print(f"AVERTISSEMENT : {message}")
                return 0
            return cmd_resolve(base, registry, args.plan, plans, args.checks)
    except ToolError as exc:
        print(f"ERROR: {exc.code}: {exc.message}", file=sys.stderr)
        return 4
    except subprocess.CalledProcessError as exc:
        print(f"ERROR: {shlex.join(exc.cmd)} : {(exc.stderr or '').strip()}", file=sys.stderr)
        return 5
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 5
    return 0


#: Posée par `okf-ranger` pour la session qu'il lance : cette session ne résout
#: qu'en mode agent, sous l'identifiant imposé, et ne réconcilie rien.
AGENT_IMPOSE = "OKF_REVIEW_AGENT"

#: Posée avec elle : la seule base que cette session puisse nommer (§ 7.1 étape
#: 5 bis). Sans elle, la permission « exécuter okf-review » ouvrirait toutes les
#: bases du hub à une proposition qui demanderait d'en lire une autre.
BASE_IMPOSEE = "OKF_REVIEW_BASE"


def _exiger_agent_impose(args) -> None:
    impose = os.environ.get(AGENT_IMPOSE)
    if not impose:
        return
    if args.command == "resolve" and args.agent != impose:
        raise ToolError(
            INVALID_INPUT,
            f"{AGENT_IMPOSE}={impose} : cette session ne résout qu'en mode agent, "
            f"avec --agent {impose}",
        )
    if args.command == "reconcile" and args.apply:
        raise ToolError(INVALID_INPUT, f"{AGENT_IMPOSE}={impose} : reconcile --apply attend un humain")


def _exiger_base_imposee(args) -> str | None:
    """La base imposée, après avoir refusé tout ce qui en ferait lire une autre.

    Vérifié avant d'ouvrir le registre : une base refusée ne doit pas se
    distinguer d'une base absente, ni l'erreur lister celles du hub.
    """
    imposee = os.environ.get(BASE_IMPOSEE)
    if not imposee:
        return None
    refus = f"{BASE_IMPOSEE}={imposee} : cette session ne revoit que cette base"
    # Un `--hub-root` de plus, sur la ligne de commande, l'emporte sur celui de
    # bin/okf-review : la session écrirait sa propre configuration du hub.
    attendue = os.environ.get("OKF_HUB_ROOT")
    if args.hub_root is not None and (
        not attendue or args.hub_root.resolve() != Path(attendue).resolve()
    ):
        raise ToolError(INVALID_INPUT, f"{refus}, dans son hub (--hub-root refusé)")
    if (args.base or imposee) != imposee:
        raise ToolError(INVALID_INPUT, refus)
    if args.command == "verify" and (args.keep or args.workdir is not None):
        # La copie jetable porte les bases voisines : jamais là où la session lit.
        raise ToolError(INVALID_INPUT, f"{refus} : verify sans --keep ni --workdir")
    return imposee


def _mode_agent(base: Base, registry: Registry, plans: list[Plan], identifiant: str) -> None:
    """Mode agent (§ 7.1 étape 5 bis) : tout ce qui peut refuser refuse avant la
    première résolution, comme `--checks`. Les plans déjà résolus sont sautés à
    l'exécution ; ils ne sont pas vérifiés de nouveau."""
    signature = agent.reviewed_by(identifiant)
    agent.exiger_deux_cles(base, registry.config)
    for plan in plans:
        plan.reviewed_by = signature
    restants = [p for p in plans if not _deja_resolu(base, p)]
    if not restants:
        return
    planifie, _ = verify_plans(base, restants)
    agent.verifier(base, registry.config, restants, planifie, {p.id: p for p in load_pending(base)})


def _lire_plan(chemin: Path, imposee: str | None) -> Plan:
    """Un plan. Sous `BASE_IMPOSEE`, seulement dans le dossier courant, celui où
    la session écrit : cette commande ouvre le fichier hors des permissions de
    lecture de la session, et un refus cite les identifiants qu'elle y trouve."""
    if imposee and Path.cwd().resolve() not in chemin.resolve().parents:
        raise ToolError(
            INVALID_INPUT,
            f"{BASE_IMPOSEE}={imposee} : un plan se lit dans le dossier courant, nulle part ailleurs",
        )
    return parse_plan(json.loads(chemin.read_text(encoding="utf-8")))


def _etapes(registry: Registry, defaut: str | None, valeurs: list[str],
            imposee: str | None = None) -> list[Etape]:
    """`--plan` → étapes. Un préfixe `<base>:` n'est lu comme tel que s'il nomme
    une base enregistrée : un chemin qui contiendrait `:` reste un chemin."""
    etapes = []
    for valeur in valeurs:
        m = re.match(r"^([a-z0-9-]+):(.+)$", valeur)
        if m and m.group(1) in registry.bases:
            nom, chemin = m.group(1), Path(m.group(2))
        elif defaut:
            nom, chemin = defaut, Path(valeur)
        else:
            raise ToolError(INVALID_INPUT, f"--plan {valeur} : préfixez-le par `<base>:`")
        registry.get(nom)
        plan = _lire_plan(chemin, imposee)
        etapes.append(Etape(nom, chemin, plan))
    return etapes


if __name__ == "__main__":
    raise SystemExit(main())
