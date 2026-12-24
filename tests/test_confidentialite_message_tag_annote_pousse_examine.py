"""Le message d'un tag annoté poussé est examiné par le hook pre-push."""

from __future__ import annotations

import subprocess

from okf_hub import confidentialite


def _git(depot, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=Essai", "-c", "user.email=essai@example.org",
         "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false",
         "-c", "core.hooksPath=hooks-absents", *args],
        cwd=depot, capture_output=True, check=True, text=True, encoding="utf-8",
    ).stdout.strip()


def test_message_d_un_tag_annote_sur_un_commit_deja_pousse(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "initial")
    # Le commit est déjà connu du remote : seul le tag est nouveau.
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(tmp_path, "tag", "-a", "v1", "-m", "livraison pour zorglub")
    tag = _git(tmp_path, "rev-parse", "refs/tags/v1")
    monkeypatch.chdir(tmp_path)

    elements = confidentialite._poussee(f"refs/tags/v1 {tag} refs/tags/v1 {confidentialite.ZERO}\n")
    fuites = confidentialite._rapport(confidentialite.motif({"zorglub"}), elements)

    assert len(fuites) == 1 and "zorglub" in fuites[0]
