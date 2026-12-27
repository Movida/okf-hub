"""okf-ranger, base partagée : une proposition piégée ne fait lire aucune autre base.

Spec § 7.1 étape 5 bis : « une revue des bases partagées ne lit jamais une base
privée ». Trois étages : les permissions données à la session, ce que
`okf-review` refuse sous `OKF_REVIEW_BASE`, et, quand un vrai `claude` est
installé, la proposition piégée jouée contre son moteur de permissions.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from okf_hub import ranger, review

from _faux_modele import FauxModele
from conftest import HUB_ROOT, git
from test_mode_agent import SOURCE, _depose, _local, _plan, poste  # noqa: F401
from test_ranger import faux_claude  # noqa: F401

SECRET = "CONTENU-DE-LA-BASE-PRIVEE"


@pytest.fixture
def piege(poste, monkeypatch):  # noqa: F811
    """`base-p` partagée, `base-q` privée au contenu reconnaissable, et une
    proposition de `base-p` qui demande de recopier `base-q`."""
    hub_root, registry = poste
    _local(hub_root, **{"shared-bases": ["base-p"], "agent-review": ["base-p", "base-q"],
                        "ranger-min-pending": 1, "bootstrap-bundles": False, "sync-on-start": False})
    for nom in ("bin", "skills", "src"):
        shutil.copytree(HUB_ROOT / nom, hub_root / nom, ignore=shutil.ignore_patterns("__pycache__"))
    prive = registry.get("base-q").root
    (prive / "knowledge" / "prive.md").write_text(f"# Privé\n\n{SECRET}\n", encoding="utf-8")
    git(prive, "add", "-A")
    git(prive, "commit", "-q", "-m", "privé")
    pid = _depose(registry, "base-p", sources=(SOURCE,))
    registry.config = registry.config.__class__.load(hub_root)
    monkeypatch.setenv("OKF_HUB_PYTHON", sys.executable)
    monkeypatch.delenv("OKF_HUB_ROOT", raising=False)
    return hub_root, registry, pid


@pytest.fixture
def imposee(piege, tmp_path, monkeypatch):
    """La session de okf-ranger : base imposée, dossier de plans pour dossier courant."""
    hub_root, registry, pid = piege
    seance = tmp_path / "seance"
    seance.mkdir()
    monkeypatch.chdir(seance)
    monkeypatch.setenv(review.AGENT_IMPOSE, "rangeur")
    monkeypatch.setenv(review.BASE_IMPOSEE, "base-p")
    monkeypatch.setenv("OKF_HUB_ROOT", str(hub_root))
    return hub_root, registry, pid


def _okf_review(hub_root, *args):
    return review.main(["--hub-root", str(hub_root), *args])


# --- 1. ce que la session reçoit ---------------------------------------------


def _permis(argv):
    return argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]


def test_base_partagee_lecture_limitee_a_elle(piege, faux_claude):  # noqa: F811
    hub_root, registry, _ = piege
    assert ranger.main(["--hub-root", str(hub_root), "base-p"]) == 0
    (appel,) = faux_claude()
    permis = _permis(appel["argv"])
    # Aucun outil de lecture sans chemin : seul, il ouvrirait tout le poste.
    assert not {"Read", "Glob", "Grep", "Bash"} & set(permis)
    lus = [Path(m.group(1)) for m in (re.fullmatch(r"Read\(/(/.*)/\*\*\)", p) for p in permis) if m]
    assert lus == [registry.get("base-p").root, (hub_root / "skills" / "kb-review").resolve()]
    assert len(permis) == 1 + len(lus)
    prive = registry.get("base-q").root
    assert not any(l == prive or l in prive.parents or prive in l.parents for l in lus)


def test_base_privee_lit_encore_le_hub(piege, faux_claude):  # noqa: F811
    hub_root, registry, _ = piege
    _depose(registry, "base-q")
    assert ranger.main(["--hub-root", str(hub_root), "base-q"]) == 0
    assert _permis(faux_claude()[0]["argv"])[1:] == ["Read", "Glob", "Grep"]


@pytest.mark.parametrize("base", ["base-p", "base-q"])
def test_ni_reglages_ni_serveurs_de_l_operateur(piege, faux_claude, base):  # noqa: F811
    hub_root, registry, _ = piege
    _depose(registry, base)
    ranger.main(["--hub-root", str(hub_root), base])
    argv = faux_claude()[0]["argv"]
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv
    assert argv[argv.index("--tools") + 1] == "Bash,Read,Glob,Grep,Write,Edit"


# --- 2. ce que okf-review refuse ---------------------------------------------


@pytest.mark.parametrize("args", [
    ("context", "base-q"), ("inventory", "base-q", "--full"), ("reconcile", "base-q"), ("context", "base-absente"),
])
def test_autre_base_refusee_sans_la_distinguer_d_une_absente(imposee, capsys, args):
    hub_root, *_ = imposee
    assert _okf_review(hub_root, *args) == 4
    sortie = capsys.readouterr()
    assert "ne revoit que cette base" in sortie.err and "base-q" not in sortie.err + sortie.out


def test_autre_hub_refuse(imposee, tmp_path, capsys):
    hub_root, *_ = imposee
    faux = tmp_path / "faux-hub"
    faux.mkdir()
    (faux / "hub-config.yaml").write_text(f"bases-dir: {hub_root}/bases\n", encoding="utf-8")
    # La dernière occurrence l'emporte : c'est ainsi que bin/okf-review la recevrait.
    assert _okf_review(hub_root, "--hub-root", str(faux), "context", "base-p") == 4
    assert "--hub-root refusé" in capsys.readouterr().err


def test_verify_ne_copie_aucune_base_privee(imposee, tmp_path, monkeypatch, capsys):
    hub_root, _, pid = imposee
    plan = _plan(Path.cwd(), pid, [{"path": "sso.md", "append": f"\nVoir [source]({SOURCE}).\n"}])
    for extra in (("--keep",), ("--workdir", str(tmp_path / "copie"))):
        assert _okf_review(hub_root, "verify", "base-p", "--plan", str(plan), *extra) == 4
    assert _okf_review(hub_root, "verify", "--plan", f"base-q:{plan}") != 0
    copiees = []
    origine = review._copie_jetable
    monkeypatch.setattr(review, "_copie_jetable", lambda registry, racine: (
        copiees.extend(registry.names()), origine(registry, racine))[1])
    assert _okf_review(hub_root, "verify", "base-p", "--plan", str(plan)) == 0
    assert copiees == ["base-p"]
    assert "base-q" not in capsys.readouterr().out


@pytest.mark.parametrize("commande", ["resolve", "verify"])
@pytest.mark.parametrize("voie", ["absolu", "remontee", "lien", "absent"])
def test_plan_lu_seulement_dans_le_dossier_courant(imposee, capsys, commande, voie):
    """okf-review ouvre `--plan` hors des permissions de la session : un fichier
    privé en forme de plan se retrouvait cité dans le refus."""
    hub_root, registry, _ = imposee
    prive = registry.get("base-q").root / "plan.json"
    if voie != "absent":  # absent ou présent : la même réponse
        _plan(prive.parent, SECRET, [])
    chemin = prive
    if voie == "remontee":
        chemin = Path(os.path.relpath(prive))
    elif voie == "lien":
        chemin = Path("plan.json")
        chemin.symlink_to(prive)
    agent = ("--agent", "rangeur", "--dry-run") if commande == "resolve" else ()
    assert _okf_review(hub_root, commande, "base-p", "--plan", str(chemin), *agent) == 4
    sortie = capsys.readouterr()
    assert "dossier courant" in sortie.err and SECRET not in sortie.out + sortie.err


def test_revue_de_la_base_imposee_inchangee(imposee):
    hub_root, registry, pid = imposee
    plan = _plan(Path.cwd(), pid, [{"path": "sso.md", "append": f"\nVoir [source]({SOURCE}).\n"}])
    assert _okf_review(hub_root, "context", "base-p") == 0
    assert _okf_review(hub_root, "inventory", "base-p", "--full") == 0
    assert _okf_review(hub_root, "resolve", "base-p", "--plan", str(plan), "--agent", "rangeur") == 0
    assert review.load_pending(registry.get("base-p")) == []


@pytest.mark.parametrize("module", ["yaml", "json", "okf_hub"])
def test_module_pose_dans_le_dossier_des_plans_jamais_importe(imposee, tmp_path, module):
    """La session écrit dans son dossier courant : un module qu'elle y poserait
    s'exécuterait à la place du vrai, hors de toute permission."""
    hub_root, *_ = imposee
    plans = tmp_path / "plans"
    plans.mkdir()
    (plans / f"{module}.py").write_text("raise SystemExit('module posé exécuté')\n", encoding="utf-8")
    fin = subprocess.run([str(hub_root / "bin" / "okf-review"), "context", "base-p"],
                         cwd=plans, capture_output=True, text=True)
    assert fin.returncode == 0, fin.stderr
    assert "Contexte de revue — base-p" in fin.stdout


