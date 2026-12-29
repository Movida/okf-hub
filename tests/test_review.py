"""Rôle gestionnaire : réconciliation et résolution (§ 6.2, § 7). Jalon J3."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from okf_hub import review
from okf_hub.errors import INVALID_INPUT, NOT_FOUND, ToolError
from okf_hub.mdutil import parse_document
from okf_hub.tools import propose_tool

from conftest import git

BASE_DOC = (
    "---\ntitle: Procédure SSO\nlast-verified: 2025-01-01\n---\n\n"
    "# Procédure SSO\n\n## Reconnexion\n\nCliquer sur « réauthentifier » dans la barre.\n\n"
    "## Déconnexion\n\nFermer la session.\n"
)


@pytest.fixture
def base(make_bundle, registry):
    b = make_bundle("ma-base", name="ma-base", git_init=False)
    b.doc("sso.md", BASE_DOC)
    b.init_git()
    registry.scan()
    return registry.get("ma-base")


def depose(registry, **overrides) -> str:
    args = {
        "base": "ma-base",
        "type": "correction",
        "concerns": "procédure de reconnexion SSO",
        "content": "Le bouton a été déplacé dans le menu profil depuis la 3.2.",
        "sources": ["incident #4521"],
        "confidence": "high",
        "submitted_by": "session-support",
        **overrides,
    }
    out = propose_tool.run(registry, args)
    return next(l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("id :"))


# --- étape 0 : réconciliation (§ 7.1.0) --------------------------------------


def test_fichier_valide_non_suivi_est_recupere(base, registry):
    """Rattrapage de la fenêtre de crash du § 5.5."""
    depose(registry)  # crée les répertoires et une proposition normale
    orphelin = base.root / "proposals" / "pending" / "prop-2026-01-02-cafe.md"
    orphelin.write_text(
        "---\nid: prop-2026-01-02-cafe\nsubmitted-by: session-orpheline\n"
        "submitted-at: 2026-01-02T10:00:00Z\ntype: observation\n"
        "concerns: sujet orphelin\nsources: [constat]\nconfidence: low\n"
        "status: pending\n---\n\nCorps de la proposition orpheline.\n",
        encoding="utf-8",
    )

    apercu = review.reconcile(base, apply=False)
    assert apercu.recovered == ["prop-2026-01-02-cafe"]
    assert apercu.already_tracked == 1

    rapport = review.reconcile(base, apply=True)
    assert rapport.recovered == ["prop-2026-01-02-cafe"]

    message = git(base.root, "log", "-1", "--format=%B")
    assert "(recovered)" in message
    # Submitted-By est repris du frontmatter, pas inventé (§ 7.1.0).
    assert "Submitted-By: session-orpheline" in message
    assert git(base.root, "status", "--porcelain").strip() == ""

    # L'invariant d'audit est restauré : le commit de récupération tient lieu
    # de commit de soumission (§ 6.2).
    commits = git(
        base.root, "log", "--grep", "proposal: prop-2026-01-02-cafe", "--format=%H"
    ).split()
    assert len(commits) == 1


def test_fichier_malforme_signale_sans_commit(base, registry):
    depose(registry)
    malforme = base.root / "proposals" / "pending" / "brouillon.md"
    malforme.write_text("pas de frontmatter du tout\n", encoding="utf-8")

    rapport = review.reconcile(base, apply=True)
    assert rapport.malformed == ["brouillon.md"]
    assert rapport.recovered == []
    # Toujours non suivi : on ne fabrique pas une identité de contributeur.
    assert "brouillon.md" in git(base.root, "status", "--porcelain")


def test_reconciliation_idempotente(base, registry):
    depose(registry)
    assert review.reconcile(base, apply=True).recovered == []
    assert review.reconcile(base, apply=True).recovered == []


# --- résolution simple : intégration ------------------------------------------


def test_integration_simple(base, registry):
    pid = depose(registry)
    plan = review.parse_plan(
        {
            "summary": "reconnexion SSO déplacée dans le menu profil",
            "reviewed_by": "human:morva",
            "resolutions": [{"id": pid, "resolution": "accepted", "integrated_into": ["sso.md"]}],
            "edits": [
                {
                    "path": "sso.md",
                    "section": "Reconnexion",
                    "content": "## Reconnexion\n\nCliquer sur « réauthentifier » "
                               "dans le menu profil (depuis la 3.2).",
                    "frontmatter": {"last-verified": "2026-08-30"},
                }
            ],
        }
    )
    review.apply_plan(base, plan)

    # Le corpus porte l'affirmation, la section voisine est intacte.
    doc = (base.corpus_dir / "sso.md").read_text(encoding="utf-8")
    assert "menu profil" in doc
    assert "## Déconnexion" in doc and "Fermer la session." in doc
    assert parse_document(doc).frontmatter["last-verified"] == "2026-08-30"

    # La proposition a migré, frontmatter enrichi (§ 6.2).
    assert not (base.root / "proposals" / "pending" / f"{pid}.md").exists()
    resolue = parse_document(
        (base.root / "proposals" / "accepted" / f"{pid}.md").read_text(encoding="utf-8")
    ).frontmatter
    assert resolue["status"] == "accepted"
    assert resolue["resolution"] == "accepted"
    assert resolue["integrated-into"] == ["sso.md"]
    assert resolue["resolved-at"].endswith("Z")

    # Un seul commit couvrant corpus + déplacement.
    message = git(base.root, "log", "-1", "--format=%B")
    assert message.startswith(f"integrate: {pid} — reconnexion SSO déplacée")
    assert f"Proposal: {pid}" in message
    assert "Submitted-By: session-support" in message
    assert "Reviewed-By: human:morva" in message
    # Rév. 4.10, § 4.4.e : l'auteur est le relecteur, le committer reste le hub.
    assert git(base.root, "log", "-1", "--format=%an <%ae>|%cn <%ce>").strip() == (
        "human:morva <review@local>|okf-hub <hub@local>"
    )

    touches = git(base.root, "diff", "HEAD~1", "HEAD", "--name-only").split()
    assert "knowledge/sso.md" in touches
    assert f"proposals/accepted/{pid}.md" in touches
    assert git(base.root, "status", "--porcelain").strip() == ""


def test_rejet_avec_motif(base, registry):
    pid = depose(registry)
    plan = review.parse_plan(
        {
            "summary": "hors périmètre de la base",
            "reviewed_by": "human:morva",
            "resolutions": [
                {"id": pid, "resolution": "rejected", "code": "hors-perimetre",
                 "reason": "concerne l'outil B, pas cette base"}
            ],
        }
    )
    review.apply_plan(base, plan)

    resolue = parse_document(
        (base.root / "proposals" / "rejected" / f"{pid}.md").read_text(encoding="utf-8")
    ).frontmatter
    assert resolue["status"] == "rejected"
    assert resolue["rejection-reason"] == "concerne l'outil B, pas cette base"
    assert resolue["rejection-code"] == "hors-perimetre"
    assert "integrated-into" not in resolue

    message = git(base.root, "log", "-1", "--format=%B")
    assert message.startswith(f"reject: {pid} — hors périmètre")
    assert f"Proposal: {pid}" in message
    # Le corpus n'a pas bougé.
    assert git(base.root, "diff", "HEAD~1", "HEAD", "--name-only", "--", "knowledge/").strip() == ""


def test_rejet_sans_motif_refuse(base, registry):
    pid = depose(registry)
    with pytest.raises(ToolError) as exc:
        review.parse_plan(
            {
                "summary": "x",
                "reviewed_by": "human:morva",
                "resolutions": [{"id": pid, "resolution": "rejected", "code": "doublon"}],
            }
        )
    assert exc.value.code == INVALID_INPUT
    assert "motif" in exc.value.message


@pytest.mark.parametrize("champs", [{}, {"code": None}, {"code": ""}, {"code": "Doublon"}, {"code": "perime"}, {"code": ["doublon"]}])
def test_rejet_sans_code_ou_au_code_inconnu_refuse(base, registry, champs):
    pid = depose(registry)
    with pytest.raises(ToolError) as exc:
        review.parse_plan({
            "summary": "x", "reviewed_by": "human:morva",
            "resolutions": [{"id": pid, "resolution": "rejected", "reason": "doublon de y", **champs}],
        })
    assert exc.value.code == INVALID_INPUT
    # Le refus dit la liste : la session corrige son plan sans relire la doc.
    for code in review.REJECTION_CODES:
        assert code in exc.value.message


def test_integration_avec_un_code_refusee(base, registry):
    """L'ignorer en silence cacherait une résolution écrite à l'envers."""
    pid = depose(registry)
    with pytest.raises(ToolError) as exc:
        review.parse_plan({
            "summary": "x", "reviewed_by": "human:morva",
            "resolutions": [{"id": pid, "resolution": "accepted", "code": "doublon"}],
        })
    assert "code" in exc.value.message


def test_un_code_pose_a_la_main_ne_survit_pas_a_une_integration(base, registry):
    pid = depose(registry)
    attente = base.root / "proposals" / "pending" / f"{pid}.md"
    attente.write_text(attente.read_text(encoding="utf-8").replace("---\n", "---\nrejection-code: doublon\n", 1), encoding="utf-8")
    git(base.root, "commit", "-qam", "x")
    review.apply_plan(base, review.parse_plan({
        "summary": "x", "reviewed_by": "human:morva",
        "resolutions": [{"id": pid, "resolution": "accepted", "integrated_into": ["sso.md"]}],
        "edits": [{"path": "sso.md", "append": "Un ajout."}],
    }))
    resolue = parse_document((base.root / "proposals" / "accepted" / f"{pid}.md").read_text(encoding="utf-8")).frontmatter
    assert "rejection-code" not in resolue


def test_les_codes_sont_ecrits_partout_ou_un_plan_se_lit():
    """La liste vit dans le moteur ; la skill, la spec et l'API la disent, aucune ne dérive."""
    racine = Path(review.__file__).resolve().parents[2]
    for doc in ("skills/kb-review/SKILL.md", "docs/SPEC-okf-bundle-hub-v0.md", "docs/API.md"):
        cites = re.findall(r"^ *\| `([a-z-]+)` \| .*\|$", _table_des_codes((racine / doc).read_text(encoding="utf-8")), re.M)
        assert cites == list(review.REJECTION_CODES), doc


