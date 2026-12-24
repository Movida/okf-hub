"""La garde de publication doit lire les chemins accentués en clair."""

from __future__ import annotations

import subprocess

from okf_hub.publication import elements


def test_chemin_accentue_lu_en_clair(tmp_path):
    def git(*args):
        return subprocess.run(
            ["git", "-C", str(tmp_path), *args], capture_output=True, text=True,
            encoding="utf-8", check=True,
        ).stdout

    git("init", "--quiet")
    git("config", "user.name", "Essai")
    git("config", "user.email", "essai@example.org")
    git("config", "commit.gpgsign", "false")
    git("config", "core.hooksPath", "absent")
    git("config", "core.quotePath", "true")
    (tmp_path / "hélène.md").write_text("contenu neutre\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "--quiet", "-m", "ajout")
    sha = git("rev-parse", "HEAD").strip()

    chemins = [l.texte for l in elements(tmp_path, [sha]) if l.ou.endswith("(chemin)")]

    assert chemins == ["hélène.md"]
