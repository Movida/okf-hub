"""Une instance servie en HTTP, mode local (spec rév. 4.9, § 4.4.f, § 4.7).

De bout en bout : un vrai serveur HTTP (uvicorn, port libre) et le client MCP
officiel en *streamable HTTP* — comme `test_end_to_end.py` pilote l'instance en
stdio. Les gardes (pair, `Origin`, route) se vérifient à la requête brute.
"""

from __future__ import annotations

import socket
import threading
import time

import anyio
import mcp_types as types
import pytest
import uvicorn
import yaml

from okf_hub.config import HubConfig
from okf_hub.server import TOOLS
from okf_hub.tools import read_tool
from okf_hub.transport_http import (
    ConfigHttpInvalide,
    HttpConfig,
    ServeurHttp,
    application,
    origine_servie,
)
from okf_hub.web.acces import WebConfig

from conftest import git

CORPS_LISTE = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
EN_TETES = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _port_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Instance:
    """Une instance HTTP du hub sur un port libre, dans ce processus."""

    def __init__(self, hub_root, **http):
        self.port = _port_libre()
        (hub_root / "hub-config.local.yaml").write_text(
            yaml.safe_dump({"http": {"host": "127.0.0.1", "port": self.port, **http}}),
            encoding="utf-8",
        )
        self.config = HubConfig.load(hub_root)
        self.hub = ServeurHttp(self.config, HttpConfig.depuis(self.config.http))
        self.uv = uvicorn.Server(uvicorn.Config(
            application(self.hub), host="127.0.0.1", port=self.port, log_level="warning",
            proxy_headers=False, lifespan="on",
        ))
        self.fil = threading.Thread(target=self.uv.run, daemon=True)

    def __enter__(self):
        self.fil.start()
        for _ in range(200):
            if self.uv.started:
                return self
            time.sleep(0.02)
        raise RuntimeError("l'instance de test n'a pas démarré")

    def __exit__(self, *exc):
        self.uv.should_exit = True
        self.fil.join(timeout=5)
        self.hub.stop()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"


def _dialogue(url, scenario, **en_tetes):
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def principal():
        async with httpx2.AsyncClient(headers=en_tetes, timeout=30) as client:
            async with streamable_http_client(url, http_client=client, terminate_on_close=False) as flux:
                async with ClientSession(flux[0], flux[1]) as session:
                    init = await session.initialize()
                    return await scenario(session, init)

    return anyio.run(principal)


def _texte(result) -> str:
    return "\n".join(c.text for c in result.content if getattr(c, "type", None) == "text")


@pytest.fixture
def hub_http(hub, make_bundle):
    hub_root, _ = hub
    base = make_bundle("base-a", name="base-a")
    return hub_root, base


PROPOSITION = {
    "base": "base-a",
    "type": "correction",
    "concerns": "procédure de reconnexion SSO",
    "content": "Depuis la 3.2, le bouton a été déplacé dans le menu profil.",
    "sources": ["constat terrain"],
    "confidence": "high",
    "submitted_by": "session-http",
}


# --- configuration -------------------------------------------------------------


def test_defauts_du_mode_local():
    http = HttpConfig.depuis(None)
    assert (http.host, http.port) == ("127.0.0.1", 8079)
    assert not http.acces.equipe
    assert http.acces.proxy_de_confiance("127.0.0.1")
    assert http.acces.proxy_de_confiance("::1")
    assert not http.acces.proxy_de_confiance("172.18.0.5")


def test_un_pair_nomme_est_admis_en_mode_local():
    """La passerelle de l'opérateur, dans un autre conteneur (§ 4.7)."""
    http = HttpConfig.depuis({"host": "0.0.0.0", "port": 9000, "trusted-proxies": ["172.18.0.5"]})
    assert http.acces.proxy_de_confiance("172.18.0.5")
    assert not http.acces.proxy_de_confiance("172.18.0.6")
    assert not http.acces.proxy_de_confiance("127.0.0.1")     # nommer remplace le défaut


@pytest.mark.parametrize("cle", ["identity-header", "groups-header", "visibility", "propose"])
def test_les_cles_du_mode_equipe_sont_refusees_pas_ignorees(cle):
    """Une section qui promettrait une identité que cette version ne rend pas
    ouvrirait toutes les bases à qui joindrait le port."""
    with pytest.raises(ConfigHttpInvalide, match=f"http.{cle}.*mode équipe"):
        HttpConfig.depuis({cle: "x"})


