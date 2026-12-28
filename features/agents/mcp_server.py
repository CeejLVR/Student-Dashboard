"""Model Context Protocol server over stdin/stdout: `python cli.py mcp --agent claude-code`.

Written against the 2026-07-28 revision (no handshake, server/discover) and also answers the older
`initialize` handshake, so current and older clients both work. Nothing listens on the network.
Spec: https://modelcontextprotocol.io/specification/2026-07-28/basic
"""
from __future__ import annotations

import json
import sys

from common.db import connect
from features.agents import access, skills
from features.agents.tools import GUIDE, Session

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
META = "io.modelcontextprotocol/"
SERVER = {"name": "study-hub", "title": "Study Hub", "version": "1.0.0"}
CAPABILITIES = {"tools": {}, "prompts": {}}


class RpcError(Exception):
    def __init__(self, code: int, message: str, data=None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


class Server:
    def __init__(self, session: Session):
        self.s = session

    def handle(self, msg) -> dict | None:
        """Answer one JSON-RPC message. Notifications get no answer."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            if isinstance(msg, dict) and ("result" in msg or "error" in msg):
                return None
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
        if "id" not in msg:
            return None
        try:
            params = msg.get("params") or {}
            if not isinstance(params, dict):
                raise RpcError(-32602, "params must be an object")
            version = (params.get("_meta") or {}).get(META + "protocolVersion")
            if version is not None and version != MODERN:
                raise RpcError(-32022, "Unsupported protocol version", {"supported": [MODERN, *LEGACY], "requested": version})
            result = self.dispatch(msg["method"], params)
            if version:
                result = {"resultType": "complete", **result, "_meta": {META + "serverInfo": SERVER}}
                if msg["method"] in ("server/discover", "tools/list", "prompts/list"):
                    result = {**result, "ttlMs": 0, "cacheScope": "private"}
            return {"jsonrpc": "2.0", "id": msg["id"], "result": result}
        except RpcError as e:
            err = {"code": e.code, "message": e.message, **({"data": e.data} if e.data else {})}
        except Exception as e:
            print(f"study-hub: {e!r}", file=sys.stderr)
            err = {"code": -32603, "message": f"{e.__class__.__name__}: {e}"}
        return {"jsonrpc": "2.0", "id": msg["id"], "error": err}

    def dispatch(self, method: str, p: dict) -> dict:
        if method == "server/discover":
            return {"supportedVersions": [MODERN], "capabilities": CAPABILITIES, "instructions": GUIDE}
        if method == "initialize":
            asked = p.get("protocolVersion")
            return {"protocolVersion": asked if asked in LEGACY else LEGACY[0], "capabilities": CAPABILITIES,
                    "serverInfo": SERVER, "instructions": GUIDE}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.s.tools()}
        if method == "tools/call":
            if not isinstance(p.get("name"), str):
                raise RpcError(-32602, "name is required")
            text, ok = self.s.call(p["name"], p.get("arguments"))
            return {"content": [{"type": "text", "text": text}], "isError": not ok}
        if method == "prompts/list":  # skills double as slash commands in Claude Code
            return {"prompts": [{"name": k["name"], "description": k["description"]} for k in self._skills()]}
        if method == "prompts/get":
            text, ok = self.s.call("load_skill", {"name": p.get("name")})
            if not ok:
                raise RpcError(-32602, text)
            return {"messages": [{"role": "user", "content": {"type": "text", "text": text}}]}
        raise RpcError(-32601, f"Method not found: {method}")

    def _skills(self) -> list[dict]:
        self.s.agent = access.connect_as(self.s.conn, self.s.key)
        try:
            access.check_open(self.s.conn, self.s.cfg, self.s.agent)
        except access.Denied:
            return []
        return skills.list_all(self.s.conn, True) if access.can(self.s.agent, "skills") else []


def serve(cfg: dict, key: str, run_id: int | None = None) -> None:
    """Read messages until the client closes stdin. Only protocol messages may go to stdout."""
    out = sys.stdout
    sys.stdout = sys.stderr  # a stray print() in any feature must not corrupt the stream
    for stream in (sys.stdin, out):
        stream.reconfigure(encoding="utf-8", newline="\n")
    server = Server(Session(connect(cfg["paths"]["data_dir"]), cfg, key, run_id))
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            reply = server.handle(json.loads(line))
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out.flush()
