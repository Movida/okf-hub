"""Une instance du hub servie en HTTP (rév. 4.9, § 4.4.f, § 4.7).

    okf-hub --transport http

**Ce que c'est.** La même instance que celle de stdio — mêmes outils (`kb_propose`
et `kb_hub_rescan` compris), mêmes sorties, mêmes erreurs, même périmètre
(`--scope`), mêmes `instructions` —, servie en MCP *streamable HTTP* sur `/mcp`,
et rien d'autre. Un processus permanent, quel que soit le nombre de clients.

**Sans session.** Le mode sans état du transport, réponses JSON, comme la
réplique : chaque requête porte un appel et reçoit sa réponse, rien n'est gardé
par client, et aucune notification (`tools/list_changed`) n'est émise — hors
d'une réponse, il n'y a pas de canal du serveur vers le client. Le registre, le
moteur de lecture et les horodatages du re-scan sont tenus une fois pour tous les
appelants ; c'étaient déjà des caches (§ 4.4.a).

**À qui — mode local** (celui de cette étape). Aucune authentification :
l'appelant est l'opérateur, qui voit toutes les bases du périmètre. Seules sont
acceptées les connexions venues d'une adresse de `trusted-proxies` — par défaut le
bouclage ; un pair nommé est d'ordinaire la passerelle MCP de l'opérateur, quand
elle tourne dans un autre conteneur. Toute autre connexion est refusée avant MCP.
L'en-tête `Origin` de chaque requête est validé : une page ouverte dans le
navigateur du poste ne peut pas appeler une instance qui n'authentifie personne
(rebinding DNS). Aucune autre route que `/mcp`.

Le mode équipe (identité, visibilité par base, droit `propose`) est l'étape
suivante de la rév. 4.9 : ses clés sont refusées ici, avec leur motif, plutôt que
lues en silence — une section qui promettrait une authentification que cette
version ne rend pas serait pire qu'un refus.

La configuration vit dans la clé `http` de `hub-config.local.yaml`, jamais
versionné puisqu'il nomme les bases de l'opérateur (§ 4.1) :

```yaml
http:
  host: 127.0.0.1               # défaut ; 0.0.0.0 dans un conteneur
  port: 8079                    # défaut
  trusted-proxies: [172.18.0.5] # défaut : 127.0.0.0/8 et ::1
```
"""

from __future__ import annotations

import ipaddress
import sys
from dataclasses import dataclass
from urllib.parse import urlsplit

from starlette.datastructures import Headers

from . import hublog
from .config import HubConfig
from .server import HubServer
from .web.acces import (
    BOUCLAGE,
    DEFAULT_HOST,
    AccesRefuse,
    ConfigWebInvalide,
    WebConfig,
    reseaux_de_confiance,
    visiteur_de,
)

DEFAULT_PORT = 8079
CHEMIN_MCP = "/mcp"

CLES = frozenset({"host", "port", "trusted-proxies"})
#: Les clés du mode équipe (§ 4.7) : l'étape suivante. Refusées, pas ignorées.
CLES_EQUIPE = frozenset({"identity-header", "groups-header", "visibility", "propose"})

#: Adresses d'écoute qui ne nomment aucune machine : elles ne sont pas une origine.
JOKERS = frozenset({"0.0.0.0", "::", ""})
NOMS_DE_BOUCLAGE = frozenset({"localhost", "127.0.0.1", "::1"})


class ConfigHttpInvalide(ValueError):
    pass


