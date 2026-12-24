"""La facette Provenance lie chaque valeur au champ qui la porte."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace


def _charger_explorer(monkeypatch):
    # `_repartition` n'a besoin ni du rendu ni des gabarits (ni donc de leurs dépendances).
    for nom, attributs in (
        ("okf_hub.lecture.rendu", ("ancre",)),
        ("okf_hub.web.commun", ("SUGGESTIONS_MAX", "Requete", "page_demandee", "url_page")),
    ):
        module = ModuleType(nom)
        for attribut in attributs:
            setattr(module, attribut, None)
        monkeypatch.setitem(sys.modules, nom, module)
    dossier = Path(importlib.util.find_spec("okf_hub.web").submodule_search_locations[0])
    spec = importlib.util.spec_from_file_location("okf_hub.web._explorer_essai", dossier / "explorer.py")
    explorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(explorer)
    return explorer


def _modele(nom_champ):
    profil = SimpleNamespace(
        facettes={},
        separateur=":",
        facette_de=lambda tag: None,
        champ_du_role=lambda role: SimpleNamespace(nom=nom_champ) if role == "provenance" else None,
    )
    return SimpleNamespace(profil=profil)


def _trouve(chemin, frontmatter):
    doc = SimpleNamespace(type="Note", tags=[], frontmatter=frontmatter, chemin=chemin)
    return SimpleNamespace(doc=doc, derives=False)


def test_chaque_valeur_de_provenance_filtre_sur_son_champ(monkeypatch):
    explorer = _charger_explorer(monkeypatch)
    modeles = {"a": _modele("origine"), "b": _modele("source")}
    r = SimpleNamespace(lecteur=SimpleNamespace(modele=modeles.__getitem__))
    adresses = SimpleNamespace(avec=lambda cle, valeur, multiple=False: (cle, valeur))
    items = [("a", _trouve("x.md", {"origine": "alpha"})), ("b", _trouve("y.md", {"source": "beta"}))]

    groupes = explorer._repartition(r, items, ["a", "b"], adresses)

    provenance = next(g for g in groupes if g["titre"] == "Provenance")
    assert sorted(provenance["valeurs"]) == [
        ("alpha", 1, ("champ", "origine=alpha")),
        ("beta", 1, ("champ", "source=beta")),
    ]
