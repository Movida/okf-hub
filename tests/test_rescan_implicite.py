"""Re-scan implicite de kb_list et cooldown (amendement rév. 4.1, § B2).

Le besoin : une session déjà connectée doit voir une base importée après son
démarrage, sans rescan explicite ni redémarrage. La solution retenue reste
strictement mono-instance (§ 4.4) — chaque instance découvre pour elle-même,
il n'y a ni état partagé ni démon.

Un mécanisme unique, un cooldown unique, mais **un compteur par déclencheur** :
c'est l'écart de l'ARCHITECTURE § 5.3, sans lequel un `kb_list` étouffe le
re-scan compensatoire d'`UNKNOWN_BASE` garanti par la rév. 4.
"""

from __future__ import annotations

import anyio
import mcp_types as types
import pytest

from okf_hub.config import HubConfig
from okf_hub.server import SILENT_RESCAN_COOLDOWN_S, HubServer


class _FakeSession:
    """Capte les notifications tools/list_changed émises par le serveur."""

    def __init__(self) -> None:
        self.list_changed = 0

    async def send_tool_list_changed(self) -> None:
        self.list_changed += 1


class _FakeContext:
    def __init__(self) -> None:
        self.session = _FakeSession()


def appel(serveur: HubServer, ctx: _FakeContext, nom: str, **arguments):
    return anyio.run(
        serveur.on_call_tool,
        ctx,
        types.CallToolRequestParams(name=nom, arguments=arguments),
    )


def texte(result) -> str:
    return "\n".join(c.text for c in result.content)


@pytest.fixture
def serveur(hub, make_bundle):
    hub_root, _ = hub
    make_bundle("premiere", name="premiere")
    srv = HubServer(HubConfig.load(hub_root))
    # Arrête le watcher pour ces tests : on veut tester le re-scan *de kb_list*
    # spécifiquement, pas le re-scan automatique du watcher (qui a ses propres
    # tests dans test_filesystem_watcher.py).
    srv.stop()
    return srv


def test_kb_list_voit_une_base_importee_apres_le_demarrage(serveur, make_bundle):
    """Le cas d'usage signalé : deuxième instance déjà lancée, bundle importé."""
    ctx = _FakeContext()
    assert "seconde" not in texte(appel(serveur, ctx, "kb_list"))

    make_bundle("seconde", name="seconde")
    serveur._last_silent_rescan.clear()  # cooldown écoulé

    sortie = texte(appel(serveur, ctx, "kb_list"))
    assert "seconde" in sortie
    assert "premiere" in sortie


def test_la_liste_changee_emet_tools_list_changed(serveur, make_bundle):
    ctx = _FakeContext()
    appel(serveur, ctx, "kb_list")
    avant = ctx.session.list_changed

    make_bundle("seconde", name="seconde")
    serveur._last_silent_rescan.clear()
    appel(serveur, ctx, "kb_list")

    assert ctx.session.list_changed == avant + 1


def test_liste_inchangee_n_emet_rien(serveur):
    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    appel(serveur, ctx, "kb_list")
    assert ctx.session.list_changed == 0


def test_description_de_kb_list_regeneree_apres_import(serveur, make_bundle):
    """La description énumère les bases (§ 5.1) : elle doit suivre l'import."""
    ctx = _FakeContext()
    appel(serveur, ctx, "kb_list")

    make_bundle("seconde", name="seconde")
    serveur._last_silent_rescan.clear()
    appel(serveur, ctx, "kb_list")

    outils = anyio.run(serveur.on_list_tools, ctx, None)
    kb_list = next(o for o in outils.tools if o.name == "kb_list")
    assert "seconde" in kb_list.description


def test_deux_kb_list_rapproches_ne_scannent_qu_une_fois(serveur, make_bundle, monkeypatch):
    """Cooldown de 5 s (§ 4.4.c) : un seul parcours de bases-dir, pas trois."""
    scans = []
    original = serveur.registry.scan
    monkeypatch.setattr(
        serveur.registry, "scan", lambda: (scans.append(1), original())[1]
    )

    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    appel(serveur, ctx, "kb_list")
    appel(serveur, ctx, "kb_list")
    appel(serveur, ctx, "kb_list")

    assert len(scans) == 1


def test_un_kb_list_ne_consomme_pas_le_rescan_d_unknown_base(serveur, make_bundle):
    """Garantie rév. 4 (§ 4.4.c) : une base importée à chaud reste joignable.

    Régression de la rév. 4.1, reproduite par
    `test_import_a_chaud_et_rescan_silencieux` : avec un compteur unique, le
    re-scan proactif de `kb_list` armait le cooldown et le re-scan
    compensatoire d'`UNKNOWN_BASE` était ignoré — l'erreur partait telle
    quelle. Lister puis utiliser une base fraîche est un usage banal.
    """
    ctx = _FakeContext()
    appel(serveur, ctx, "kb_list")           # arme le compteur de kb_list
    make_bundle("tardive", name="tardive")   # import à chaud, dans la foulée

    resultat = appel(serveur, ctx, "kb_search", base="tardive", query="exemple")
    assert not resultat.is_error, texte(resultat)


def test_deux_unknown_base_rapproches_ne_scannent_qu_une_fois(serveur, monkeypatch):
    """Chaque déclencheur garde son garde-fou : UNKNOWN_BASE ne spamme pas."""
    scans = []
    original = serveur.registry.scan
    monkeypatch.setattr(
        serveur.registry, "scan", lambda: (scans.append(1), original())[1]
    )

    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    for _ in range(3):
        assert appel(serveur, ctx, "kb_search", base="absente", query="x").is_error

    assert len(scans) == 1


