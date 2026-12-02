"""Serveur MCP noyau (§ 5).

Une instance par client connecté (§ 4.4) : le registre porté par cette instance
est un cache local, jamais une autorité.
"""

from __future__ import annotations

import threading
import time
from importlib import metadata
from typing import Awaitable, Callable

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.context import ServerRequestContext
from watchdog.events import FileSystemEventHandler, DirCreatedEvent, DirDeletedEvent
from watchdog.observers import Observer

from . import hublog
from .config import HubConfig
from .errors import IO_ERROR, UNKNOWN_BASE, ToolError
from .registry import Registry, signature_bases_dir
from .tools.common import Sortie
from .tools import (
    find_tool,
    governance_tool,
    list_tool,
    proposal_status_tool,
    propose_tool,
    read_tool,
    rescan_tool,
    search_tool,
)

SERVER_NAME = "okf-hub"

#: Source unique de vérité pour la version annoncée au handshake MCP : les
#: métadonnées du paquet installé (dérivées de `pyproject.toml` par hatchling à
#: la construction), correctes aussi bien en `uv run` local qu'une fois
#: packagé — plutôt qu'une seconde chaîne en dur, désynchronisable de la
#: première (constaté : `pyproject.toml` à 0.1.0 alors que `CHANGELOG.md` en
#: était à 0.2.5 — voir prop-2026-09-01-9513 d'`okf-hub-feedback`).
SERVER_VERSION = metadata.version(SERVER_NAME)

#: Cooldown du re-scan silencieux (§ 4.4.c, rév. 4.2) : **un mécanisme unique**
#: (`_silent_rescan`), un cooldown unique, mais **un compteur par déclencheur** —
#: `UNKNOWN_BASE` (§ 4.4.c, rév. 4) et l'appel de `kb_list` (rév. 4.1, § B2).
#: Deux `kb_list` en moins de cinq secondes ne provoquent toujours qu'un seul
#: parcours de `bases-dir` ; un `kb_list` ne consomme plus, en revanche, le
#: re-scan compensatoire d'`UNKNOWN_BASE`, qui est une garantie de la rév. 4.
#: La rév. 4.1 demandait un compteur commun ; post-mortem du bug que ça cause
#: dans `docs/ARCHITECTURE.md` § 5 bis.
SILENT_RESCAN_COOLDOWN_S = 5.0

#: Délai avant re-scan sur *création* de dossier (§ 4.4.a, watcher filesystem).
#: `on_created` se déclenche dès la création du dossier de base lui-même —
#: avant que son contenu (`knowledge/`, manifest) ne soit écrit, puisque
#: `recursive=False` ne fait pas remonter les événements internes au dossier.
#: Sans ce délai, un re-scan trop précoce voit un bundle incomplet, le marque
#: invalide, et — faute d'un autre événement filesystem par la suite — la base
#: reste invalide indéfiniment (constaté : CI intermittente sur Python 3.11,
#: `test_watcher_detecte_base_retiree`). La suppression n'a pas besoin de ce
#: délai : `shutil.rmtree` retire les enfants avant le dossier, l'événement de
#: suppression n'arrive donc qu'une fois le dossier déjà vide.
WATCHER_CREATE_SETTLE_S = 0.3

#: Outils dont l'appel déclenche la découverte avant exécution (§ B2). `kb_list`
#: est le point où une session demande « qu'y a-t-il sur ce hub ? » : y répondre
#: depuis un registre périmé était la lacune signalée par le retour d'usage.
#: L'alternative rejetée — un rescan partagé au niveau du hub — supposerait un
#: état partagé ou un démon, contraire au modèle multi-instances (§ 4.4).
RESCAN_BEFORE = frozenset({"kb_list"})


#: Annotations MCP : un client s'en sert pour classer les outils et régler
#: leur autorisation (Claude Desktop : lecture seule / écriture / autres). Tout
#: est en lecture, sauf `kb_propose`, écriture additive confinée à
#: `proposals/pending/` : jamais destructrice, jamais hors du hub.
READ_ONLY = types.ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True,
    open_world_hint=False,
)
PROPOSE = types.ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False,
    open_world_hint=False,
)


class ToolSpec:
    def __init__(
        self, name: str, module, schema: dict,
        annotations: types.ToolAnnotations = READ_ONLY,
    ) -> None:
        self.name = name
        self.module = module
        self.schema = schema
        self.annotations = annotations
        #: Schéma de sortie MCP, si l'outil rend aussi des données structurées
        #: (`run_structured`, qui retourne une `Sortie`). Rév. 4.5, § 5 bis.3.
        self.output_schema = getattr(module, "OUTPUT_SCHEMA", None)

    def describe(self, registry: Registry) -> str:
        return self.module.description(registry)

    def run(self, registry: Registry, arguments: dict) -> str | Sortie:
        if self.output_schema is not None:
            return self.module.run_structured(registry, arguments)
        return self.module.run(registry, arguments)


