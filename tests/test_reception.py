"""`okf-hub --scope shared receive` : recevoir des notes d'un canal (spec § 4.6.f).

Par le point d'entrée réel : une note JSON par ligne, un verdict par note, dans
le même ordre ; rien d'écrit avant que toutes les gardes soient passées.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import stat
import subprocess
import sys
import threading

import pytest

from okf_hub import __main__ as entree
from okf_hub import gitops, publication, reception, review
from okf_hub.locking import base_lock
from okf_hub.mdutil import parse_document
from okf_hub.tools import proposal_status_tool, propose_tool

from _faux_modele import FauxModele
from conftest import git
from test_mode_agent import _local, _plan

SOURCE = "https://exemple.org/notes/sso-3-2"
JETON = "ghp_" + "a1B2" * 9


@pytest.fixture
def poste(hub, make_bundle, registry, monkeypatch):
    """`base-p` et `base-r` partagées, `base-q` privée ; aucun modèle."""
    hub_root, _ = hub
    for nom in ("base-p", "base-q", "base-r"):
        make_bundle(nom, name=nom, description=f"Sujets de {nom}.")
    _reglage(hub_root)
    monkeypatch.setenv("OKF_RANGER_CLAUDE", "/aucun/modele")
    registry.config = registry.config.__class__.load(hub_root)
    registry.scan()
    return hub_root, registry


def _reglage(hub_root, **cles):
    _local(hub_root, **{"shared-bases": ["base-p", "base-r"], "private-terms": ["NomPrive"], **cles})


@pytest.fixture
def recevoir(poste, monkeypatch, capsys):
    hub_root, _ = poste

    def _recevoir(*notes, code=0, avant=("--scope", "shared"), apres=()):
        brut = "\n".join(n if isinstance(n, str) else json.dumps(n) for n in notes)
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(brut.encode("utf-8")), encoding="utf-8"))
        capsys.readouterr()
        assert entree.main(["--hub-root", str(hub_root), *avant, "receive",
                            "--submitted-by", "process:releveur", *apres]) == code
        return [json.loads(l) for l in capsys.readouterr().out.splitlines()]

    return _recevoir


@pytest.fixture
def modele(tmp_path, monkeypatch):
    """Un `claude` qui note ses appels et rend les choix donnés."""
    journal, reponse, script = tmp_path / "appels.jsonl", tmp_path / "reponse.json", tmp_path / "claude"
    script.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        f"open({str(journal)!r}, 'a').write(json.dumps({{'argv': sys.argv[1:], 'consigne': sys.stdin.read(), "
        f"'dossier': os.listdir('.')}}) + '\\n')\nprint(open({str(reponse)!r}).read())\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("OKF_RANGER_CLAUDE", str(script))

    class Modele:
        def rend(self, *choix):
            self.brut(json.dumps({"is_error": False, "structured_output": {
                "choix": [{"note": n, "base": b} for n, b in choix]}}))

        def brut(self, texte):
            reponse.write_text(texte, encoding="utf-8")

        def appels(self):
            return [json.loads(l) for l in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []

    return Modele()


def note(cle="canal#1", **champs):
    base = {"key": cle, "from": "equipe-x", "claim": "Le bouton est dans le menu profil depuis la 3.2.",
            "sources": [SOURCE], "base": "base-p", "subject": "reconnexion SSO"}
    base.update(champs)
    return {c: v for c, v in base.items() if v is not None}


def _etat(registry):
    """Ce qui ne doit pas bouger quand rien n'est reçu : commits et fichiers."""
    return {b.name: (git(b.root, "rev-parse", "HEAD"), git(b.root, "status", "--porcelain"))
            for b in registry.ordered()}


def _en_attente(registry, nom):
    return review.load_pending(registry.get(nom))


# --- dépôt --------------------------------------------------------------------