def test_le_cooldown_est_bien_de_cinq_secondes():
    assert SILENT_RESCAN_COOLDOWN_S == 5.0


def test_le_rescan_implicite_ne_touche_que_kb_list(serveur, make_bundle, monkeypatch):
    """kb_search/kb_read n'ont pas à payer un parcours de disque par appel."""
    scans = []
    original = serveur.registry.scan
    monkeypatch.setattr(
        serveur.registry, "scan", lambda: (scans.append(1), original())[1]
    )

    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    appel(serveur, ctx, "kb_search", base="premiere", query="exemple")
    assert scans == []


# --- Ce que le cooldown ne retient pas (rév. 4.9, § 4.4.c) ---------------------
#
# Une instance HTTP compte son cooldown pour tous ses appelants : le re-scan
# compensatoire d'`UNKNOWN_BASE` consommé par l'un ne doit pas rendre l'erreur à
# l'autre, la base pourtant sur le disque. Le cooldown borne les parcours
# inutiles ; il ne cache pas une base arrivée.


def test_un_kb_list_dans_le_cooldown_voit_une_base_arrivee(serveur, make_bundle):
    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    appel(serveur, ctx, "kb_list")                     # arme le compteur

    make_bundle("seconde", name="seconde")             # arrive dans les cinq secondes
    assert "seconde" in texte(appel(serveur, ctx, "kb_list"))


def test_le_rescan_d_unknown_base_consomme_par_un_autre_appelant(serveur, make_bundle):
    """Deux appelants d'une même instance : le premier consomme le re-scan
    d'`UNKNOWN_BASE` sur une base absente ; la base arrive ; le second, dans les
    cinq secondes, la trouve."""
    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    assert appel(serveur, ctx, "kb_search", base="tardive", query="exemple").is_error

    make_bundle("tardive", name="tardive")
    resultat = appel(serveur, ctx, "kb_search", base="tardive", query="exemple")
    assert not resultat.is_error, texte(resultat)


def test_le_changement_est_notifie_malgre_le_cooldown(serveur, make_bundle):
    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    appel(serveur, ctx, "kb_list")
    avant = ctx.session.list_changed

    make_bundle("seconde", name="seconde")
    appel(serveur, ctx, "kb_list")
    assert ctx.session.list_changed == avant + 1


def test_une_cible_de_lien_changee_leve_le_cooldown(serveur, make_bundle):
    """La signature compte la cible des liens (la bascule de copie de la
    réplique, § 4.6.d) : un lien repointé est un répertoire qui a changé."""
    hub_root = serveur.config.hub_root
    ailleurs = hub_root / "copies"
    ailleurs.mkdir()
    for nom in ("v1", "v2"):
        d = ailleurs / nom
        d.mkdir()
        (d / "okf-bundle.yaml").write_text(
            "bundle-spec: '0.1'\nname: liee\ntitle: Liée\ndescription: Base liée.\n"
            "governance:\n  rules: ./GOVERNANCE.md\n", encoding="utf-8")
        (d / "GOVERNANCE.md").write_text("# Gouvernance\n", encoding="utf-8")
        (d / "knowledge").mkdir()
        (d / "knowledge" / f"{nom}.md").write_text(f"# {nom}\n", encoding="utf-8")
    lien = serveur.config.bases_dir / "liee"
    lien.symlink_to(ailleurs / "v1")
    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    appel(serveur, ctx, "kb_list")
    assert appel(serveur, ctx, "kb_read", base="liee", path="v1.md").is_error is False

    provisoire = serveur.config.bases_dir / ".liee.tmp"
    provisoire.symlink_to(ailleurs / "v2")
    provisoire.replace(lien)                           # bascule atomique
    appel(serveur, ctx, "kb_list")                     # dans le cooldown
    assert appel(serveur, ctx, "kb_read", base="liee", path="v2.md").is_error is False


def test_un_repertoire_inchange_laisse_le_cooldown_jouer(serveur, make_bundle, monkeypatch):
    """La condition de plus ne défait pas le garde-fou : sans arrivée, un seul parcours."""
    scans = []
    original = serveur.registry.scan
    monkeypatch.setattr(serveur.registry, "scan", lambda: (scans.append(1), original())[1])
    ctx = _FakeContext()
    serveur._last_silent_rescan.clear()
    for _ in range(3):
        appel(serveur, ctx, "kb_list")
        assert appel(serveur, ctx, "kb_search", base="absente", query="x").is_error
    assert len(scans) == 2                              # un par déclencheur, pas six


def test_un_appelant_retenu_attend_le_parcours_en_cours(serveur, make_bundle):
    """Le re-scan retenu par le cooldown ne rend pas la main pendant qu'un autre
    parcours remplace le registre."""
    import threading
    import time

    make_bundle("seconde", name="seconde")
    serveur._last_silent_rescan.clear()
    entre = threading.Event()
    original = serveur.registry.scan

    def lent():
        entre.set()
        time.sleep(0.4)
        return original()

    serveur.registry.scan = lent
    premier = threading.Thread(target=serveur._silent_rescan, args=("kb_list",))
    premier.start()
    assert entre.wait(2)
    t0 = time.monotonic()
    rescanne, _ = serveur._silent_rescan("kb_list")    # retenu : ni cooldown écoulé…
    assert not rescanne
    assert time.monotonic() - t0 >= 0.25               # …ni retour avant la fin du parcours
    assert "seconde" in serveur.registry.bases
    premier.join()