TOOLS: list[ToolSpec] = [
    ToolSpec("kb_list", list_tool, list_tool.SCHEMA),
    ToolSpec("kb_search", search_tool, search_tool.SCHEMA),
    ToolSpec("kb_read", read_tool, read_tool.SCHEMA),
    ToolSpec("kb_find", find_tool, find_tool.SCHEMA),
    ToolSpec("kb_governance", governance_tool, governance_tool.SCHEMA),
    ToolSpec("kb_propose", propose_tool, propose_tool.SCHEMA, PROPOSE),
    ToolSpec(
        "kb_proposal_status", proposal_status_tool, proposal_status_tool.SCHEMA
    ),
    ToolSpec("kb_hub_rescan", rescan_tool, rescan_tool.SCHEMA),
]



class _BasesWatcher(FileSystemEventHandler):
    """Observateur filesystem sur bases-dir, déclenchant le re-scan par instance.

    Implémente le re-scan automatique lors de l'apparition/disparition d'une base
    dans bases-dir, sans introduire d'état partagé entre instances (§ 4.4.a) :
    chaque instance du serveur porte son propre observateur, qui déclenche le
    re-scan de cette même instance uniquement.
    """

    def __init__(self, hub_server: HubServer) -> None:
        super().__init__()
        self._hub_server = hub_server

    def on_created(self, event) -> None:
        """Répertoire créé dans bases-dir : possiblement une nouvelle base."""
        if isinstance(event, DirCreatedEvent):
            # Ignore les répertoires cachés (cohérent avec Registry.scan § 4.2)
            if event.src_path.split("/")[-1].startswith("."):
                return
            hublog.info(
                f"watcher: répertoire créé dans bases-dir — {event.src_path}"
            )
            # Laisse le contenu du dossier (manifest, knowledge/) s'écrire avant
            # de scanner — voir WATCHER_CREATE_SETTLE_S.
            time.sleep(WATCHER_CREATE_SETTLE_S)
            self._hub_server._silent_rescan("filesystem_watcher")

    def on_deleted(self, event) -> None:
        """Répertoire supprimé de bases-dir : base retirée."""
        if isinstance(event, DirDeletedEvent):
            hublog.info(
                f"watcher: répertoire supprimé de bases-dir — {event.src_path}"
            )
            self._hub_server._silent_rescan("filesystem_watcher")