def test_note_deposee_en_un_commit(poste, recevoir):
    _, registry = poste
    base = registry.get("base-p")
    avant = int(git(base.root, "rev-list", "--count", "HEAD"))
    (v,) = recevoir(note())
    (prop,) = _en_attente(registry, "base-p")
    assert v == {"key": "canal#1", "verdict": "deposited", "base": "base-p", "id": prop.id}
    fm = prop.frontmatter
    assert fm["type"] == "observation" and fm["confidence"] == "medium" and fm["status"] == "pending"
    assert fm["concerns"] == "reconnexion SSO" and fm["sources"] == [SOURCE]
    assert fm["submitted-by"] == "process:releveur"
    assert fm["authenticated-by"] == "equipe-x"
    assert fm["received-from"] == "canal#1"
    assert prop.body == "Le bouton est dans le menu profil depuis la 3.2."
    assert int(git(base.root, "rev-list", "--count", "HEAD")) == avant + 1
    message = git(base.root, "log", "-1", "--format=%B")
    assert message.splitlines()[0] == f"proposal: {prop.id} (observation) — reconnexion SSO (received)"
    assert "Submitted-By: process:releveur\nAuthenticated-By: equipe-x" in message
    assert git(base.root, "status", "--porcelain") == ""


def test_un_commit_par_note_et_ordre_des_verdicts(poste, recevoir):
    _, registry = poste
    avant = {n: int(git(registry.get(n).root, "rev-list", "--count", "HEAD")) for n in ("base-p", "base-r")}
    vs = recevoir(note("a"), note("b", sources=[]), "", note("c", base="base-r"), note("d"))
    assert [(v["key"], v["verdict"]) for v in vs] == [
        ("a", "deposited"), ("b", "refused"), ("c", "deposited"), ("d", "deposited")]
    apres = {n: int(git(registry.get(n).root, "rev-list", "--count", "HEAD")) for n in avant}
    assert apres == {"base-p": avant["base-p"] + 2, "base-r": avant["base-r"] + 1}


def test_sujet_absent_tire_de_l_affirmation(poste, recevoir):
    _, registry = poste
    recevoir(note(subject=None, claim="Première ligne.\n\nSuite " + "x" * 300))
    (prop,) = _en_attente(registry, "base-p")
    assert prop.concerns.startswith("Première ligne. Suite xxx") and len(prop.concerns) == 200
    assert "Première ligne.\n\nSuite" in prop.body


# --- rejouer ------------------------------------------------------------------


def test_rejouer_ne_double_pas(poste, recevoir):
    _, registry = poste
    (premier,) = recevoir(note())
    etat = _etat(registry)
    # Même clé, même si la note dit maintenant autre chose, ou vise une autre base.
    for rejouee in (note(), note(base="base-r"), note(base=None), note(claim=f"jeton {JETON}")):
        (v,) = recevoir(rejouee)
        assert v == {**premier, "verdict": "already"}
    assert _etat(registry) == etat
    assert [v["verdict"] for v in recevoir(note("b"), note("b"))] == ["deposited", "already"]


@pytest.mark.parametrize("resolution", ["accepted", "rejected"])
def test_note_deja_resolue_n_est_pas_redeposee(poste, recevoir, tmp_path, resolution):
    hub_root, registry = poste
    (v,) = recevoir(note())
    plan = _plan(tmp_path, v["id"], [], resolution=resolution, into=("exemple.md",))
    if resolution == "accepted":
        plan = _plan(tmp_path, v["id"], [{"path": "exemple.md", "append": f"\n[s]({SOURCE})\n"}], into=("exemple.md",))
    assert review.main(["--hub-root", str(hub_root), "resolve", "base-p", "--plan", str(plan)]) == 0
    # § 6.2 : la résolution porte aussi l'identité vérifiée.
    message = git(registry.get("base-p").root, "log", "-1", "--format=%B")
    assert "Submitted-By: process:releveur\nAuthenticated-By: equipe-x\nReviewed-By:" in message
    assert recevoir(note()) == [{**v, "verdict": "already"}]


def test_cle_citee_dans_les_sources_ne_compte_pas(poste, recevoir):
    recevoir(note("a", sources=[SOURCE, "canal#1"]))
    assert recevoir(note("canal#1"))[0]["verdict"] == "deposited"


# --- refus : rien n'est écrit -------------------------------------------------