@dataclass(frozen=True)
class HttpConfig:
    """La clé `http`, validée. `acces` est celle de `web` et de la réplique
    (§ 4.7) : le mode équipe n'aura qu'à la compléter."""

    acces: WebConfig

    @property
    def host(self) -> str:
        return self.acces.host

    @property
    def port(self) -> int:
        return self.acces.port

    @staticmethod
    def depuis(brut) -> "HttpConfig":
        if brut is None:
            brut = {}
        if not isinstance(brut, dict):
            raise ConfigHttpInvalide("http : correspondance attendue")
        equipe = sorted(set(brut) & CLES_EQUIPE)
        if equipe:
            raise ConfigHttpInvalide(
                f"http.{equipe[0]} : le mode équipe (identité, visibilité, propositions) "
                f"n'est pas encore servi par cette version ; l'instance HTTP ne sert que le "
                f"mode local (clés admises : {', '.join(sorted(CLES))}). Servir sans "
                f"l'identité ouvrirait toutes les bases à qui joindrait le port."
            )
        inconnues = sorted(set(brut) - CLES)
        if inconnues:
            raise ConfigHttpInvalide(f"http : clé(s) inconnue(s) {', '.join(inconnues)}")

        host = brut.get("host", DEFAULT_HOST)
        if not isinstance(host, str) or not host.strip():
            raise ConfigHttpInvalide("http.host : adresse attendue")
        port = brut.get("port", DEFAULT_PORT)
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ConfigHttpInvalide("http.port : entier entre 1 et 65535 attendu")
        proxys = BOUCLAGE
        if "trusted-proxies" in brut:
            try:
                proxys = reseaux_de_confiance(brut["trusted-proxies"], "http")
            except ConfigWebInvalide as exc:
                raise ConfigHttpInvalide(str(exc)) from None
        return HttpConfig(WebConfig(host=host.strip(), port=port, trusted_proxies=proxys))


# --- les gardes du transport --------------------------------------------------


def admettre(acces: WebConfig, en_tetes, adresse: str | None) -> None:
    """Qui peut parler à l'instance. Lève `AccesRefuse`.

    `adresse` est celle de la connexion (le pair TCP), seule à faire foi : jamais
    un `X-Forwarded-For`. En mode équipe, le visiteur de l'interface web et de la
    réplique (`visiteur_de`) vérifie le pair et l'identité ; en mode local, il
    n'y a pas d'identité, mais le pair doit être de confiance tout de même."""
    if acces.equipe:
        visiteur_de(acces, en_tetes, adresse)
    elif not acces.proxy_de_confiance(adresse):
        raise AccesRefuse(
            "Connexion refusée : ce hub ne sert que les adresses de ses trusted-proxies."
        )


def noms_servis(acces: WebConfig) -> frozenset[str]:
    """Les noms d'hôte que cette instance sert, pour juger une `Origin` : le
    bouclage, et l'adresse d'écoute si elle en nomme une."""
    noms = set(NOMS_DE_BOUCLAGE)
    if acces.host not in JOKERS:
        noms.add(acces.host.strip("[]").lower())
    return frozenset(noms)


def origine_servie(origine: str, acces: WebConfig) -> bool:
    """Une `Origin` est servie si son nom d'hôte est un nom que l'instance sert.
    Le port et le schéma ne changent pas qui l'on est ; `null` (page isolée) et tout
    ce qui n'est pas http(s) sont refusés."""
    try:
        morceaux = urlsplit(origine)
        hote = (morceaux.hostname or "").lower()
    except ValueError:
        return False
    if morceaux.scheme not in ("http", "https") or not hote:
        return False
    if hote in noms_servis(acces):
        return True
    try:
        return ipaddress.ip_address(hote).is_loopback
    except ValueError:
        return False