class HubServer:
    #: Outils servis. La réplique (`replica.py`, § 4.6.d) n'en garde que la
    #: lecture ; le mécanisme d'appel, de re-scan et d'erreur reste celui-ci.
    outils: list[ToolSpec] = TOOLS

    #: Une instance qui n'a pas de canal vers son client n'émet pas
    #: `tools/list_changed` (§ 4.4.f, rév. 4.9) : l'instance HTTP sans session.
    notifications: bool = True

    def __init__(self, config: HubConfig) -> None:
        self.config = config
        self._par_nom = {spec.name: spec for spec in self.outils}
        self.registry = Registry(config)
        self._lock = threading.Lock()
        #: Un seul parcours de `bases-dir` à la fois dans l'instance ; un appelant
        #: dont le re-scan est retenu l'attend plutôt que de lire un registre
        #: que le parcours en cours est en train de remplacer.
        self._scan_lock = threading.Lock()
        #: Dernier re-scan silencieux **par déclencheur** (§ 4.4.c). Les clés
        #: sont bornées : les noms de `RESCAN_BEFORE`, plus `UNKNOWN_BASE`, plus
        #: `filesystem_watcher` (re-scan automatique par instance, sans état
        #: partagé), plus `web` (pages de `okf-hub web`, § 5 bis.2 : le processus
        #: web n'a pas de session MCP, mais réutilise ce même mécanisme), plus
        #: `replica` (bascule d'une copie dans la réplique, § 4.6.d). Pour une
        #: instance HTTP, il vaut pour tous ses appelants (§ 4.4.f).
        self._last_silent_rescan: dict[str, float] = {}
        #: Changement de la liste des bases vu par l'observateur et pas encore
        #: notifié. Son re-scan tourne hors de toute requête, sans session à
        #: qui émettre `tools/list_changed` ; le re-scan suivant de `kb_list`
        #: ne voyait plus de différence et la notification se perdait. Le
        #: premier appel d'outil qui suit la porte à la place.
        self._list_changed_pending = False
        self.registry.scan()

        # Observateur filesystem sur bases-dir : re-scan automatique par instance
        # lors de l'apparition/disparition d'une base, sans état partagé (§ 4.4.a).
        self._observer = Observer()
        self._observer.schedule(
            _BasesWatcher(self), str(config.bases_dir), recursive=False
        )
        self._observer.start()
        hublog.info(f"watcher démarré sur {config.bases_dir}")

    # --- re-scan silencieux (§ 4.4.c) ---------------------------------------

    def _silent_rescan(self, trigger: str) -> tuple[bool, bool]:
        """Rescan sous cooldown. Retourne (rescan effectué, liste changée).

        Le cooldown est compté **par déclencheur**. Un compteur commun laissait
        le re-scan proactif de `kb_list` étouffer le re-scan compensatoire
        d'`UNKNOWN_BASE` : lister puis appeler une base importée dans la foulée
        rendait l'erreur sans nouvelle tentative, alors que la rév. 4 garantit
        l'inverse. Chaque déclencheur garde donc son propre garde-fou anti-spam.

        **Le cooldown ne retient pas un répertoire qui a changé** (rév. 4.9) : si
        les entrées de `bases-dir` ne sont plus celles du dernier parcours
        (noms, cibles des liens — `signature_bases_dir`), le re-scan a lieu
        malgré lui. Le cooldown d'une instance HTTP vaut pour tous ses
        appelants : sans cette condition, le re-scan d'`UNKNOWN_BASE` consommé par
        l'un rendait l'erreur à l'autre, la base pourtant sur le disque. Même
        mécanisme, même point d'entrée, une condition de plus.
        """
        signature = signature_bases_dir(self.config.bases_dir)
        with self._lock:
            now = time.monotonic()
            last = self._last_silent_rescan.get(trigger)
            if (
                last is not None
                and now - last < SILENT_RESCAN_COOLDOWN_S
                and signature == self.registry.signature
            ):
                retenu = True
            else:
                retenu = False
                self._last_silent_rescan[trigger] = now
                # Posée sous le verrou : un second appelant qui arrive avant que le
                # parcours ne commence ne le recommence pas, il l'attend.
                self.registry.signature = signature
        if retenu:
            hublog.info(f"re-scan silencieux ignoré (cooldown) — {trigger}")
            # Un parcours déjà en cours est celui que cet appelant attend : il ne
            # rend la main qu'une fois le registre à jour.
            with self._scan_lock:
                pass
            return False, False
        hublog.info(f"re-scan silencieux déclenché par {trigger}")
        with self._scan_lock:
            report = self.registry.scan()
        if report.changed and trigger == "filesystem_watcher":
            with self._lock:
                self._list_changed_pending = True
        return True, report.changed

    def _take_list_changed_pending(self) -> bool:
        """Consomme le changement laissé par l'observateur (voir `__init__`)."""
        with self._lock:
            pending, self._list_changed_pending = self._list_changed_pending, False
        return pending

    def _registre_pour(self, ctx: ServerRequestContext) -> Registry:
        """Le registre que voit l'appelant. Ici, tout le registre de l'instance ;
        la réplique y applique la visibilité de l'appelant (§ 4.6.d). Appelé
        hors de la boucle d'événements : il peut re-scanner."""
        return self.registry

    async def _registre(self, ctx: ServerRequestContext) -> Registry:
        return await anyio.to_thread.run_sync(lambda: self._registre_pour(ctx))

    # --- handlers MCP -------------------------------------------------------

    async def on_list_tools(
        self, ctx: ServerRequestContext, params
    ) -> types.ListToolsResult:
        # Les descriptions sont recalculées à chaque appel : elles énumèrent les
        # bases connues (§ 5.1) et suivent donc l'état courant du registre.
        registry = await self._registre(ctx)
        tools = [
            types.Tool(
                name=spec.name,
                description=spec.describe(registry),
                input_schema=spec.schema,
                output_schema=spec.output_schema,
                annotations=spec.annotations,
            )
            for spec in self.outils
        ]
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(
        self, ctx: ServerRequestContext, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        spec = self._par_nom.get(params.name)
        if spec is None:
            return _error(ToolError("NOT_FOUND", f"outil inconnu : {params.name}"))
        arguments = dict(params.arguments or {})

        notify_changed = self._take_list_changed_pending()

        # § B2 : un kb_list répond depuis l'état réel du disque, pas depuis un
        # registre figé au démarrage de l'instance. Même mécanisme et même
        # cooldown que le re-scan sur UNKNOWN_BASE (§ 4.4.c), compteur distinct.
        if spec.name in RESCAN_BEFORE:
            _, changed = await anyio.to_thread.run_sync(
                lambda: self._silent_rescan(spec.name)
            )
            notify_changed = notify_changed or changed

        registry = await self._registre(ctx)
        try:
            text = await anyio.to_thread.run_sync(
                lambda: spec.run(registry, arguments)
            )
        except ToolError as exc:
            if exc.code == UNKNOWN_BASE:
                # Atténuation § 4.4.c : la base a peut-être été importée depuis
                # le démarrage de cette instance. On re-scanne puis on retente
                # une fois avant de rendre l'erreur.
                rescanned, changed = await anyio.to_thread.run_sync(
                    lambda: self._silent_rescan(UNKNOWN_BASE)
                )
                notify_changed = notify_changed or changed
                if rescanned:
                    registry = await self._registre(ctx)
                    try:
                        text = await anyio.to_thread.run_sync(
                            lambda: spec.run(registry, arguments)
                        )
                    except ToolError as retry_exc:
                        await self._notifier(ctx, notify_changed)
                        return _error(retry_exc)
                    else:
                        await self._notifier(ctx, notify_changed)
                        return _ok(text)
            await self._notifier(ctx, notify_changed)
            hublog.info(f"{spec.name} → {exc.code}: {exc.message}")
            return _error(exc)
        except Exception as exc:  # défaillance réelle (§ 5, IO_ERROR)
            hublog.error(f"{spec.name} : défaillance non prévue — {exc!r}")
            return _error(ToolError(IO_ERROR, f"{type(exc).__name__}: {exc}"))

        if spec.name == "kb_hub_rescan" and self.registry.last_report.changed:
            notify_changed = True
        await self._notifier(ctx, notify_changed)
        return _ok(text)

    async def _notifier(self, ctx: ServerRequestContext, changed: bool) -> None:
        if self.notifications:
            await _maybe_notify(ctx, changed)

    def stop(self) -> None:
        """Arrête proprement l'observateur filesystem."""
        if self._observer.is_alive():
            self._observer.stop()
            self._observer.join(timeout=2.0)
            hublog.info("watcher arrêté")

    def _instructions(self) -> str:
        return _instructions(self.registry)

    def build(self) -> Server:
        return Server(
            SERVER_NAME,
            version=SERVER_VERSION,
            instructions=self._instructions(),
            on_list_tools=self.on_list_tools,
            on_call_tool=self.on_call_tool,
        )


#: Bases « meta » : elles documentent le hub lui-même plutôt qu'un domaine
#: métier. Signalées dans les instructions du serveur, qui sont le seul texte
#: qu'une session reçoit sans dépenser d'appel d'outil — et donc le seul endroit
#: d'où l'on peut rendre le guide découvrable.
META_BASES = {
    "okf-hub-guide": (
        "mode d'emploi de ce hub — séquences d'appels, stratégie de recherche, "
        "ce qu'est une proposition recevable, cycle de vie d'une base"
    ),
    "okf-hub-feedback": (
        "retours d'usage sur l'outillage du hub lui-même, roadmap et limitations "
        "connues"
    ),
}


def _instructions(registry: Registry) -> str:
    """Instructions du serveur, complétées des bases meta réellement déployées.

    Ne jamais annoncer une base absente : une session qui appellerait un guide
    inexistant dépenserait un aller-retour pour un UNKNOWN_BASE.
    """
    base = (
        "Ce hub expose des bases de connaissance markdown versionnées en git. "
        "Lecture : kb_list, kb_search, kb_read, kb_find, kb_governance. "
        "kb_find répond aux questions structurées (« quels documents de tel type, "
        "avec telle section ? ») par un total exact : zéro établit une absence. "
        "Contribution : kb_propose dépose une proposition dans "
        "proposals/pending/ — le corpus n'est jamais modifié directement, seul le "
        "rôle gestionnaire intègre — et kb_proposal_status en restitue le verdict "
        "une fois la revue passée."
    )
    connues = registry.bases
    lignes = [f"- {nom} : {objet}" for nom, objet in META_BASES.items() if nom in connues]
    if not lignes:
        return base
    return base + "\n\nBases décrivant le hub lui-même :\n" + "\n".join(lignes)


async def _maybe_notify(ctx: ServerRequestContext, changed: bool) -> None:
    """Émet tools/list_changed si la liste des bases a changé (§ 4.2).

    Certains clients ignorent cette notification : la correction fonctionnelle
    ne doit jamais en dépendre — le re-scan sur UNKNOWN_BASE (§ 4.4.c) couvre
    le besoin.
    """
    if not changed:
        return
    try:
        await ctx.session.send_tool_list_changed()
    except Exception as exc:
        hublog.warning(f"notification tools/list_changed non délivrée : {exc!r}")


def _ok(sortie: str | Sortie) -> types.CallToolResult:
    if isinstance(sortie, Sortie):
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=sortie.texte)],
            structured_content=sortie.donnees,
        )
    return types.CallToolResult(content=[types.TextContent(type="text", text=sortie)])


def _error(exc: ToolError) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=exc.to_text())], is_error=True
    )