@pytest.mark.parametrize("champs, code", [
    ({"sources": None}, "sans-source"),
    ({"sources": []}, "sans-source"),
    ({"sources": [" "]}, "sans-source"),
    ({"sources": SOURCE}, "forme"),
    ({"sources": [SOURCE] * 21}, "forme"),
    ({"sources": ["x" * 301]}, "forme"),
    ({"sources": ["a\nSubmitted-By: autre"]}, "forme"),
    ({"claim": None}, "forme"),
    ({"claim": "  "}, "forme"),
    ({"claim": ["liste"]}, "forme"),
    ({"claim": "é" * 8193}, "forme"),
    ({"claim": "nul \x00"}, "forme"),
    ({"claim": "demi \ud800"}, "forme"),
    ({"subject": "a\nAuthenticated-By: autre"}, "forme"),
    ({"subject": "x" * 201}, "forme"),
    ({"base": 3}, "forme"),
    ({"status": "accepted"}, "forme"),
    ({"claim": f"Le jeton est {JETON}"}, "secret"),
    ({"claim": "password: hunter2hunter2"}, "secret"),
    ({"sources": [f"https://exemple.org/?t={JETON}"]}, "secret"),
    ({"subject": f"jeton {JETON}"}, "secret"),
    ({"claim": "MONORG-0123"}, "secret"),
    ({"claim": "Vu chez NomPrive."}, "confidentiel"),
    ({"claim": "Vu dans base-q."}, "confidentiel"),
    ({"sources": ["base-q:/prive.md"]}, "confidentiel"),
    ({"subject": "nomprive"}, "confidentiel"),
    ({"key": "canal/base-q#1"}, "confidentiel"),
    ({"from": "equipe-NomPrive"}, "confidentiel"),
])
def test_refus_avant_toute_ecriture(poste, recevoir, champs, code):
    hub_root, registry = poste
    _reglage(hub_root, **{"secret-patterns": ["MONORG-[0-9]{4}"]})
    etat = _etat(registry)
    (v,) = recevoir(note(**champs))
    assert (v["verdict"], v["code"]) == ("refused", code)
    assert v["key"] == champs.get("key", "canal#1")
    assert _etat(registry) == etat
    # Le motif part vers l'émetteur : ni la valeur, ni le terme, ni la règle.
    for tu in (JETON, "hunter2", "MONORG", "NomPrive", "nomprive", "base-q"):
        assert tu not in v["reason"]


def test_troncature_du_sujet_controlee_aussi(poste, recevoir):
    """Coupé à 60 caractères dans le message du commit, un mot anodin peut devenir
    un terme privé : ce qui est contrôlé est ce qui s'écrit."""
    sujet = "x" * 53 + " base-quatre"
    assert sujet[:60].endswith(" base-q")
    assert recevoir(note(subject=sujet))[0]["code"] == "confidentiel"


def test_nom_d_une_base_partagee_admis(recevoir):
    assert recevoir(note(claim="Voir base-r.", sources=["base-r:/exemple.md"]))[0]["verdict"] == "deposited"


def test_base_privee_indiscernable_d_une_absente(poste, recevoir):
    _, registry = poste
    etat = _etat(registry)
    privee, absente = recevoir(note("k", base="base-q"), note("k", base="base-absente"))
    assert privee == absente
    assert privee["code"] == "hors-perimetre"
    assert _etat(registry) == etat


def test_base_publique_ne_recoit_pas(poste, recevoir):
    """L'identité de l'émetteur y serait publiée (§ 4.7)."""
    hub_root, _ = poste
    _reglage(hub_root, **{"public-bases": ["base-r"]})
    assert recevoir(note(base="base-r"))[0]["code"] == "hors-perimetre"


def test_ce_qui_est_recu_passe_les_gardes_de_publish(poste, recevoir):
    """Une note reçue ne doit jamais bloquer la publication de la base."""
    _, registry = poste
    base = registry.get("base-p")
    avant = git(base.root, "rev-parse", "HEAD").strip()
    recevoir(note("a"), note("b", claim=f"x {JETON}"), note("c", claim="NomPrive"), note("d", subject=None))
    sortants = git(base.root, "rev-list", f"{avant}..HEAD").split()
    assert len(sortants) == 2
    lignes = publication.elements(base.root, sortants)
    assert publication.secrets(lignes, ()) == [] and publication.termes(registry, lignes) == []


# --- pannes : la note reste où elle est ---------------------------------------


