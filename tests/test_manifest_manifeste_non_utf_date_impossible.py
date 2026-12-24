"""Un manifeste illisible ou à date impossible lève ManifestError (§ 3.3), et la
même date dans un document, un catalogue ou une fusion ne fait rien tomber."""

from __future__ import annotations

import pytest

from okf_hub import catalog
from okf_hub.errors import INVALID_INPUT, ToolError
from okf_hub.frontmatter import merge_frontmatter
from okf_hub.manifest import MANIFEST_FILENAME, ManifestError, load_manifest
from okf_hub.tools import list_tool, read_tool, search_tool

DATE_IMPOSSIBLE = "---\ntitle: Fiche\nlast-verified: 2026-02-30\n---\n\n# Fiche\n\nzorglub\n"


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


def test_une_date_impossible_ne_rend_pas_la_base_illisible(make_bundle, registry):
    make_bundle("base-x", name="base-x", git_init=False).doc("fiche.md", DATE_IMPOSSIBLE).init_git()
    registry.scan()
    assert "base-x" in list_tool.run(registry, {})
    assert "zorglub" in read_tool.run(registry, {"base": "base-x", "path": "fiche.md"})
    assert "fiche.md" in search_tool.run(registry, {"base": "base-x", "query": "zorglub"})


def test_une_date_impossible_refuse_la_fusion_sans_trace():
    with pytest.raises(ToolError) as exc:
        merge_frontmatter(DATE_IMPOSSIBLE, {"title": "Autre"})
    assert exc.value.code == INVALID_INPUT
    # Écrite par une fusion, elle reste le texte demandé.
    assert "'2026-02-30'" in merge_frontmatter("# Fiche\n", {"last-verified": "2026-02-30"})


def test_un_catalogue_a_date_impossible_est_ignore(tmp_path):
    chemin = catalog.path(tmp_path)
    chemin.parent.mkdir(parents=True)
    chemin.write_text("base-x: 2026-02-30\n", encoding="utf-8")
    assert catalog.load(tmp_path) == {}
