"""La réécriture de la config Claude Desktop conserve les permissions de l'original."""

from __future__ import annotations

import os
import stat
import sys

import pytest

from okf_hub import setup_cmd


@pytest.mark.skipif(sys.platform.startswith("win"), reason="permissions POSIX")
@pytest.mark.parametrize("mode", [0o600, 0o640])
def test_reecriture_conserve_le_mode(tmp_path, mode):
    chemin = tmp_path / "claude_desktop_config.json"
    chemin.write_text('{"mcpServers": {"autre": {"env": {"TOKEN": "x"}}}}', encoding="utf-8")
    chemin.chmod(mode)
    ancien = os.umask(0o022)
    try:
        setup_cmd._write_claude_desktop_entry(chemin, "python", tmp_path)
    finally:
        os.umask(ancien)
    assert stat.S_IMODE(chemin.stat().st_mode) == mode