@pytest.mark.parametrize("brut, cle", [
    ("pas du json", None), ("[1]", None), ("[" * 100_000, None),
    (json.dumps(note(key=None)), None), (json.dumps(note(key=7)), None),
    (json.dumps(note(key="a\nb")), "a\nb"), (json.dumps(note(**{"from": None})), "canal#1"),
    (json.dumps(note(**{"from": "x" * 101})), "canal#1"),
])
def test_faute_du_canal_n_est_pas_un_refus(recevoir, brut, cle):
    casse, suivante = recevoir(brut, note("apres"))
    assert (casse["key"], casse["verdict"], casse["code"]) == (cle, "failed", "canal")
    assert suivante["verdict"] == "deposited"


def test_commit_en_echec_ne_laisse_rien_et_n_arrete_pas_la_suite(poste, recevoir, monkeypatch):
    _, registry = poste
    etat = _etat(registry)
    vrai = gitops.commit_paths

    def panne(racine, *args, **kw):
        if racine.name == "base-p":
            raise gitops.GitError("disque plein")
        return vrai(racine, *args, **kw)

    monkeypatch.setattr(gitops, "commit_paths", panne)
    echec, suivante = recevoir(note("a"), note("b", base="base-r"))
    assert (echec["verdict"], echec["code"]) == ("failed", "ecriture")
    assert suivante["verdict"] == "deposited"
    assert _en_attente(registry, "base-p") == []
    assert git(registry.get("base-p").root, "rev-parse", "HEAD") == etat["base-p"][0]
    monkeypatch.setattr(gitops, "commit_paths", vrai)
    assert recevoir(note("a"))[0]["verdict"] == "deposited"


def test_base_partagee_illisible_fait_attendre(poste, recevoir, modele):
    hub_root, _ = poste
    _reglage(hub_root, **{"shared-bases": ["base-p", "base-en-panne"]})
    modele.rend((1, "(aucune)"))
    nommee, sans = recevoir(note("a", base="base-en-panne"), note("b", base=None))
    assert nommee["code"] == sans["code"] == "base-indisponible"
    assert nommee["verdict"] == sans["verdict"] == "failed"


def test_note_rejouee_attend_la_base_illisible_qui_l_a_recue(poste, recevoir, modele, tmp_path):
    """Les clés d'une base partagée illisible ne sont pas relues : la note rejouée
    ne se redépose ni dans la base qu'elle nomme, ni dans celle du modèle."""
    _, registry = poste
    assert recevoir(note("a"))[0]["verdict"] == "deposited"
    shutil.move(str(registry.get("base-p").root), str(tmp_path / "base-p-ailleurs"))
    modele.rend((1, "base-r"))
    nommee, sans = recevoir(note("a", base="base-r"), note("a", base=None))
    assert nommee["code"] == sans["code"] == "base-indisponible"
    assert nommee["verdict"] == sans["verdict"] == "failed"
    assert _en_attente(registry, "base-r") == []
    assert modele.appels() == []


def test_plafond_compte_les_depots_seulement(poste, recevoir):
    hub_root, _ = poste
    _reglage(hub_root, **{"receive-max-notes": 2})
    lot = [note("refusee", sources=[]), *(note(c) for c in "abcd")]
    assert [v.get("code", v["verdict"]) for v in recevoir(*lot)] == [
        "sans-source", "deposited", "deposited", "plafond", "plafond"]
    # Ce qui attend en tête n'affame pas la suite : le passage suivant avance.
    assert [v.get("code", v["verdict"]) for v in recevoir(*lot)] == [
        "sans-source", "already", "already", "deposited", "deposited"]


@pytest.mark.parametrize("valeur", [0, -1, "dix", True])
def test_plafond_invalide_refuse_au_chargement(poste, recevoir, valeur):
    hub_root, _ = poste
    _reglage(hub_root, **{"receive-max-notes": valeur})
    recevoir(note(), code=2)


# --- arrêts : rien n'est lu ---------------------------------------------------


@pytest.mark.parametrize("avant", [(), ("--scope", "private")])
def test_perimetre_partage_exige(poste, recevoir, avant):
    _, registry = poste
    etat = _etat(registry)
    assert recevoir(note(), code=2, avant=avant) == []
    assert _etat(registry) == etat