class FiltreAcces:
    """Refuse, avant MCP, ce que l'instance ne sert pas.

    Dans l'ordre : la connexion (`admettre`), puis, si `origines`, l'en-tête
    `Origin`, puis, si `chemin`, toute autre route que celle-là, puis, si
    `methodes`, toute autre méthode. La réplique (§ 4.6.d) n'en prend que le
    premier garde ; l'instance HTTP (§ 4.7) les prend tous : sans session, il n'y
    a pas de flux du serveur vers le client à ouvrir (`GET`) ni de session à
    clore (`DELETE`), et le SDK ouvrirait un flux qui ne porterait jamais rien."""

    def __init__(
        self, app, acces: WebConfig, *, origines: bool = False, chemin: str | None = None,
        methodes: tuple[str, ...] | None = None,
    ) -> None:
        self.app = app
        self.acces = acces
        self.origines = origines
        self.chemin = chemin
        self.methodes = methodes

    def _refus(self, scope) -> tuple[int, str] | None:
        client = scope.get("client")
        en_tetes = Headers(scope=scope)  # lecture insensible à la casse, comme HTTP
        try:
            admettre(self.acces, en_tetes, client[0] if client else None)
        except AccesRefuse as exc:
            return 403, str(exc)
        origine = en_tetes.get("origin")
        if self.origines and origine is not None and not origine_servie(origine, self.acces):
            return 403, "Origine refusée : ce hub ne sert que ses propres origines."
        if self.chemin is not None and scope.get("path") != self.chemin:
            return 404, "Introuvable."
        if self.methodes is not None and scope.get("method") not in self.methodes:
            return 405, f"Méthode non admise : ce hub n'accepte que {', '.join(self.methodes)}."
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            refus = self._refus(scope)
            if refus is not None:
                statut, texte = refus
                en_tetes = [(b"content-type", b"text/plain; charset=utf-8")]
                if statut == 405 and self.methodes:
                    en_tetes.append((b"allow", ", ".join(self.methodes).encode("ascii")))
                await send({"type": "http.response.start", "status": statut, "headers": en_tetes})
                await send({"type": "http.response.body", "body": texte.encode("utf-8")})
                return
        await self.app(scope, receive, send)


# --- l'instance -----------------------------------------------------------------


def application_mcp(serveur: HubServer, host: str, *, securite=None):
    """MCP *streamable HTTP* de `serveur`, sur `/mcp`, sans session, réponses JSON :
    le transport de la réplique et de l'instance HTTP. Un seul endroit où il se
    construit."""
    return serveur.build().streamable_http_app(
        streamable_http_path=CHEMIN_MCP, stateless_http=True, json_response=True,
        host=host, transport_security=securite,
    )


class ServeurHttp(HubServer):
    """L'instance du § 4.4, servie en HTTP : celle de stdio, sans session."""

    notifications = False

    def __init__(self, config: HubConfig, http: HttpConfig) -> None:
        self.http = http
        super().__init__(config)


def application(serveur: ServeurHttp):
    """L'application ASGI : MCP sur `/mcp` et rien d'autre, derrière les gardes."""
    from mcp.server.transport_security import TransportSecuritySettings

    acces = serveur.http.acces
    # La validation de `Origin` est celle de `FiltreAcces` (une origine qu'on ne sert
    # pas) : celle du SDK, qui n'existe qu'en bouclage et exige aussi un `Host`
    # connu, refuserait une passerelle qui appelle l'instance par le nom de son
    # conteneur.
    sans = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = application_mcp(serveur, acces.host, securite=sans)
    return FiltreAcces(app, acces, origines=True, chemin=CHEMIN_MCP, methodes=("POST",))


def main(config: HubConfig, http: HttpConfig, *, verbose: bool = False) -> int:
    """Sert l'instance jusqu'à l'arrêt du processus. `config` est celle de
    l'instance (périmètre compris), `http` la clé validée ; bases livrées et
    synchronisation de démarrage sont faites par l'appelant, comme pour stdio."""
    import uvicorn

    serveur = ServeurHttp(config, http)
    mode = "local"
    hublog.info(
        f"http : instance en mode {mode} — {len(serveur.registry.names())} base(s) sur "
        f"{http.host}:{http.port}{CHEMIN_MCP}"
    )
    print(f"okf-hub — MCP sur HTTP, mode {mode} — http://{http.host}:{http.port}{CHEMIN_MCP}",
          file=sys.stderr)
    try:
        uvicorn.run(
            application(serveur), host=http.host, port=http.port,
            log_level="info" if verbose else "warning",
            # L'adresse du pair est celle de la connexion : uvicorn ne doit pas la
            # réécrire depuis X-Forwarded-For.
            proxy_headers=False,
        )
    finally:
        serveur.stop()
    return 0
