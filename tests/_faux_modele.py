"""Un faux modèle : sert l'API Messages en local et joue une liste d'appels d'outils.

Le vrai `claude` exécute ces appels sous ses vraies permissions : ce qui est
essayé est son moteur de permissions, pas l'obéissance d'un modèle. `@@`, dans
un appel, vaut le dossier courant de la session (un dossier `okf-ranger-…`).
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@dataclass
class Rendu:
    outil: str
    entree: dict
    refus: bool
    texte: str


class FauxModele:
    def __init__(self, appels: list[tuple[str, dict]]) -> None:
        self.appels = appels
        self.outils: list[str] = []
        self.rendus: list[Rendu] = []
        modele = self

        class Requete(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def _repondre(self, type_mime: str, corps: bytes) -> None:
                self.send_response(200)
                self.send_header("content-type", type_mime)
                self.send_header("content-length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def do_GET(self):
                self._repondre("application/json", b"{}")

            def do_POST(self):
                brut = self.rfile.read(int(self.headers.get("content-length", 0))).decode("utf-8")
                if "/v1/messages" not in self.path or "count_tokens" in self.path:
                    self._repondre("application/json", b'{"input_tokens": 1}')
                    return
                self._repondre("text/event-stream", modele._tour(json.loads(brut), brut))

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Requete)
        self.adresse = f"http://127.0.0.1:{self._serveur.server_address[1]}"

    def __enter__(self) -> "FauxModele":
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()

    def _tour(self, demande: dict, brut: str) -> bytes:
        blocs = [{"type": "text", "text": "fini"}]
        if demande.get("tools"):
            faits = [
                c for m in demande["messages"] if isinstance(m["content"], list)
                for c in m["content"] if c.get("type") == "tool_result"
            ]
            self.outils = self.outils or [o["name"] for o in demande["tools"]]
            dossier = re.search(r"/[^\s\"'()]*/okf-ranger-[A-Za-z0-9_-]+", brut)
            appels = json.loads(json.dumps(self.appels).replace("@@", dossier.group(0) if dossier else "@@"))
            if len(faits) < len(appels):
                nom, entree = appels[len(faits)]
                blocs = [{"type": "tool_use", "id": f"toolu_{len(faits):04d}", "name": nom, "input": entree}]
            else:
                self.rendus = [
                    Rendu(nom, entree, bool(f.get("is_error")), _texte(f["content"]))
                    for (nom, entree), f in zip(appels, faits)
                ]
        return _flux(demande.get("model", "faux"), blocs)


def _texte(contenu) -> str:
    return contenu if isinstance(contenu, str) else "\n".join(c.get("text", "") for c in contenu)


def _flux(modele: str, blocs: list[dict]) -> bytes:
    evenements: list[dict] = [{"type": "message_start", "message": {
        "id": "msg_1", "type": "message", "role": "assistant", "model": modele, "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}}]
    for i, bloc in enumerate(blocs):
        if bloc["type"] == "text":
            debut, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": bloc["text"]}
        else:
            debut = {**bloc, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(bloc["input"])}
        evenements += [
            {"type": "content_block_start", "index": i, "content_block": debut},
            {"type": "content_block_delta", "index": i, "delta": delta},
            {"type": "content_block_stop", "index": i},
        ]
    fin = "tool_use" if blocs[0]["type"] == "tool_use" else "end_turn"
    evenements += [
        {"type": "message_delta", "delta": {"stop_reason": fin, "stop_sequence": None}, "usage": {"output_tokens": 1}},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in evenements).encode()