@pytest.mark.parametrize("brut, motif", [
    ("texte", "correspondance"),
    ({"ecriture": True}, "inconnue"),
    ({"port": 0}, "http.port"),
    ({"port": "8079"}, "http.port"),
    ({"host": ""}, "http.host"),
    ({"trusted-proxies": []}, "http.trusted-proxies"),
    ({"trusted-proxies": ["pas-une-adresse"]}, "http.trusted-proxies"),
])
def test_configuration_invalide(brut, motif):
    with pytest.raises(ConfigHttpInvalide, match=motif):
        HttpConfig.depuis(brut)


def test_une_section_http_mal_ecrite_n_empeche_pas_stdio(hub):
    hub_root, _ = hub
    (hub_root / "hub-config.local.yaml").write_text("http: texte\n", encoding="utf-8")
    assert HubConfig.load(hub_root).http == "texte"            # chargée telle quelle


# --- les outils, par le client officiel -------------------------------------------


def test_les_memes_outils_les_memes_sorties(hub_http):
    hub_root, base = hub_http

    async def scenario(session, init):
        noms = [t.name for t in (await session.list_tools()).tools]
        liste = await session.call_tool("kb_list", {})
        recherche = await session.call_tool("kb_search", {"base": "base-a", "query": "démonstration"})
        lecture = await session.call_tool("kb_read", {"base": "base-a", "path": "exemple.md"})
        absent = await session.call_tool("kb_read", {"base": "base-a", "path": "absent.md"})
        return init, noms, liste, recherche, lecture, absent

    with _Instance(hub_root) as srv:
        init, noms, liste, recherche, lecture, absent = _dialogue(srv.url, scenario)
        direct = read_tool.run(srv.hub.registry, {"base": "base-a", "path": "exemple.md"})

    assert noms == [t.name for t in TOOLS]                     # kb_propose et kb_hub_rescan compris
    assert "kb_propose" in noms and "kb_hub_rescan" in noms
    assert "base-a" in _texte(liste)
    assert "exemple.md" in _texte(recherche)
    assert not lecture.is_error and _texte(lecture) == direct  # mêmes sorties qu'en stdio
    assert absent.is_error and "NOT_FOUND" in _texte(absent)   # mêmes erreurs
    assert "kb_propose" in init.instructions                   # mêmes instructions


def test_kb_propose_commite_comme_en_stdio(hub_http):
    hub_root, base = hub_http

    async def scenario(session, init):
        return await session.call_tool("kb_propose", PROPOSITION)

    avant = git(base.root, "rev-list", "--count", "HEAD").strip()
    with _Instance(hub_root) as srv:
        resultat = _dialogue(srv.url, scenario)
    assert not resultat.is_error, _texte(resultat)
    pid = next(l.split(":", 1)[1].strip() for l in _texte(resultat).splitlines() if l.startswith("id :"))
    assert (base.root / "proposals" / "pending" / f"{pid}.md").is_file()
    assert int(git(base.root, "rev-list", "--count", "HEAD").strip()) == int(avant) + 1
    assert git(base.root, "status", "--porcelain").strip() == ""     # commitée, rien en suspens
    assert "okf-hub <hub@local>" in git(base.root, "log", "-1", "--format=%an <%ae>")


def test_deux_clients_deposent_en_meme_temps(hub_http):
    """Deux `kb_propose` de deux clients : deux requêtes concurrentes d'une même
    instance, le cas du b.1 (§ 4.4.f) — chacune son commit, aucune perdue."""
    hub_root, base = hub_http

    async def principal(url):
        import httpx2
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async def un_client(i, sorties):
            async with httpx2.AsyncClient(timeout=60) as client:
                async with streamable_http_client(url, http_client=client, terminate_on_close=False) as flux:
                    async with ClientSession(flux[0], flux[1]) as session:
                        await session.initialize()
                        sorties[i] = await session.call_tool(
                            "kb_propose", {**PROPOSITION, "concerns": f"sujet {i}", "submitted_by": f"client-{i}"})

        sorties: dict = {}
        async with anyio.create_task_group() as tg:
            for i in range(6):
                tg.start_soon(un_client, i, sorties)
        return sorties

    avant = int(git(base.root, "rev-list", "--count", "HEAD").strip())
    with _Instance(hub_root) as srv:
        sorties = anyio.run(principal, srv.url)
    assert all(not r.is_error for r in sorties.values()), [_texte(r) for r in sorties.values()]
    assert len(list((base.root / "proposals" / "pending").glob("*.md"))) == 6
    assert int(git(base.root, "rev-list", "--count", "HEAD").strip()) == avant + 6
    assert git(base.root, "status", "--porcelain").strip() == ""


