"""`retire` ne doit jamais supprimer autre chose qu'une base sous `bases/`."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from okf_hub import catalog


@pytest.mark.parametrize("nom", ["", ".", "..", ".copies", "une-base/"])
def test_retire_refuse_un_nom_qui_n_est_pas_une_base(tmp_path, monkeypatch, nom):
    # git ne doit pas remonter jusqu'à un dépôt englobant le dossier temporaire.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    bases = tmp_path / "hub" / "bases"
    fiche = bases / "une-base" / "fiche.md"
    fiche.parent.mkdir(parents=True)
    (bases / ".copies").mkdir()
    fiche.write_text("contenu", encoding="utf-8")

    refus = None
    try:
        catalog.retire(SimpleNamespace(bases_dir=bases), nom)
    except (catalog.CatalogError, OSError) as exc:
        refus = exc

    assert fiche.is_file()
    assert isinstance(refus, catalog.CatalogError)