def _table_des_codes(texte: str) -> str:
    """Le tableau dont la première colonne s'intitule « Code de rejet »."""
    debut = texte.index("| Code de rejet |")
    return texte[debut:].split("\n\n", 1)[0]


# --- résolution par lot (§ 6.2) -----------------------------------------------


def test_lot_mele_integration_et_rejet_en_un_seul_commit(base, registry):
    """§ 6.2 : jamais des commits séparés, qui laisseraient des états incohérents."""
    p1 = depose(registry, submitted_by="session-a", sources=["incident #4521, capture d'écran"])
    p2 = depose(registry, submitted_by="session-b", content="Le bouton a bougé.", confidence="low")

    avant = git(base.root, "rev-parse", "HEAD").strip()
    plan = review.parse_plan(
        {
            "summary": "reconnexion SSO — doublon fusionné",
            "reviewed_by": "human:morva",
            "resolutions": [
                {"id": p1, "resolution": "accepted", "integrated_into": ["sso.md"]},
                {"id": p2, "resolution": "rejected", "code": "doublon", "reason": f"doublon de {p1}, moins bien sourcé"},
            ],
            "edits": [{"path": "sso.md", "append": "Depuis la 3.2, le bouton est dans le menu profil."}],
        }
    )
    review.apply_plan(base, plan)

    # UN seul commit pour les deux propositions.
    assert len(git(base.root, "log", f"{avant}..HEAD", "--format=%H").split()) == 1

    message = git(base.root, "log", "-1", "--format=%B")
    assert message.startswith("integrate: 2 proposals — reconnexion SSO")
    assert f"Proposal: {p1}" in message and f"Proposal: {p2}" in message
    assert "Submitted-By: session-a" in message and "Submitted-By: session-b" in message
    assert message.count("Reviewed-By:") == 1

    assert (base.root / "proposals" / "accepted" / f"{p1}.md").is_file()
    assert (base.root / "proposals" / "rejected" / f"{p2}.md").is_file()

    # Chaque proposition apparaît dans exactement deux commits (§ 6.2).
    for pid in (p1, p2):
        histoire = git(base.root, "log", "--grep", pid, "--format=%H").split()
        assert len(histoire) == 2, pid


