"""Point d'entrée : serveur MCP, en stdio (§ 4.3) ou, depuis la rév. 4.9, en HTTP (§ 4.4.f)."""

from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path

import anyio
from mcp.server.stdio import stdio_server

from . import bootstrap, hublog, remote_sync
from .config import SCOPES, HubConfig
from .server import HubServer

TRANSPORTS = ("stdio", "http")


def _default_hub_root() -> Path:
    env = os.environ.get("OKF_HUB_ROOT")
    if env:
        return Path(env)
    # Par défaut : la racine du dépôt du hub (src/okf_hub/__main__.py → ../../..).
    return Path(__file__).resolve().parents[2]


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="okf-hub",
        description="Serveur MCP du OKF Bundle Hub (transport stdio, ou HTTP avec --transport http).",
    )
    parser.add_argument(
        "--hub-root",
        type=Path,
        default=None,
        help="Racine du hub (contenant hub-config.yaml). Défaut : $OKF_HUB_ROOT "
        "ou la racine du dépôt du hub.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Duplique le journal sur la sortie d'erreur (stdout est réservé au protocole).",
    )
    parser.add_argument(
        "--scope",
        choices=SCOPES,
        default=None,
        help="Périmètre de l'instance (§ 4.6.b) : « shared » ne voit que les bases "
        "de `shared-bases` (hub-config.local.yaml), « private » que les autres. "
        "Sans cette option, toutes les bases.",
    )
    parser.add_argument(
        "--transport",
        choices=TRANSPORTS,
        default="stdio",
        help="Transport MCP de l'instance (§ 4.4.f) : « stdio » (défaut, une instance "
        "par client) ou « http » (un processus permanent, MCP streamable HTTP sur "
        "/mcp, sans session ; adresse, port et pairs admis dans la clé `http` de "
        "hub-config.local.yaml).",
    )
    sous_commandes = parser.add_subparsers(dest="command")
    setup_parser = sous_commandes.add_parser(
        "setup",
        help="Point d'entrée d'installation unique : identité git, clé(s) SSH, "
        "détection/configuration du client MCP installé, bootstrap des bases "
        "livrées. N'écrase aucune procédure documentée au README, ne fait que "
        "les enchaîner quand elles sont détectables sans deviner de secret. "
        "Les options globales (--hub-root, --verbose) se placent avant "
        "« setup » : `okf-hub --hub-root <chemin> setup`.",
    )
    setup_parser.add_argument(
        "-y", "--yes",
        action="store_true",
        help="Non interactif : ne demande pas l'identité git si elle est "
        "encore inconnue, saute l'étape plutôt que d'attendre une saisie.",
    )
    catalog_parser = sous_commandes.add_parser(
        "catalog",
        help="Catalogue des bases connues : list, show, add, remove, import, "
        "retire. Ajouter une base devient « en choisir une dans une liste » "
        "plutôt que connaître et taper son URL git exacte ; retire son cycle "
        "de retrait, jamais outillé jusqu'ici. Voir `okf-hub catalog -h` "
        "(après ce premier mot) pour le détail de chaque sous-action. Les "
        "options globales (--hub-root, --verbose) se placent avant "
        "« catalog », comme pour « setup ».",
    )
    catalog_parser.add_argument("catalog_argv", nargs=argparse.REMAINDER)
    web_parser = sous_commandes.add_parser(
        "web",
        help="Interface web de consultation des bases, en lecture seule (§ 5 bis). "
        "Écoute sur une adresse de bouclage seulement ; réglages dans la clé "
        "`web` de hub-config.local.yaml. Les options globales se placent avant "
        "« web », comme pour « setup ».",
    )
    web_parser.add_argument("--host", default=None, help="Adresse de bouclage (défaut : 127.0.0.1).")
    web_parser.add_argument("--port", type=int, default=None, help="Port (défaut : 8077).")
    replica_parser = sous_commandes.add_parser(
        "replica",
        help="Réplique en lecture des bases partagées (§ 4.6.d) : sert MCP sur HTTP "
        "(/mcp) derrière un proxy inverse, réglages dans la clé `replica` de "
        "hub-config.local.yaml. `okf-hub replica receive <base>`, lancé par le hook "
        "post-receive du dépôt d'une base, en bascule la copie servie.",
    )
    replica_parser.add_argument("replica_argv", nargs="*", help="rien, ou « receive <base> ».")
    replica_parser.add_argument("--host", default=None, help="Adresse d'écoute.")
    replica_parser.add_argument("--port", type=int, default=None, help="Port (défaut : 8078).")
    publish_parser = sous_commandes.add_parser(
        "publish",
        help="Publie une base partagée vers sa réplique (§ 4.6.c) : vérifie qu'elle "
        "figure dans `shared-bases`, passe la garde de confidentialité et le "
        "détecteur de secrets sur ce qui part, puis pousse vers `publish-remote` "
        "en avance rapide seulement. Un refus n'envoie rien.",
    )
    publish_parser.add_argument("base", help="`name` de la base à publier.")
    publish_parser.add_argument(
        "--dry-run", action="store_true",
        help="Passe les gardes sans rien envoyer.",
    )
    receive_parser = sous_commandes.add_parser(
        "receive",
        help="Reçoit des propositions d'un canal de l'opérateur (§ 4.6.f) : une note "
        "JSON par ligne sur l'entrée standard, un verdict JSON par note sur la sortie. "
        "N'écrit que dans les bases partagées, après les gardes de « publish ». "
        "Demande --scope shared, placé avant « receive ».",
    )
    receive_parser.add_argument(
        "--submitted-by", required=True,
        help="Qui dépose, au sens de kb_propose (`process:<id>`) : le releveur du canal. "
        "L'émetteur de chaque note est dans son champ `from`.",
    )
    receive_parser.add_argument(
        "--model", default=None,
        help="Modèle qui choisit la base des notes qui n'en nomment pas (défaut : celui de claude).",
    )
    args = parser.parse_args(argv)
    if args.command and args.transport != "stdio":
        parser.error(
            f"--transport {args.transport} ne vaut que pour le serveur MCP lui-même, "
            f"pas pour « {args.command} »"
        )
    return args