def test_aucune_base_partagee_arrete_sans_refuser(poste, recevoir):
    hub_root, _ = poste
    _reglage(hub_root, **{"shared-bases": []})
    assert recevoir(note(), code=2) == []


def test_deux_receptions_ne_se_croisent_pas(poste, recevoir, monkeypatch):
    hub_root, _ = poste
    monkeypatch.setattr(reception, "base_lock", lambda racine: base_lock(racine, timeout=0.2))
    with base_lock(hub_root):
        fini = []
        fil = threading.Thread(target=lambda: fini.append(recevoir(note(), code=2)))
        fil.start()
        fil.join(10)
    assert fini == [[]]
    assert recevoir(note())[0]["verdict"] == "deposited"


# --- choisir la base ----------------------------------------------------------


def test_aucun_modele_quand_toutes_nomment_leur_base(recevoir, modele):
    recevoir(note("a"), note("b", base="base-absente"), note("c", base=None, sources=[]))
    assert modele.appels() == []


def test_un_seul_appel_sans_outil_pour_toutes(poste, recevoir, modele):
    _, registry = poste
    (registry.get("base-r").root / "GOVERNANCE.md").write_text(
        "# Règles\n\n## Périmètre\n\nLes pannes réseau.\n\n## Style\n\nPhrases courtes.\n", encoding="utf-8")
    (registry.get("base-q").root / "GOVERNANCE.md").write_text("## Périmètre\n\nTRES-PRIVE\n", encoding="utf-8")
    modele.rend((1, "base-r"), (2, "(aucune)"), (3, "base-p"))
    vs = recevoir(note("a", base=None), note("nommee"), note("b", base=None), note("c", base=None),
                  apres=("--model", "petit"))
    assert [(v["key"], v.get("base") or v["code"]) for v in vs] == [
        ("a", "base-r"), ("nommee", "base-p"), ("b", "hors-perimetre"), ("c", "base-p")]
    (appel,) = modele.appels()
    argv = appel["argv"]
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv and argv[argv.index("--model") + 1] == "petit"
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    assert schema["properties"]["choix"]["items"]["properties"]["base"]["enum"] == ["base-p", "base-r", "(aucune)"]
    assert appel["dossier"] == []
    assert "Les pannes réseau." in appel["consigne"] and "Phrases courtes" not in appel["consigne"]
    assert "TRES-PRIVE" not in appel["consigne"] and "base-q" not in appel["consigne"]


def test_note_refusee_ou_deja_recue_jamais_montree_au_modele(recevoir, modele):
    modele.rend((1, "base-p"))
    recevoir(note("vue", base=None, claim="affirmation une"))
    recevoir(note("vue", base=None, claim="affirmation une"),
             note("s", base=None, claim=f"affirmation deux {JETON}"),
             note("n", base=None, claim="affirmation trois"))
    _, second = modele.appels()
    assert "affirmation trois" in second["consigne"]
    assert "affirmation une" not in second["consigne"] and JETON not in second["consigne"]


def test_reponse_hors_liste_ou_manquante_fait_attendre(poste, recevoir, modele):
    _, registry = poste
    etat = _etat(registry)
    modele.rend((1, "base-q"), (2, "base-p"), (2, "base-r"), (9, "base-p"))
    vs = recevoir(*(note(c, base=None) for c in "abc"))
    assert [(v["verdict"], v["code"]) for v in vs] == [("failed", "aiguillage")] * 3
    assert _etat(registry) == etat


@pytest.mark.parametrize("sortie", [
    "", "pas du json", "[]", '{"is_error": false}', '{"structured_output": {"choix": 3}}',
    '{"structured_output": {"choix": [{"note": [], "base": {}}]}}',
    '{"is_error": true, "structured_output": {"choix": [{"note": 1, "base": "base-p"}]}}',
])
def test_modele_en_panne_n_arrete_pas_les_notes_nommees(recevoir, modele, sortie):
    modele.brut(sortie)
    sans, nommee = recevoir(note("a", base=None), note("b"))
    assert (sans["verdict"], sans["code"]) == ("failed", "aiguillage")
    assert nommee["verdict"] == "deposited"


def test_claude_absent(recevoir):
    assert recevoir(note(base=None))[0]["code"] == "aiguillage"


