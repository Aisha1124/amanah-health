"""A minimal MCP server over stdio. Standard library only.

MCP here is a protocol for EXPOSING state, not an agent framework: nothing
in it chooses what to call. Each tool is typed (its arguments are checked
against a JSON Schema before it runs), logged with the rule that requested
it, and marked read-only where it is.

Transport: JSON-RPC 2.0, one message per line on stdin/stdout. stdout
carries protocol messages only; logs go to stderr.

Every tool takes a required `requested_by`: the id of the rule that asked
for the call, such as "ask.now" from agent.py or "clinic.read_with_consent"
from a clinic system. It is logged with every call. A call without one is
refused before the tool runs.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, TextIO

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
RULE_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")

REQUESTED_BY = {
    "type": "string",
    "description": "id of the rule that requested this call, e.g. ask.now or "
                   "clinic.read_with_consent; logged with the call",
}

# JSON-RPC error codes
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602

log = logging.getLogger("amanah.mcp")


class ToolArgumentError(ValueError):
    pass


@dataclass
class Tool:
    name: str
    description: str
    properties: dict[str, dict]
    required: list[str]
    handler: Callable[..., Any]
    read_only: bool
    log_args: Callable[[dict], dict] = field(default=lambda args: args)

    @property
    def input_schema(self) -> dict:
        return {"type": "object",
                "properties": {"requested_by": REQUESTED_BY, **self.properties},
                "required": ["requested_by", *self.required],
                "additionalProperties": False}

    def describe(self) -> dict:
        return {"name": self.name, "description": self.description,
                "inputSchema": self.input_schema,
                "annotations": {"readOnlyHint": self.read_only,
                                "destructiveHint": False,   # nothing is ever deleted
                                "idempotentHint": self.read_only,
                                "openWorldHint": False}}


_TYPES = {"string": str, "integer": int, "boolean": bool, "object": dict, "array": list}


def check(schema: dict, value: Any, where: str = "arguments") -> None:
    """Validate `value` against the subset of JSON Schema the tools use."""
    kind = schema.get("type")
    types = kind if isinstance(kind, list) else [kind] if kind else []
    if types:
        ok = any(value is None if t == "null" else
                 isinstance(value, _TYPES[t]) and not (t == "integer" and isinstance(value, bool))
                 for t in types)
        if not ok:
            raise ToolArgumentError(f"{where} must be {' or '.join(types)}")
    if "enum" in schema and value not in schema["enum"]:
        raise ToolArgumentError(f"{where} must be one of {schema['enum']}")
    if isinstance(value, str):
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            raise ToolArgumentError(f"{where} does not match {schema['pattern']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise ToolArgumentError(f"{where} is longer than {schema['maxLength']}")
        if schema.get("minLength") and len(value.strip()) < schema["minLength"]:
            raise ToolArgumentError(f"{where} must not be empty")
    if isinstance(value, dict) and schema.get("type") == "object":
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                raise ToolArgumentError(f"{where}.{name} is required")
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(props)
            if extra:
                raise ToolArgumentError(f"{where}: unknown {sorted(extra)}")
        for name, sub in props.items():
            if name in value:
                check(sub, value[name], f"{where}.{name}")
    if isinstance(value, list) and "items" in schema:
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise ToolArgumentError(f"{where} has more than {schema['maxItems']} items")
        for n, item in enumerate(value):
            check(schema["items"], item, f"{where}[{n}]")


class Server:
    def __init__(self, name: str, version: str, instructions: str):
        self.name, self.version, self.instructions = name, version, instructions
        self.tools: dict[str, Tool] = {}

    def tool(self, name: str, description: str, *, read_only: bool,
             properties: dict | None = None, required: list[str] | None = None,
             log_args: Callable[[dict], dict] | None = None):
        def register(fn):
            self.tools[name] = Tool(name, description, properties or {},
                                    required or [], fn, read_only,
                                    log_args or (lambda args: args))
            return fn
        return register

    # --- JSON-RPC -------------------------------------------------------------

    def handle(self, message: Any) -> dict | None:
        """One incoming message to one response, or None for a notification."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" \
                or not isinstance(message.get("method"), str):
            return _error(message.get("id") if isinstance(message, dict) else None,
                          INVALID_REQUEST, "not a JSON-RPC 2.0 request")
        method, params, mid = message["method"], message.get("params") or {}, message.get("id")
        if "id" not in message:  # a notification: never answered
            return None
        if method == "initialize":
            asked = params.get("protocolVersion")
            return _result(mid, {
                "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": self.version},
                "instructions": self.instructions})
        if method == "ping":
            return _result(mid, {})
        if method == "tools/list":
            return _result(mid, {"tools": [t.describe() for t in self.tools.values()]})
        if method == "tools/call":
            return self._call(mid, params)
        return _error(mid, METHOD_NOT_FOUND, f"unknown method {method!r}")

    def _call(self, mid: Any, params: dict) -> dict:
        tool = self.tools.get(params.get("name"))
        if tool is None:
            log.warning("REFUSED tool=%r reason=no such tool", params.get("name"))
            return _error(mid, INVALID_PARAMS, f"unknown tool {params.get('name')!r}")
        args = params.get("arguments") or {}
        try:
            check(tool.input_schema, args)
            if not RULE_ID.match(args["requested_by"]):
                raise ToolArgumentError("arguments.requested_by must be a rule id "
                                        "such as ask.now or clinic.read_with_consent")
        except ToolArgumentError as e:
            log.warning("REFUSED tool=%s reason=%s", tool.name, e)
            return _error(mid, INVALID_PARAMS, str(e))
        requested_by = args.pop("requested_by")
        log.info("CALL tool=%s requested_by=%s read_only=%s args=%s", tool.name,
                 requested_by, tool.read_only,
                 json.dumps(tool.log_args(args), ensure_ascii=False))
        try:
            value = tool.handler(**args)
        except Exception as e:  # a tool failure is a result the client can read
            log.error("FAILED tool=%s requested_by=%s %s: %s", tool.name,
                      requested_by, type(e).__name__, e)
            return _result(mid, {"content": [{"type": "text",
                                              "text": f"{type(e).__name__}: {e}"}],
                                 "isError": True})
        return _result(mid, {"content": [{"type": "text",
                                          "text": json.dumps(value, ensure_ascii=False,
                                                             indent=2)}],
                             "structuredContent": value, "isError": False})

    # --- stdio loop -------------------------------------------------------------

    def serve(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        stdin = stdin or sys.stdin
        stdout = stdout or sys.stdout
        for stream in (stdin, stdout):
            try:
                stream.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass
        protocol, sys.stdout = stdout, sys.stderr  # stray prints can't corrupt the protocol
        log.info("%s %s ready on stdio", self.name, self.version)
        for line in stdin:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except ValueError:
                reply = _error(None, PARSE_ERROR, "invalid JSON")
            else:
                reply = self.handle(message)
            if reply is not None:
                protocol.write(json.dumps(reply, ensure_ascii=False) + "\n")
                protocol.flush()


def _result(mid: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def setup_logging() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(asctime)s %(name)s %(message)s")
