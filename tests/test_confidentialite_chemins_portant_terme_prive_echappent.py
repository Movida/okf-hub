"""Les hooks examinent aussi les chemins que le diff ne montre pas en `+++ b/`, et
les contenus qu'il omet ou qu'un découpage en lignes perdrait."""

import io
import subprocess
import sys
from types import SimpleNamespace

import pytest

from okf_hub import confidentialite as conf


def git(*args):
    return subprocess.run(
        ["git", "-c", "user.name=Essai", "-c", "user.email=essai@example.org",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=absent", *args],
        capture_output=True, check=True, text=True, encoding="utf-8",
    ).stdout.strip()


@pytest.fixture
def depot(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Le vrai `__main__` exige le paquet installé ; le hook n'en tire que la racine.
    monkeypatch.setitem(sys.modules, "okf_hub.__main__",
                        SimpleNamespace(_default_hub_root=lambda: tmp_path))
    monkeypatch.setattr(conf.HubConfig, "load", lambda *a, **k: SimpleNamespace(log_file=None))
    monkeypatch.setattr(conf.hublog, "configure", lambda *a, **k: None)
    monkeypatch.setattr(conf, "Registry", lambda config: SimpleNamespace(scan=lambda: None))
    monkeypatch.setattr(conf, "termes_prives", lambda registry: frozenset({"zorglub"}))
    git("init", "-q")
    (tmp_path / "note.md").write_text("contenu neutre\n", encoding="utf-8")
    git("add", "note.md")
    git("commit", "-q", "-m", "initial")
    return tmp_path


def test_renommage_pur_refuse_au_commit(depot):
    git("mv", "note.md", "zorglub.md")
    assert conf.main(["index"]) == 1


def test_fichier_vide_accentue_refuse_a_la_poussee(depot, monkeypatch):
    avant = git("rev-parse", "HEAD")
    (depot / "zorglub-é.txt").write_bytes(b"")
    git("add", "-A")
    git("commit", "-q", "-m", "ajout")
    apres = git("rev-parse", "HEAD")
    ligne = f"refs/heads/main {apres} refs/heads/main {avant}\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(ligne))
    assert conf.main(["poussee"]) == 1


CONTENUS = [
    b"\x00\x01 zorglub",             # git le tient pour binaire
    b"\xff\xfe\x00 zorglub",
    b"avant\rzorglub\r\n",           # un retour chariot isolé
    "avant\u2028zorglub\n".encode(),
    b"++ zorglub\n",                 # `+++ zorglub` dans le diff
]


@pytest.mark.parametrize("contenu", CONTENUS)
def test_aucun_contenu_n_echappe_au_commit(depot, contenu, capsys):
    (depot / "piece.bin").write_bytes(contenu)
    git("add", "-A")
    assert conf.main(["index"]) == 1
    assert "piece.bin : « zorglub »" in capsys.readouterr().err


@pytest.mark.parametrize("contenu", CONTENUS)
def test_aucun_contenu_n_echappe_a_la_poussee(depot, contenu, monkeypatch):
    avant = git("rev-parse", "HEAD")
    (depot / "piece.bin").write_bytes(contenu)
    (depot / ".gitattributes").write_text("*.bin binary\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "ajout")
    ligne = f"refs/heads/main {git('rev-parse', 'HEAD')} refs/heads/main {avant}\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(ligne))
    assert conf.main(["poussee"]) == 1


def test_un_fichier_binaire_neutre_passe(depot):
    (depot / "image.png").write_bytes(bytes(range(256)) * 64)
    git("add", "-A")
    assert conf.main(["index"]) == 0