# --- sans session ----------------------------------------------------------------------


def test_aucune_session(hub_http):
    """Chaque requête porte un appel et reçoit sa réponse : pas d'identifiant de
    session, pas d'état par client, deux requêtes indépendantes se suffisent."""
    import httpx2

    hub_root, _ = hub_http
    with _Instance(hub_root) as srv:
        init = httpx2.post(srv.url, headers=EN_TETES, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "essai", "version": "0"}},
        })
        premiere = httpx2.post(srv.url, headers=EN_TETES, json=CORPS_LISTE)
        seconde = httpx2.post(srv.url, headers=EN_TETES, json={**CORPS_LISTE, "id": 2})
        appel = httpx2.post(srv.url, headers=EN_TETES, json={
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "kb_list", "arguments": {}},
        })
        flux = httpx2.get(srv.url, headers={"Accept": "text/event-stream"})
        fin = httpx2.delete(srv.url, headers={"Mcp-Session-Id": "inexistante"})
    for reponse in (init, premiere, seconde, appel):
        assert reponse.status_code == 200, reponse.text
        assert "mcp-session-id" not in reponse.headers
        assert reponse.headers["content-type"].startswith("application/json")
    assert len(premiere.json()["result"]["tools"]) == len(TOOLS)
    assert seconde.json()["id"] == 2
    assert "base-a" in appel.json()["result"]["content"][0]["text"]
    assert flux.status_code == 405 and flux.headers["allow"] == "POST"   # aucun flux serveur → client
    assert fin.status_code == 405                              # aucune session à clore


def test_aucune_notification(hub_http):
    """`tools/list_changed` n'est pas émise : hors d'une réponse, il n'y a pas de
    canal du serveur vers le client (§ 4.4.f)."""
    hub_root, _ = hub_http
    emises = []

    class _Session:
        async def send_tool_list_changed(self):
            emises.append(1)

    class _Ctx:
        session = _Session()

    with _Instance(hub_root) as srv:
        srv.hub.stop()                                          # l'observateur n'est pas l'objet du test
        _creer_base(srv.config.bases_dir, "base-b")
        srv.hub._last_silent_rescan.clear()
        resultat = anyio.run(
            srv.hub.on_call_tool, _Ctx(),
            types.CallToolRequestParams(name="kb_list", arguments={}),
        )
    assert "base-b" in _texte(resultat)                         # la liste a changé…
    assert emises == []                                         # …sans notification


# --- les gardes du transport --------------------------------------------------------------


def test_origine_etrangere_refusee(hub_http):
    """Rebinding DNS : une page du navigateur du poste ne peut pas appeler une
    instance qui n'authentifie personne."""
    import httpx2

    hub_root, _ = hub_http
    with _Instance(hub_root) as srv:
        etrangere = httpx2.post(srv.url, json=CORPS_LISTE, headers={**EN_TETES, "Origin": "http://evil.example:8079"})
        nulle = httpx2.post(srv.url, json=CORPS_LISTE, headers={**EN_TETES, "Origin": "null"})
        absente = httpx2.post(srv.url, json=CORPS_LISTE, headers=EN_TETES)
        locale = httpx2.post(srv.url, json=CORPS_LISTE, headers={**EN_TETES, "Origin": "http://localhost:6274"})
        # Le client officiel, avec une origine étrangère : refusé avant tout outil.
        with pytest.raises(Exception):
            _dialogue(srv.url, lambda s, i: s.list_tools(), Origin="http://evil.example")
    assert etrangere.status_code == 403 and "Origine" in etrangere.text
    assert nulle.status_code == 403
    assert absente.status_code == 200                           # un client sans navigateur n'en envoie pas
    assert locale.status_code == 200                            # une page du bouclage est de la maison


def test_origines_servies():
    local = WebConfig(host="127.0.0.1", port=8079)
    assert origine_servie("http://127.0.0.1:8079", local)
    assert origine_servie("http://localhost", local)
    assert origine_servie("https://[::1]:8079", local)
    assert origine_servie("http://127.0.0.2:1", local)
    assert not origine_servie("http://evil.example:8079", local)
    assert not origine_servie("http://127.0.0.1.evil.example", local)
    assert not origine_servie("null", local)
    assert not origine_servie("file://", local)
    assert not origine_servie("chrome-extension://abcdef", local)
    assert not origine_servie("http://10.0.0.5:8079", local)
    nommee = WebConfig(host="hub.interne", port=8079)
    assert origine_servie("http://hub.interne:8079", nommee)       # l'adresse d'écoute nommée
    joker = WebConfig(host="0.0.0.0", port=8079)
    assert not origine_servie("http://0.0.0.0:8079", joker)       # un joker n'est pas une origine