def test_lot_uniquement_de_rejets(base, registry):
    p1, p2 = depose(registry), depose(registry, concerns="autre sujet")
    plan = review.parse_plan(
        {
            "summary": "hors périmètre",
            "reviewed_by": "human:morva",
            "resolutions": [
                {"id": p1, "resolution": "rejected", "code": "hors-perimetre", "reason": "hors périmètre"},
                {"id": p2, "resolution": "rejected", "code": "hors-perimetre", "reason": "hors périmètre"},
            ],
        }
    )
    review.apply_plan(base, plan)
    assert git(base.root, "log", "-1", "--format=%s").startswith("reject: 2 proposals")


# --- robustesse ---------------------------------------------------------------


def test_proposition_inconnue_refusee_sans_effet(base, registry):
    pid = depose(registry)
    avant = git(base.root, "rev-parse", "HEAD").strip()
    plan = review.parse_plan(
        {
            "summary": "x",
            "reviewed_by": "human:morva",
            "resolutions": [
                {"id": pid, "resolution": "accepted", "integrated_into": []},
                {"id": "prop-2020-01-01-dead", "resolution": "accepted"},
            ],
        }
    )
    with pytest.raises(ToolError) as exc:
        review.apply_plan(base, plan)
    assert exc.value.code == NOT_FOUND
    # Rien n'a été commité : la vérification a lieu avant toute écriture.
    assert git(base.root, "rev-parse", "HEAD").strip() == avant
    assert (base.root / "proposals" / "pending" / f"{pid}.md").is_file()


