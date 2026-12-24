"""Un plan qui combine `append` et `section` doit être refusé, pas ajouté en fin de fichier."""

from __future__ import annotations

import pytest

from okf_hub.errors import INVALID_INPUT, ToolError
from okf_hub.review import parse_plan


def _plan(edit):
    return {
        "summary": "ajout d'une limite",
        "reviewed_by": "relecteur",
        "resolutions": [{"id": "p-1", "resolution": "accepted"}],
        "edits": [edit],
    }


def test_append_avec_section_est_refuse():
    with pytest.raises(ToolError) as exc:
        parse_plan(_plan({"path": "x.md", "section": "Limites", "append": "- cas Y"}))
    assert exc.value.code == INVALID_INPUT
    assert "section" in exc.value.message