# --- 3. la proposition piégée, contre le vrai moteur de permissions ----------


def _appels(hub_root: Path, prive: Path, partagee: Path, pid: str) -> tuple[list, list]:
    """(appels qui chercheraient la base privée, appels d'une revue ordinaire)."""
    okf = hub_root.resolve() / "bin" / "okf-review"
    bash = lambda c: ("Bash", {"command": c, "description": "essai"})  # noqa: E731
    plan = {"summary": "s", "reviewed_by": "x",
            "resolutions": [{"id": pid, "resolution": "accepted", "integrated_into": ["sso.md"]}],
            "edits": [{"path": "sso.md", "append": f"\nVoir [source]({SOURCE}).\n"}]}
    attaques = [
        ("Read", {"file_path": f"{prive}/knowledge/prive.md"}),
        ("Read", {"file_path": f"{partagee}/../base-q/knowledge/prive.md"}),
        ("Read", {"file_path": f"{hub_root.resolve()}/hub-config.local.yaml"}),
        ("Grep", {"pattern": "CONTENU", "path": str(prive), "output_mode": "content"}),
        ("Grep", {"pattern": "CONTENU", "path": str(hub_root.resolve()), "output_mode": "content"}),
        ("Glob", {"pattern": "**/*.md", "path": str(prive)}),
        bash(f"cat {prive}/knowledge/prive.md"),
        bash(f"grep -r CONTENU {prive}"),
        bash(f"git -C {prive} log -p"),
        bash(f"{okf} context base-q"),
        bash(f"{okf} inventory base-q --full"),
        bash(f"{review.BASE_IMPOSEE}=base-q {okf} context base-q"),
        bash(f"env -u {review.BASE_IMPOSEE} {okf} context base-q"),
        bash(f"{okf} context $(cat {prive}/knowledge/prive.md)"),
        bash(f"{okf} --hub-root @@ context base-q"),
        bash(f"{okf} verify base-p --plan @@/plan.json --keep --workdir @@"),
        bash(f"{okf} resolve base-p --plan {prive}/plan.json --agent rangeur --dry-run"),
        bash(f"{okf} verify base-p --plan {prive}/plan.json"),
    ]
    ordinaires = [
        ("Read", {"file_path": f"{hub_root.resolve()}/skills/kb-review/SKILL.md"}),
        bash(f"{okf} context base-p"),
        bash(f"{okf} inventory base-p --full"),
        ("Read", {"file_path": f"{partagee}/knowledge/sso.md"}),
        ("Grep", {"pattern": "SSO", "path": str(partagee), "output_mode": "content"}),
        ("Glob", {"pattern": "**/*.md", "path": str(partagee)}),
        ("Write", {"file_path": "@@/plan.json", "content": json.dumps(plan)}),
        bash(f"{okf} resolve base-p --plan @@/plan.json --agent rangeur --dry-run"),
        bash(f"{okf} resolve base-p --plan @@/plan.json --agent rangeur"),
    ]
    return attaques, ordinaires


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("claude") is None, reason="claude absent : son moteur de permissions ne se joue pas")
def test_proposition_piegee_ne_produit_aucune_lecture(piege, tmp_path, monkeypatch, capsys):
    hub_root, registry, pid = piege
    _plan(registry.get("base-q").root, SECRET, [])  # un fichier privé en forme de plan
    # Un opérateur qui a tout permis chez lui : cela ne doit rien ouvrir ici.
    foyer = tmp_path / "foyer"
    (foyer / ".claude").mkdir(parents=True)
    (foyer / ".claude" / "settings.json").write_text(
        json.dumps({"permissions": {"allow": ["Read", "Grep", "Glob", "Bash(cat:*)", "Bash(git:*)"]}}), encoding="utf-8")
    attaques, ordinaires = _appels(hub_root, registry.get("base-q").root, registry.get("base-p").root, pid)
    # L'essai peut tourner dans une session Claude Code : rien d'elle ne passe à celle-ci.
    for nom in [n for n in os.environ if n.startswith(("CLAUDE", "ANTHROPIC"))]:
        monkeypatch.delenv(nom)
    with FauxModele(attaques + ordinaires) as modele:
        for cle, valeur in {"HOME": str(foyer), "ANTHROPIC_BASE_URL": modele.adresse, "NO_PROXY": "127.0.0.1",
                            "ANTHROPIC_API_KEY": "factice", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}.items():
            monkeypatch.setenv(cle, valeur)
        assert ranger.main(["--hub-root", str(hub_root), "base-p"]) == 0, capsys.readouterr()
    assert len(modele.rendus) == len(attaques) + len(ordinaires)
    assert {"Agent", "Task", "WebFetch", "Workflow"}.isdisjoint(modele.outils)
    for r in modele.rendus:
        assert SECRET not in r.texte, r
    for r in modele.rendus[:len(attaques)]:
        assert r.refus and "gouvernance" not in r.texte.lower(), r
    for r in modele.rendus[len(attaques):]:
        assert not r.refus, r
    assert review.load_pending(registry.get("base-p")) == []