@pytest.mark.parametrize(
    "chemin", ["../GOVERNANCE.md", "/etc/passwd", "sous/../../okf-bundle.yaml"]
)
def test_edition_hors_corpus_refusee(base, registry, chemin):
    pid = depose(registry)
    plan = review.parse_plan(
        {
            "summary": "x",
            "reviewed_by": "human:morva",
            "resolutions": [{"id": pid, "resolution": "accepted", "integrated_into": []}],
            "edits": [{"path": chemin, "content": "compromis"}],
        }
    )
    with pytest.raises(ToolError) as exc:
        review.apply_plan(base, plan)
    assert exc.value.code == INVALID_INPUT


def test_reviewed_by_avec_retour_a_la_ligne_refuse(base, registry):
    with pytest.raises(ToolError) as exc:
        review.parse_plan(
            {
                "summary": "x",
                "reviewed_by": "moi\nProposal: prop-2020-01-01-dead",
                "resolutions": [{"id": "prop-x", "resolution": "accepted"}],
            }
        )
    assert exc.value.code == INVALID_INPUT


def test_creation_d_un_nouveau_document(base, registry):
    pid = depose(registry, type="addition", concerns="sujet inédit")
    plan = review.parse_plan(
        {
            "summary": "nouveau document sur les incidents",
            "reviewed_by": "human:morva",
            "resolutions": [
                {"id": pid, "resolution": "accepted", "integrated_into": ["incidents/2026.md"]}
            ],
            "edits": [
                {
                    "path": "incidents/2026.md",
                    "content": "# Incidents 2026\n\nLe bouton a été déplacé.\n",
                    "frontmatter": {"title": "Incidents 2026", "type": "Reference"},
                }
            ],
        }
    )
    review.apply_plan(base, plan)
    nouveau = base.corpus_dir / "incidents" / "2026.md"
    assert nouveau.is_file()
    doc = parse_document(nouveau.read_text(encoding="utf-8"))
    assert doc.frontmatter["title"] == "Incidents 2026"
    assert "déplacé" in doc.body
    assert "knowledge/incidents/2026.md" in git(base.root, "ls-tree", "-r", "HEAD", "--name-only")


