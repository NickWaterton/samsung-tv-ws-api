"""
A fake Frame TV for tests: a real websocket server speaking the art channel protocol, the REST api on
the same port, and content-sharing (d2d) sockets for thumbnails and uploads.

Art replies are replayed from a diagnose report recorded on a real TV (tests/fixtures/devices), so
tests exercise the real wire format: reply shapes, ids, error events, and how each art API version
treats a request it doesn't know (2.03 answers error -9, 4.3.4.0 and later don't answer at all).

Tests drive TV behaviour with: push() (send an event), drop() (cut the connection with no close
frame, as a TV going to standby does), refuse (refuse new connections), silent (requests not to
answer), and before_ready (events sent between ms.channel.connect and ms.channel.ready).

Note tests/conftest.py makes asyncio.sleep return at once, so nothing here sleeps.
"""

import asyncio
import copy
import json
from http import HTTPStatus
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.http11 import Request, Response

DEVICES = Path(__file__).parent / "fixtures" / "devices"


def load_report(name: str) -> Dict[str, Any]:
    with open(DEVICES / name, encoding="utf-8") as file:
        return json.load(file)  # type: ignore[no-any-return]


def thumbnail_stream(files: List[Tuple[str, bytes]], cut_after: Optional[int] = None) -> bytes:
    """the bytes a TV sends on a thumbnail socket: per file a length, a JSON header and the file"""
    out = b""
    for num, (content_id, data) in enumerate(files):
        header = json.dumps(
            {"num": num, "total": len(files), "fileID": content_id, "fileType": "jpg", "fileLength": len(data)}
        ).encode()
        out += len(header).to_bytes(4, "big") + header + data
    return out if cut_after is None else out[:cut_after]