def test_pair_hors_trusted_proxies_refuse_avant_mcp(hub_http):
    import httpx2

    hub_root, _ = hub_http
    with _Instance(hub_root, **{"trusted-proxies": ["10.9.9.9"]}) as srv:
        refuse = httpx2.post(srv.url, json=CORPS_LISTE, headers=EN_TETES)
    assert refuse.status_code == 403 and "trusted-proxies" in refuse.text
    with _Instance(hub_root, **{"trusted-proxies": ["127.0.0.1"]}) as srv:
        admis = httpx2.post(srv.url, json=CORPS_LISTE, headers=EN_TETES)
    assert admis.status_code == 200


def test_aucune_autre_route_que_mcp(hub_http):
    import httpx2

    hub_root, _ = hub_http
    base = None
    with _Instance(hub_root) as srv:
        base = f"http://127.0.0.1:{srv.port}"
        reponses = {chemin: httpx2.get(base + chemin) for chemin in ("/", "/mcp/", "/health", "/.well-known/oauth-authorization-server", "/sse")}
        autre_methode = httpx2.post(base + "/", json=CORPS_LISTE, headers=EN_TETES)
    for chemin, reponse in reponses.items():
        assert reponse.status_code == 404, chemin
    assert autre_methode.status_code == 404


# --- le re-scan, par des appelants indépendants ----------------------------------------------


def _creer_base(bases_dir, nom):
    from conftest import BundleBuilder

    b = BundleBuilder(bases_dir / nom)
    b.manifest(name=nom).governance()
    b.doc("exemple.md", "---\ntype: Reference\ntitle: Exemple\n---\n\n# Exemple\n\nContenu.\n")
    b.init_git()
    return b


def test_une_base_arrivee_est_vue_par_un_autre_appelant_dans_le_cooldown(hub_http):
    """Le motif de la rév. 4.9 : le cooldown est compté pour tous les appelants.
    Le premier consomme le re-scan d'`UNKNOWN_BASE` ; la base arrive ; le second,
    sur une autre requête et dans les cinq secondes, la trouve."""
    hub_root, _ = hub_http

    async def inconnue(session, init):
        return await session.call_tool("kb_read", {"base": "base-b", "path": "exemple.md"})

    async def apres(session, init):
        return await session.call_tool("kb_read", {"base": "base-b", "path": "exemple.md"})

    with _Instance(hub_root) as srv:
        srv.hub.stop()                                          # le re-scan testé est celui d'UNKNOWN_BASE
        srv.hub._last_silent_rescan.clear()
        assert _dialogue(srv.url, inconnue).is_error            # consomme le re-scan d'UNKNOWN_BASE
        _creer_base(srv.config.bases_dir, "base-b")
        resultat = _dialogue(srv.url, apres)
    assert not resultat.is_error, _texte(resultat)


def test_kb_hub_rescan_est_offert_en_mode_local(hub_http):
    hub_root, _ = hub_http

    async def scenario(session, init):
        return await session.call_tool("kb_hub_rescan", {})

    with _Instance(hub_root) as srv:
        srv.hub.stop()
        _creer_base(srv.config.bases_dir, "base-b")
        resultat = _dialogue(srv.url, scenario)
    assert not resultat.is_error and "base-b" in _texte(resultat)


# --- la ligne de commande -------------------------------------------------------------------------


def test_transport_http_refuse_une_configuration_invalide(hub, capsys):
    from okf_hub.__main__ import main

    hub_root, _ = hub
    (hub_root / "hub-config.local.yaml").write_text(
        yaml.safe_dump({"http": {"identity-header": "X-User"}}), encoding="utf-8")
    assert main(["--hub-root", str(hub_root), "--transport", "http"]) == 2
    assert "http.identity-header" in capsys.readouterr().err


def test_transport_ne_vaut_que_pour_le_serveur(hub, capsys):
    from okf_hub.__main__ import main

    hub_root, _ = hub
    with pytest.raises(SystemExit) as sortie:
        main(["--hub-root", str(hub_root), "--transport", "http", "web"])
    assert sortie.value.code == 2
    assert "--transport http" in capsys.readouterr().err


def test_le_transport_par_defaut_reste_stdio():
    from okf_hub.__main__ import _parse_args

    assert _parse_args([]).transport == "stdio"