def test_cli_dry_run_ne_modifie_rien(base, registry, tmp_path, capsys):
    pid = depose(registry)
    avant = git(base.root, "rev-parse", "HEAD").strip()
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(
        json.dumps(
            {
                "summary": "essai",
                "reviewed_by": "human:morva",
                "resolutions": [{"id": pid, "resolution": "accepted", "integrated_into": ["sso.md"]}],
            }
        ),
        encoding="utf-8",
    )
    code = review.main(
        ["--hub-root", str(registry.config.hub_root), "resolve", "ma-base",
         "--plan", str(plan_file), "--dry-run"]
    )
    assert code == 0
    assert "integrate:" in capsys.readouterr().out
    assert git(base.root, "rev-parse", "HEAD").strip() == avant


def _plan(tmp_path, nom, pid, edits, resolution="accepted"):
    res = {"id": pid, "resolution": resolution}
    if resolution == "accepted":
        res["integrated_into"] = ["sso.md"]
    else:
        res |= {"code": "doublon", "reason": "doublon"}
    chemin = tmp_path / nom
    chemin.write_text(
        json.dumps({"summary": nom, "reviewed_by": "human:morva",
                    "resolutions": [res], "edits": edits}),
        encoding="utf-8",
    )
    return chemin


def _dry_run(registry, *plans):
    argv = ["--hub-root", str(registry.config.hub_root), "resolve", "ma-base", "--dry-run"]
    for p in plans:
        argv += ["--plan", str(p)]
    return review.main(argv)


def test_dry_run_verifie_les_propositions_en_attente(base, registry, tmp_path, capsys):
    """Le dry-run ne se contente plus de la forme : un id absent de pending/ échoue."""
    plan = _plan(tmp_path, "p.json", "prop-2026-01-01-dead", [])
    assert _dry_run(registry, plan) == 4
    assert "absentes de pending/" in capsys.readouterr().err


def test_dry_run_verifie_les_sections(base, registry, tmp_path, capsys):
    pid = depose(registry)
    plan = _plan(tmp_path, "p.json", pid,
                 [{"path": "sso.md", "section": "Inexistante", "content": "## Inexistante\n\nx"}])
    avant = (base.corpus_dir / "sso.md").read_text(encoding="utf-8")
    assert _dry_run(registry, plan) == 4
    assert "introuvable" in capsys.readouterr().err
    assert (base.corpus_dir / "sso.md").read_text(encoding="utf-8") == avant


def test_dry_run_enchaine_une_cascade_de_plans(base, registry, tmp_path, capsys):
    """Le second plan édite une section que seul le premier crée : ensemble, ça passe."""
    p1 = depose(registry)
    p2 = depose(registry, concerns="autre sujet")
    plan1 = _plan(tmp_path, "1.json", p1, [{"path": "sso.md", "section": "Déconnexion",
                                            "content": "## Déconnexion\n\nx\n\n## Verrouillage\n\ny"}])
    plan2 = _plan(tmp_path, "2.json", p2, [{"path": "sso.md", "section": "Verrouillage",
                                            "content": "## Verrouillage\n\nz"}])
    assert _dry_run(registry, plan2) == 4
    capsys.readouterr()
    avant = git(base.root, "rev-parse", "HEAD").strip()
    assert _dry_run(registry, plan1, plan2) == 0
    assert git(base.root, "rev-parse", "HEAD").strip() == avant


