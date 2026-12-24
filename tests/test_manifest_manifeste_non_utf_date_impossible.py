"""Un manifeste illisible ou à date impossible lève ManifestError (§ 3.3)."""

from __future__ import annotations

import pytest

from okf_hub.manifest import MANIFEST_FILENAME, ManifestError, load_manifest


@pytest.mark.parametrize(
    "contenu",
    [
        "title: Base de données\n".encode("latin-1"),
        b"version: 2026-02-30\n",
    ],
    ids=["latin-1", "date-impossible"],
)
def test_manifeste_invalide_leve_manifest_error(tmp_path, contenu):
    (tmp_path / MANIFEST_FILENAME).write_bytes(contenu)
    erreur = None
    try:
        load_manifest(tmp_path)
    except Exception as exc:
        erreur = exc
    assert isinstance(erreur, ManifestError), repr(erreur)