async def _tee_read_stream(source, sink) -> None:
    """Transmet chaque message du transport inchangé, mais journalise les
    `Exception` qui y transitent.

    Le transport stdio du SDK lit du JSON-RPC délimité par sauts de ligne : un
    message que le client n'a pas encodé correctement (par exemple un `content`
    dont un guillemet, un antislash ou un saut de ligne n'est pas échappé, ce
    qui coupe la ligne en fragments illisibles) est rejeté *avant* d'atteindre
    le moindre outil `kb_*`, sous forme d'objet `Exception` posé sur le flux de
    lecture. Sans ce point d'observation, le SDK renvoie l'erreur au client et
    laisse tomber l'objet en silence : côté hub, l'appel n'apparaît nulle part
    dans le journal — ni succès, ni `INVALID_INPUT` — ce qui rend un `kb_propose`
    « cassé » indiscernable d'un `kb_propose` jamais émis (post-mortem
    `ARCHITECTURE.md` § 5 ter). On journalise donc l'événement, sans le corps du
    message (qui peut être volumineux ou justement corrompu), puis on le
    réémet tel quel : le SDK garde exactement le comportement protocolaire qu'il
    aurait eu sans ce relais.
    """
    async with sink:
        async for item in source:
            if isinstance(item, Exception):
                hublog.info(
                    "transport : message client rejeté avant tout outil — "
                    "JSON-RPC illisible, souvent des arguments mal échappés "
                    "(guillemet, antislash ou saut de ligne brut dans un champ "
                    f"comme 'content') — {type(item).__name__}"
                )
            await sink.send(item)