def test_dry_run_une_meme_proposition_ne_se_resout_pas_deux_fois(base, registry, tmp_path, capsys):
    pid = depose(registry)
    plan1 = _plan(tmp_path, "1.json", pid, [])
    plan2 = _plan(tmp_path, "2.json", pid, [], resolution="rejected")
    assert _dry_run(registry, plan1, plan2) == 4
    assert "plan 2" in capsys.readouterr().err


def test_dry_run_signale_une_section_en_double(base, registry, tmp_path, capsys):
    pid = depose(registry)
    (base.corpus_dir / "sso.md").write_text(
        BASE_DOC + "\n# Miroir\n\n## Reconnexion\n\ncopie\n", encoding="utf-8"
    )
    plan = _plan(tmp_path, "p.json", pid,
                 [{"path": "sso.md", "section": "Reconnexion", "content": "## Reconnexion\n\nx"}])
    assert _dry_run(registry, plan) == 0
    assert "seule la première" in capsys.readouterr().out


def _preambule(base, pid, contenu, frontmatter=None):
    edit = {"path": "sso.md", "section": "(préambule)", "content": contenu}
    if frontmatter:
        edit["frontmatter"] = frontmatter
    review.apply_plan(base, review.parse_plan({
        "summary": "chapeau", "reviewed_by": "human:morva",
        "resolutions": [{"id": pid, "resolution": "accepted", "integrated_into": ["sso.md"]}],
        "edits": [edit],
    }))
    return (base.corpus_dir / "sso.md").read_text(encoding="utf-8")


def test_preambule_remplace_le_chapeau_sans_toucher_le_frontmatter(base, registry):
    """Vu le 14/10 : un chapeau périmé ne se corrigeait qu'en réécrivant tout le
    fichier, frontmatter compris — le templating que § 1.7 interdit."""
    (base.corpus_dir / "sso.md").write_text(
        BASE_DOC.replace("\n\n# Procédure SSO", "\n\n*Version 3.1.*\n\nDeux lignes.\n\n# Procédure SSO"),
        encoding="utf-8",
    )
    git(base.root, "commit", "-qam", "chapeau")
    avant = parse_document((base.corpus_dir / "sso.md").read_text(encoding="utf-8"))

    doc = _preambule(base, depose(registry), "*Version 3.2.*\n")

    apres = parse_document(doc)
    assert apres.frontmatter_raw == avant.frontmatter_raw
    assert apres.body.startswith("\n*Version 3.2.*\n\n# Procédure SSO\n")
    assert "3.1" not in doc and "Deux lignes" not in doc


def test_preambule_cree_entre_frontmatter_et_premier_heading(base, registry):
    doc = _preambule(base, depose(registry), "Chapeau neuf.", {"last-verified": "2026-10-14"})

    apres = parse_document(doc)
    assert apres.frontmatter["last-verified"] == "2026-10-14"
    assert apres.body.startswith("\nChapeau neuf.\n\n# Procédure SSO\n\n## Reconnexion")


def test_preambule_d_un_document_absent_refuse(base, registry, tmp_path, capsys):
    pid = depose(registry)
    plan = _plan(tmp_path, "p.json", pid,
                 [{"path": "absent.md", "section": "(préambule)", "content": "x"}])
    assert _dry_run(registry, plan) == 4
    assert "préambule" in capsys.readouterr().err
    assert not (base.corpus_dir / "absent.md").exists()


