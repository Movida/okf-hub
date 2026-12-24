"""Confinement des liens symboliques de fichier dans `Base.iter_documents` (§ 5.3)."""

from __future__ import annotations

from types import SimpleNamespace

from okf_hub.registry import Base


def test_lien_de_fichier_sortant_hors_du_corpus(tmp_path):
    racine = tmp_path.resolve() / "bundle"
    corpus = racine / "corpus"
    corpus.mkdir(parents=True)
    secret = tmp_path.resolve() / "secret"
    secret.write_text("confidentiel", encoding="utf-8")
    (corpus / "reel.md").write_text("# Reel\n", encoding="utf-8")
    (corpus / "interne.md").symlink_to(corpus / "reel.md")
    (corpus / "note.md").symlink_to(secret)
    base = Base(
        manifest=SimpleNamespace(name="b", corpus_dir=corpus),
        root=racine,
        dir_name="bundle",
    )

    assert [base.rel_path(p) for p in base.iter_documents()] == ["interne.md", "reel.md"]