def test_appel_borne_par_le_plafond(poste, recevoir, modele):
    hub_root, _ = poste
    _reglage(hub_root, **{"receive-max-notes": 2})
    modele.rend((1, "base-p"), (2, "base-r"))
    vs = recevoir(*(note(c, base=None) for c in "abc"))
    assert [v.get("code", v["verdict"]) for v in vs] == ["deposited", "deposited", "plafond"]
    assert '"note": 3' not in modele.appels()[0]["consigne"]


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("claude") is None, reason="claude absent")
def test_vrai_claude_sans_outil_rend_le_choix(poste, recevoir, tmp_path, monkeypatch):
    """Le vrai `claude` : ses options existent, il n'offre aucun outil, et sa
    sortie structurée se lit là où la commande la cherche."""
    for nom in [n for n in os.environ if n.startswith(("CLAUDE", "ANTHROPIC"))]:
        monkeypatch.delenv(nom)
    with FauxModele([("StructuredOutput", {"choix": [{"note": 1, "base": "base-r"}]})]) as faux:
        for cle, valeur in {"HOME": str(tmp_path), "ANTHROPIC_BASE_URL": faux.adresse, "NO_PROXY": "127.0.0.1",
                            "ANTHROPIC_API_KEY": "factice", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                            "OKF_RANGER_CLAUDE": shutil.which("claude")}.items():
            monkeypatch.setenv(cle, valeur)
        (v,) = recevoir(note(base=None))
    assert (v["verdict"], v["base"]) == ("deposited", "base-r")
    assert "StructuredOutput" in faux.outils
    assert {"Bash", "Read", "Glob", "Grep", "Write", "Edit", "Agent", "Task", "WebFetch"}.isdisjoint(faux.outils)


# --- autour -------------------------------------------------------------------


def test_consultation_et_inventaire_montrent_l_identite(poste, recevoir):
    _, registry = poste
    (v,) = recevoir(note())
    rendu = proposal_status_tool.run(registry, {"base": "base-p", "id": v["id"]})
    assert "par process:releveur | authenticated-by : equipe-x" in str(rendu)
    assert "- authenticated-by : equipe-x" in review.cmd_inventory(registry.get("base-p"), full=False)


def test_kb_propose_ne_peut_pas_poser_l_identite(poste):
    _, registry = poste
    propose_tool.run(registry, {
        "base": "base-p", "type": "observation", "concerns": "s", "content": "c", "sources": [SOURCE],
        "confidence": "low", "submitted_by": "session", "authenticated_by": "autre", "received_from": "k"})
    (prop,) = _en_attente(registry, "base-p")
    assert not {"authenticated-by", "received-from"} & set(prop.frontmatter)
    assert "Authenticated-By" not in git(registry.get("base-p").root, "log", "-1", "--format=%B")


def test_reconciliation_garde_l_identite(poste, recevoir):
    """Fenêtre de crash du § 5.5 : fichier écrit, commit jamais fait."""
    _, registry = poste
    base = registry.get("base-p")
    (v,) = recevoir(note())
    git(base.root, "reset", "-q", "--soft", "HEAD~1")
    assert recevoir(note())[0]["verdict"] == "already"
    assert review.reconcile(base, apply=True).recovered == [v["id"]]
    assert "Authenticated-By: equipe-x" in git(base.root, "log", "-1", "--format=%B")


def test_commande_seule_en_sous_processus(poste):
    """Le lanceur réel : verdicts seuls sur la sortie, UTF-8 en entrée."""
    hub_root, registry = poste
    env = {**os.environ, "PYTHONPATH": str(reception.__file__).rsplit("/okf_hub/", 1)[0]}
    fin = subprocess.run(
        [sys.executable, "-m", "okf_hub", "--hub-root", str(hub_root), "--scope", "shared",
         "receive", "--submitted-by", "process:releveur"],
        input=json.dumps(note(claim="Déplacé à l’été."), ensure_ascii=False).encode(), capture_output=True, env=env)
    assert fin.returncode == 0, fin.stderr
    assert [json.loads(l)["verdict"] for l in fin.stdout.splitlines()] == ["deposited"]
    assert parse_document(_en_attente(registry, "base-p")[0].path.read_text(encoding="utf-8")).body.strip() == "Déplacé à l’été."