async def _serve(server) -> None:
    async with stdio_server() as (read_stream, write_stream):
        # Relais d'observation sur le flux de lecture : cf. _tee_read_stream.
        # Tampon nul, comme les flux internes du SDK — aucune mise en file.
        send, recv = anyio.create_memory_object_stream(0)
        async with anyio.create_task_group() as tg:
            tg.start_soon(_tee_read_stream, read_stream, send)
            await server.run(recv, write_stream, server.create_initialization_options())
            tg.cancel_scope.cancel()


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    hub_root = (args.hub_root or _default_hub_root()).resolve()

    if getattr(args, "command", None) == "setup":
        from .setup_cmd import run_setup

        return run_setup(hub_root, interactive=not args.yes)

    if getattr(args, "command", None) == "catalog":
        from .catalog_cmd import main as catalog_main

        return catalog_main(hub_root, args.catalog_argv)

    try:
        config = HubConfig.load(hub_root)
    except (OSError, ValueError) as exc:
        print(f"okf-hub: configuration invalide ({hub_root}) : {exc}", file=sys.stderr)
        return 2

    config = config.with_scope(args.scope)

    hublog.configure(config.log_file, echo_stderr=args.verbose)

    if getattr(args, "command", None) == "web":
        return _web(config, args)

    if getattr(args, "command", None) == "replica":
        from .replica import main as replica_main

        return replica_main(config, args.replica_argv, host=args.host, port=args.port)

    if getattr(args, "command", None) == "publish":
        from .publication import main as publish_main

        return publish_main(config, args.base, dry_run=args.dry_run)

    if getattr(args, "command", None) == "receive":
        from .reception import main as receive_main

        return receive_main(config, args.submitted_by, modele=args.model)

    http = None
    if args.transport == "http":
        from .transport_http import ConfigHttpInvalide, HttpConfig

        try:
            http = HttpConfig.depuis(config.http)
        except ConfigHttpInvalide as exc:
            print(f"okf-hub --transport http : configuration invalide : {exc}", file=sys.stderr)
            return 2

    hublog.info(
        f"démarrage — hub_root={config.hub_root} bases_dir={config.bases_dir} "
        f"read_toc_threshold={config.read_toc_threshold}"
        + (f" scope={config.scope}" if config.scope else "")
        + f" transport={args.transport}"
    )

    # Les bases livrées avec le hub (bundles/) sont installées avant la
    # découverte, pour qu'une installation neuve ne démarre pas muette. Ne crée
    # que ce qui manque, ne lève jamais, et supporte des instances concurrentes
    # (§ 4.4) — voir bootstrap.py.
    if config.bootstrap_bundles:
        for nom in bootstrap.deploy_missing(config):
            hublog.info(f"première installation de la base livrée '{nom}'")

    # Synchronisation fast-forward-only des bases ayant un remote, avant la
    # première découverte (§ 4.5). Point unique et explicite du cycle de vie
    # de cette instance : aucun état partagé, aucun démon (§ 4.4). Ne lève
    # jamais — remote absent/injoignable ou divergence sont journalisés sans
    # empêcher le démarrage, voir remote_sync.py.
    if config.sync_on_start:
        remote_sync.sync_all(config)

    if http is not None:
        # Même instance, autre transport (§ 4.4.f) : tout ce qui précède vaut tel quel.
        from .transport_http import main as http_main

        try:
            return http_main(config, http, verbose=args.verbose)
        finally:
            hublog.info("arrêt")
            hublog.close()

    hub = HubServer(config)
    try:
        anyio.run(_serve, hub.build())
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        hub.stop()
        hublog.info("arrêt")
        hublog.close()
    return 0


def _web(config: HubConfig, args: argparse.Namespace) -> int:
    """`okf-hub web` : un processus distinct des instances MCP (§ 5 bis.2).

    Ni installation de bases livrées, ni synchronisation remote : ce processus
    n'écrit rien. Il réutilise le mécanisme de re-scan de `HubServer` — un seul
    mécanisme, un compteur par déclencheur (§ 4.4.c) —, sans session MCP.
    """
    import uvicorn

    from .web.acces import ConfigWebInvalide, WebConfig
    from .web.app import Hub, creer_app

    try:
        web = WebConfig.depuis(config.web, host=args.host, port=args.port)
    except ConfigWebInvalide as exc:
        print(f"okf-hub web : configuration invalide : {exc}", file=sys.stderr)
        return 2
    hub = HubServer(config)
    application = Hub(hub.registry, web, lambda: hub._silent_rescan("web"))
    # Charge les modèles et les dates de commit en arrière-plan : la première
    # page ne paie pas les quelques secondes d'un hub de plusieurs milliers de
    # documents, ni le `git log` d'un gros historique pour les dérives.
    def prechauffer() -> None:
        for nom in application.lecteur.modeles():
            application.lecteur.derives(nom)

    threading.Thread(target=prechauffer, name="prechauffage", daemon=True).start()
    mode = "équipe" if web.equipe else "local"
    hublog.info(f"web : démarrage en mode {mode} sur http://{web.host}:{web.port}/")
    print(f"okf-hub web — mode {mode} — http://{web.host}:{web.port}/", file=sys.stderr)
    try:
        uvicorn.run(
            creer_app(application),
            host=web.host,
            port=web.port,
            log_level="info" if args.verbose else "warning",
            # L'en-tête d'identité ne vient que du proxy local : uvicorn ne doit
            # pas réécrire l'adresse du client depuis X-Forwarded-For.
            proxy_headers=False,
        )
    finally:
        hub.stop()
        hublog.info("web : arrêt")
        hublog.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
