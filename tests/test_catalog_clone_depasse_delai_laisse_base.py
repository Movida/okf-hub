"""Un clone interrompu par le délai ne laisse pas de base partielle."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from okf_hub import catalog


def test_clone_hors_delai_ne_laisse_rien(tmp_path, monkeypatch):
    config = SimpleNamespace(bases_dir=tmp_path / "bases")
    cible = config.bases_dir / "lente"
    entrees = {"lente": catalog.CatalogEntry(name="lente", url="https://example.invalid/lente.git")}

    def clone_interrompu(cmd, **kwargs):
        (cible / ".git").mkdir(parents=True)
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(catalog.subprocess, "run", clone_interrompu)

    erreur = None
    try:
        catalog.import_entry(config, entrees, "lente")
    except Exception as exc:
        erreur = exc

    assert not cible.exists()
    assert isinstance(erreur, catalog.CatalogError)