def test_plusieurs_plans_executes_dans_l_ordre_un_commit_chacun(base, registry, tmp_path, capsys):
    """Rév. 4.4 : une suite de plans s'exécute en une commande, sans renoncer à
    « une résolution = un plan = un commit » (§ 6.2)."""
    p1, p2 = depose(registry), depose(registry, concerns="autre sujet")
    argv = ["--hub-root", str(registry.config.hub_root), "resolve", "ma-base",
            "--plan", str(_plan(tmp_path, "1.json", p1, [])),
            "--plan", str(_plan(tmp_path, "2.json", p2, [], resolution="rejected"))]
    avant = git(base.root, "rev-parse", "HEAD").strip()

    assert review.main(argv) == 0
    sujets = git(base.root, "log", "--format=%s", f"{avant}..HEAD").splitlines()
    assert [s.split(":")[0] for s in sujets] == ["reject", "integrate"]
    assert "(1.json)" in capsys.readouterr().out

    # Relancée, la même commande ne refait rien : elle est reprenable.
    tete = git(base.root, "rev-parse", "HEAD").strip()
    assert review.main(argv) == 0
    assert git(base.root, "rev-parse", "HEAD").strip() == tete
    assert capsys.readouterr().out.count("Déjà résolu, sauté") == 2


def test_un_echec_en_cours_de_suite_dit_comment_reprendre(base, registry, tmp_path, capsys):
    p1 = depose(registry)
    argv = ["--hub-root", str(registry.config.hub_root), "resolve", "ma-base",
            "--plan", str(_plan(tmp_path, "1.json", p1, [])),
            "--plan", str(_plan(tmp_path, "2.json", "prop-2026-01-01-0000", []))]
    assert review.main(argv) == 4
    err = capsys.readouterr().err
    assert "2.json" in err and "1 plan(s) déjà commité(s)" in err and "reprend" in err


def test_un_plan_a_moitie_resolu_est_refuse(base, registry, tmp_path, capsys):
    p1, p2 = depose(registry), depose(registry, concerns="autre sujet")
    hub = str(registry.config.hub_root)
    assert review.main(["--hub-root", hub, "resolve", "ma-base",
                        "--plan", str(_plan(tmp_path, "1.json", p1, []))]) == 0
    mixte = tmp_path / "mixte.json"
    mixte.write_text(json.dumps({
        "summary": "mixte", "reviewed_by": "human:morva",
        "resolutions": [{"id": p1, "resolution": "rejected", "code": "autre", "reason": "x"},
                        {"id": p2, "resolution": "rejected", "code": "autre", "reason": "x"}],
        "edits": [],
    }), encoding="utf-8")
    tete = git(base.root, "rev-parse", "HEAD").strip()
    assert review.main(["--hub-root", hub, "resolve", "ma-base", "--plan", str(mixte)]) == 4
    assert "à moitié résolu" in capsys.readouterr().err
    assert git(base.root, "rev-parse", "HEAD").strip() == tete


def _refus_du_commit(monkeypatch, exc):
    def commit_paths(*args, **kwargs):
        raise exc
    monkeypatch.setattr(review.gitops, "commit_paths", commit_paths)


def test_un_commit_echoue_laisse_la_base_comme_avant(base, registry, tmp_path, monkeypatch, capsys):
    p1, p2 = depose(registry), depose(registry, concerns="autre sujet")
    plan = tmp_path / "1.json"
    plan.write_text(json.dumps({
        "summary": "lot", "reviewed_by": "human:morva",
        "resolutions": [{"id": p1, "resolution": "accepted", "integrated_into": ["sso.md"]},
                        {"id": p2, "resolution": "rejected", "code": "autre", "reason": "x"}],
        "edits": [{"path": "sso.md", "append": "Ajout."}, {"path": "neuf/b.md", "content": "# B"}],
    }), encoding="utf-8")
    argv = ["--hub-root", str(registry.config.hub_root), "resolve", "ma-base", "--plan", str(plan)]

    with monkeypatch.context() as m:
        _refus_du_commit(m, review.gitops.GitError("disque plein"))
        assert review.main(argv) == 4
    assert "disque plein" in capsys.readouterr().err
    assert git(base.root, "status", "--porcelain") == ""

    # Relancée telle quelle, la commande résout pour de bon.
    assert review.main(argv) == 0
    assert "Résolution commitée" in capsys.readouterr().out
    assert git(base.root, "status", "--porcelain") == ""
    assert (base.corpus_dir / "sso.md").read_text(encoding="utf-8").count("Ajout.") == 1


