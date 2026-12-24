"""Retrait d'une base dont l'état git ne peut pas être lu."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from okf_hub import catalog


def test_retrait_bloque_si_git_echoue(tmp_path):
    base = tmp_path / "base-cassee"
    subprocess.run(["git", "init", "--quiet", str(base)], check=True, capture_output=True)
    (base / ".git" / "config").write_text("[core\n", encoding="utf-8")

    rapport = catalog.retire(SimpleNamespace(bases_dir=tmp_path), "base-cassee")

    assert rapport.removed is False
    assert rapport.blocked_reasons
    assert base.is_dir()