class FakeTV:
    def __init__(self, report: str) -> None:
        self.report = load_report(report)
        self.api_version: str = self.report["art_api_version"]
        self.legacy_ids = self.api_version.startswith("2.")   # 2.03 replies with id, 4.3.4.0+ with request_id
        self.rest: Dict[str, Any] = copy.deepcopy(self.report["rest"])
        self.replies: Dict[str, List[Dict[str, Any]]] = {}
        for entry in self.report["raw"]:
            if "response" in entry:
                self.replies.setdefault(entry["request"]["request"], []).append(entry["response"])
        self.art_mode = "on"
        self.received: List[Dict[str, Any]] = []      # every art request, in order
        self.silent: Set[str] = set()                  # requests the TV ignores
        self.drop_on: Set[str] = set()                 # requests that make the TV cut the connection
        self.before_ready: List[Dict[str, Any]] = []   # events sent before ms.channel.ready
        self.refuse = False
        self.thumbnails: List[Tuple[str, bytes]] = [("MY_F0001", b"\xff\xd8thumbnail")]
        self.thumbnail_cut_after: Optional[int] = None
        self.uploads: List[bytes] = []
        self.connections: List[ServerConnection] = []
        self.connected = asyncio.Event()
        self.port = 0
        self._server: Optional[Server] = None
        self._d2d_servers: List[asyncio.base_events.Server] = []

    async def __aenter__(self) -> "FakeTV":
        self._server = await serve(self._handler, "127.0.0.1", 0, process_request=self._process_request)
        self.port = self._server.sockets[0].getsockname()[1]   # type: ignore[union-attr]
        return self

    async def __aexit__(self, *args: Any) -> None:
        for server in self._d2d_servers:
            server.close()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    # -- REST and connection handling

    def _process_request(self, connection: ServerConnection, request: Request) -> Optional[Response]:
        if request.headers.get("Upgrade", "").lower() != "websocket":
            if request.path.startswith("/api/v2/"):
                return connection.respond(HTTPStatus.OK, json.dumps(self.rest))
            return connection.respond(HTTPStatus.NOT_FOUND, "")
        if self.refuse:
            return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "")
        return None

    async def _handler(self, connection: ServerConnection) -> None:
        self.connections.append(connection)
        await connection.send(json.dumps({"event": "ms.channel.connect", "data": {"token": "12345678"}}))
        for event in self.before_ready:
            await connection.send(json.dumps(event))
        await connection.send(json.dumps({"event": "ms.channel.ready", "data": {}}))
        self.connected.set()
        try:
            async for message in connection:
                await self._art_request(connection, json.loads(message))
        except Exception:
            pass
        finally:
            self.connections.remove(connection)

    async def push(self, event: Dict[str, Any]) -> None:
        """send an art event to every client, eg {'event': 'go_to_standby'}"""
        for connection in list(self.connections):
            await connection.send(self._d2d(event))

    def drop(self) -> None:
        """cut every connection without a close frame, as a TV does after going to standby"""
        self.connected.clear()
        for connection in list(self.connections):
            connection.transport.abort()

    @staticmethod
    def _d2d(data: Dict[str, Any]) -> str:
        return json.dumps({"event": "d2d_service_message", "data": json.dumps(data)})

    # -- art requests

    def _ids(self, request: Dict[str, Any]) -> Dict[str, Any]:
        if self.legacy_ids:
            return {"id": request.get("id"), "target_client_id": "client"}
        return {"request_id": request.get("request_id", request.get("id"))}

    async def _art_request(self, connection: ServerConnection, message: Dict[str, Any]) -> None:
        request = json.loads(message.get("params", {}).get("data", "{}"))
        name = request.get("request")
        self.received.append(request)
        if name in self.drop_on:
            self.drop()
            return
        if name in self.silent:
            return
        reply = await self._reply(name, request)
        if reply is None:
            return
        reply.update(self._ids(request))
        await connection.send(self._d2d(reply))
        if name == "set_artmode_status":
            await connection.send(self._d2d({"event": "art_mode_changed", "status": self.art_mode}))

    def _error(self, name: Optional[str], request: Dict[str, Any], code: str) -> Dict[str, Any]:
        return {"event": "error", "error_code": code, "request_data": json.dumps(request)}

    async def _reply(self, name: Optional[str], request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if name == "get_artmode_status":
            event = "artmode_status" if self.legacy_ids else "get_artmode_status"
            return {"event": event, "value": self.art_mode}
        if name == "set_artmode_status":
            self.art_mode = request.get("value", self.art_mode)
            return {"event": "set_artmode_status", "value": self.art_mode}
        if name == "get_thumbnail_list" and self.legacy_ids:
            # 2.03 hands it to the get_thumbnail handler, which finds no content_id (seen on a 2021 Frame)
            return self._error(name, request, "-1")
        if name in ("get_thumbnail", "get_thumbnail_list"):
            return {"event": name, "conn_info": json.dumps(await self._serve_thumbnails())}
        if name == "send_image":
            return {"event": "ready_to_use", "conn_info": json.dumps(await self._serve_upload(request))}
        if name in self.replies:
            return copy.deepcopy(self.replies[name][0])
        # 2.03 answers a request it doesn't know with -9, 4.3.4.0 and 6.0 ignore it
        return self._error(name, request, "-9") if self.legacy_ids else None

    # -- content-sharing sockets

    async def _d2d_server(self, handle: Any) -> Dict[str, Any]:
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        self._d2d_servers.append(server)
        port = server.sockets[0].getsockname()[1]
        return {"ip": "127.0.0.1", "port": str(port), "key": "secret", "secured": False, "mode": "socket"}

    async def _serve_thumbnails(self) -> Dict[str, Any]:
        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            writer.write(thumbnail_stream(self.thumbnails, self.thumbnail_cut_after))
            await writer.drain()
            writer.close()

        return await self._d2d_server(handle)

    async def _serve_upload(self, request: Dict[str, Any]) -> Dict[str, Any]:
        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            header = json.loads(await reader.readexactly(int.from_bytes(await reader.readexactly(4), "big")))
            assert header["secKey"] == "secret"
            self.uploads.append(await reader.readexactly(int(header["fileLength"])))
            writer.close()
            content_id = "MY_F{:04d}".format(len(self.uploads))
            added = {"event": "image_added", "content_id": content_id}
            if self.legacy_ids:
                added.update({"id": request.get("id"), "target_client_id": "client"})
            await self.push(added)

        return await self._d2d_server(handle)
