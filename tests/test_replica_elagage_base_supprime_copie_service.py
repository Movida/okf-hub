"""L'élagage d'une base ne touche pas aux copies d'une base homonyme préfixée."""

from __future__ import annotations

import importlib
from importlib import metadata

import pytest


def _charger_replica():
    """`server` lit la version du paquet à l'import : factice si le paquet n'est pas installé."""
    vraie = metadata.version

    def version(nom):
        try:
            return vraie(nom)
        except metadata.PackageNotFoundError:
            if nom != "okf-hub":
                raise
            return "0.0.0"

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(metadata, "version", version)
        return importlib.import_module("okf_hub.replica")


def test_elaguer_epargne_la_base_homonyme_prefixee(tmp_path):
    replica = _charger_replica()
    voisines = ["projet-2-20250101T000000000000Z", "projet-2-20250102T000000000000Z"]
    miennes = [
        "projet-20250101T000000000000Z",
        "projet-20250102T000000000000Z",
        "projet-20250103T000000000000Z",
    ]
    for nom in voisines + miennes:
        (tmp_path / nom).mkdir()

    replica._elaguer(tmp_path, "projet", 2)

    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(voisines + miennes[1:])
