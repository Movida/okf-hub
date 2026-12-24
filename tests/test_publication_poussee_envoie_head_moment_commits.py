"""La publication n'envoie que les commits contrôlés, même si HEAD avance pendant l'analyse."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from okf_hub import publication


def _git(racine, *args):
    return subprocess.run(
        ["git", "-C", str(racine), *args], capture_output=True, text=True, check=True,
    ).stdout.strip()


def _commit(racine, nom):
    (racine / nom).write_text(nom + "\n", encoding="utf-8")
    _git(racine, "add", nom)
    _git(racine, "commit", "-q", "-m", nom)
    return _git(racine, "rev-parse", "HEAD")


def test_commit_concurrent_non_pousse(tmp_path, monkeypatch):
    racine = tmp_path / "base"
    replique = tmp_path / "replique.git"
    crochets = tmp_path / "crochets"
    for dossier in (racine, replique, crochets):
        dossier.mkdir()
    _git(replique, "init", "-q", "--bare")
    _git(racine, "init", "-q")
    _git(racine, "symbolic-ref", "HEAD", "refs/heads/main")
    for cle, valeur in (
        ("user.name", "Essai"), ("user.email", "essai@example.org"),
        ("commit.gpgsign", "false"), ("core.hooksPath", str(crochets)),
    ):
        _git(racine, "config", cle, valeur)
    _git(racine, "remote", "add", "replique", str(replique))
    _commit(racine, "a.md")
    _git(racine, "push", "-q", "replique", "main")
    controle = _commit(racine, "b.md")

    config = SimpleNamespace(
        shared_bases=("base",), publish_remote="replique",
        bases_dir=tmp_path, secret_patterns=(),
    )
    config.with_scope = lambda scope: config
    registre = SimpleNamespace(
        config=config, bases={"base": SimpleNamespace(root=racine)}, scan=lambda: None,
    )
    monkeypatch.setattr(publication, "Registry", lambda cfg: registre)
    monkeypatch.setattr(publication.hublog, "info", lambda *a, **k: None)

    def termes_puis_commit_concurrent(registry, lignes):
        _commit(racine, "c.md")
        return []

    monkeypatch.setattr(publication, "termes", termes_puis_commit_concurrent)

    bilan = publication.publier(config, "base")

    assert bilan.commits == [controle]
    assert _git(replique, "rev-parse", "refs/heads/main") == controle
