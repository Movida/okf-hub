"""okf-ranger : une proposition arrivée pendant la session doit être examinée ensuite."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from okf_hub import ranger


@pytest.mark.parametrize("pendant", ["depot", "modification", "regle"])
def test_proposition_non_vue_relance_une_session(tmp_path, monkeypatch, pendant):
    racine = tmp_path / "base"
    attente = racine / "pending"
    attente.mkdir(parents=True)
    (attente / "p1.md").write_text("une", encoding="utf-8")
    config = SimpleNamespace(hub_root=tmp_path, agent_review=["b"], shared_bases=frozenset(),
                             ranger_min_pending=1, ranger_max_wait_hours=24)
    registre = SimpleNamespace(config=config, scan=lambda: None,
                               get=lambda nom: SimpleNamespace(root=racine))
    sessions = []

    def session(cmd, **kwargs):
        sessions.append(cmd)
        if len(sessions) == 1:
            cible = {"depot": attente / "p2.md", "modification": attente / "p1.md",
                     "regle": racine / "GOVERNANCE.md"}[pendant]
            cible.write_text("arrivée pendant la session", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setenv("OKF_RANGER_CLAUDE", "claude-factice")
    monkeypatch.setattr(ranger, "_registry", lambda hub: registre)
    monkeypatch.setattr(ranger.agent, "reviewed_by", lambda ident: ident)
    monkeypatch.setattr(ranger.agent, "exiger_deux_cles", lambda base, config: None)
    monkeypatch.setattr(ranger.hublog, "info", lambda message: None)
    monkeypatch.setattr(ranger, "load_pending", lambda base: [
        SimpleNamespace(path=p, submitted_at="2026-01-01T00:00:00Z") for p in sorted(attente.iterdir())])
    monkeypatch.setattr(ranger.subprocess, "run", session)

    assert ranger.main([]) == 0
    assert ranger.main([]) == 0
    assert len(sessions) == 2
    # La seconde session a tout vu et rien n'a bougé : pas de troisième.
    assert ranger.main([]) == 0
    assert len(sessions) == 2