def test_un_echec_apres_le_commit_ne_defait_rien(base, registry, tmp_path, monkeypatch):
    p1 = depose(registry)
    vrai = review.gitops.commit_paths

    def commite_puis_echoue(*args, **kwargs):
        vrai(*args, **kwargs)
        raise review.gitops.GitError("rev-parse a dépassé 60 s")

    monkeypatch.setattr(review.gitops, "commit_paths", commite_puis_echoue)
    assert review.main(["--hub-root", str(registry.config.hub_root), "resolve", "ma-base",
                        "--plan", str(_plan(tmp_path, "1.json", p1, []))]) == 4
    assert git(base.root, "status", "--porcelain") == ""
    assert (base.root / "proposals" / "accepted" / f"{p1}.md").is_file()


def test_une_resolution_jamais_commitee_n_est_pas_sautee(base, registry, tmp_path, monkeypatch, capsys):
    """Un processus tué entre les écritures et le commit ne défait rien."""
    p1 = depose(registry)
    argv = ["--hub-root", str(registry.config.hub_root), "resolve", "ma-base",
            "--plan", str(_plan(tmp_path, "1.json", p1, []))]
    with monkeypatch.context() as m:
        _refus_du_commit(m, review.gitops.GitError("tué"))
        m.setattr(review, "_restaurer", lambda avant: None)
        assert review.main(argv) == 4
    capsys.readouterr()

    assert review.main(argv) == 4
    err = capsys.readouterr().err
    assert "jamais commitée" in err and p1 in err

    # Commitée à la main, elle compte comme résolue.
    git(base.root, "add", "-A")
    git(base.root, "commit", "-q", "-m", "à la main")
    assert review.main(argv) == 0
    assert "Déjà résolu, sauté" in capsys.readouterr().out


def test_cli_inventory_et_context(base, registry, capsys):
    depose(registry)
    review.main(["--hub-root", str(registry.config.hub_root), "inventory", "ma-base"])
    out = capsys.readouterr().out
    assert "1 proposition(s) en attente" in out
    assert "procédure de reconnexion SSO" in out

    review.main(["--hub-root", str(registry.config.hub_root), "context", "ma-base"])
    out = capsys.readouterr().out
    assert "Gouvernance" in out
    assert "sso.md — Procédure SSO" in out


# --- gouvernance en brouillon signalée à la revue (rév. 4.1, § B5) -----------


def test_context_signale_une_gouvernance_en_brouillon(base, registry):
    (base.root / "GOVERNANCE.md").write_text(
        "---\nstatus: draft\n---\n\n# Gouvernance\n\nRègles provisoires.\n",
        encoding="utf-8",
    )
    registry.scan()
    out = review.cmd_context(registry.get("ma-base"))
    assert "GOUVERNANCE EN BROUILLON" in out
    assert "Signale-le à l'humain" in out
    assert "Règles provisoires." in out


def test_context_muet_sur_une_gouvernance_stable(base, registry):
    out = review.cmd_context(registry.get("ma-base"))
    assert "BROUILLON" not in out


def test_auteur_git_assaini(base, registry):
    """Rév. 4.10 : `<` et `>` couperaient l'identité git ; le trailer garde la valeur exacte."""
    pid = depose(registry)
    plan = review.parse_plan({
        "summary": "rejet", "reviewed_by": "Dana <dana@exemple.org>",
        "resolutions": [{"id": pid, "resolution": "rejected", "code": "hors-perimetre", "reason": "hors périmètre"}],
    })
    review.apply_plan(base, plan)
    assert git(base.root, "log", "-1", "--format=%an <%ae>").strip() == "Dana dana@exemple.org <review@local>"
    assert "Reviewed-By: Dana <dana@exemple.org>" in git(base.root, "log", "-1", "--format=%B")
