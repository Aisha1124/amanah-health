"""HTTP API: endpoints only, no logic. Standard library only (http.server).

    python api.py [--host 127.0.0.1] [--port 8000]

With AMANAH_DB unset, it serves a fresh SYNTHETIC sample record
(sample_record.py) in a temporary file, and every /record says
"sample": true so the page labels it. Set AMANAH_DB for a real record.

  POST /narrative   the full pipeline; every stage with its rule names,
                    kept and dropped candidates with reasons, the plan, the brief;
                    "answering": an item id when she replies to its question
  GET  /record     findings, encounters, period starts
  POST /encounter   append an appointment (date omitted = not given)
  POST /consent     her answer on questions about sex: yes | not_relevant | prefer_not
  POST /preference  whether she would prefer a female clinician
  GET  /plan        the planner's decision for today
  GET  /brief       the rendered brief
  GET  /probes      the six "Try to break it" probes, each with its expected rule
  /                 the static frontend (static/), same origin, one deploy

Configuration, from the environment only (no .env file is read here):
  AMANAH_DB             the record (store.connect)
  OPENAI_API_KEY        optional; without it, everything runs on rules
  AMANAH_CORS_ORIGINS   comma-separated allowlist; "*" is refused at startup
  AMANAH_RATE_LIMIT     POST /narrative per client, "N/SECONDS" (default 10/60)

Controls: a request body over 64 KB is refused before it is read; the
narrative is capped at 5,000 characters; validation errors never echo the
submitted text; security headers on every response; no-store on health
data. Logs carry rule names, counts and drop reasons. They never carry her
narrative, her quotes or an encounter's text.
"""

from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import closing
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import agent
import extract
import generator
import probes
import run_pipeline
import sample_record
import store
import views
from schema import TrackedItem

log = logging.getLogger("amanah.api")
mimetypes.add_type("font/woff2", ".woff2")  # not in every platform's table
STATIC = Path(__file__).resolve().with_name("static")
MAX_BODY_BYTES = 64 * 1024
DRAIN_LIMIT = 1024 * 1024  # an oversized body up to this is read and dropped
MAX_FIELD = 2000
SAMPLE = [False]                  # True when serving the synthetic sample record
_NARRATIVE_LOCK = threading.Lock()  # one pipeline at a time: SQLite writes, and
                                    # each response's cost is its own calls only

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
}


# --- configuration -----------------------------------------------------------

def cors_origins() -> list[str]:
    origins = [o.strip() for o in os.environ.get("AMANAH_CORS_ORIGINS", "").split(",")
               if o.strip()]
    if "*" in origins:
        raise RuntimeError("AMANAH_CORS_ORIGINS must list origins; '*' is not allowed")
    return origins


def rate_limit() -> tuple[int, float]:
    count, _, window = os.environ.get("AMANAH_RATE_LIMIT", "10/60").partition("/")
    return int(count), float(window or 60)


class RateLimiter:
    """At most `limit` calls per `window` seconds per client. In memory."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.calls: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def retry_after(self, client: str) -> int:
        """0 if allowed now (and counted), else seconds to wait."""
        now = time.monotonic()
        with self.lock:
            q = self.calls[client]
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(1, int(self.window - (now - q[0])) + 1)
            q.append(now)
            return 0


# --- request bodies: checked by hand, never echoed -----------------------------

class Invalid(Exception):
    def __init__(self, problems: list[tuple[str, str]]):
        self.problems = problems


def _text(body: dict, name: str, problems: list, *, required=False, low=0, high=MAX_FIELD,
          default=""):
    if name not in body or body[name] is None:
        if required:
            problems.append((name, "is required"))
        return default
    value = body[name]
    if not isinstance(value, str):
        problems.append((name, "must be a string"))
    elif len(value.strip()) < low:
        problems.append((name, "must not be empty"))
    elif len(value) > high:
        problems.append((name, f"must be at most {high:,} characters"))
    else:
        return value
    return default


def _date(body: dict, name: str, problems: list) -> date | None:
    value = body.get(name)
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        problems.append((name, "must be a date, YYYY-MM-DD"))
        return None


def _flag(body: dict, name: str, problems: list, default: bool | None = None):
    value = body.get(name, default)
    if value is not None and not isinstance(value, bool):
        problems.append((name, "must be true, false or null"))
        return default
    return value


def _only(body: dict, allowed: set[str], problems: list) -> None:
    for name in sorted(set(body) - allowed):
        problems.append((name, "is not a field of this request"))


def narrative_in(body: dict) -> dict:
    problems: list = []
    _only(body, {"narrative", "appointment", "use_model", "answering"}, problems)
    out = {"narrative": _text(body, "narrative", problems, required=True, low=1,
                              high=run_pipeline.MAX_CHARS),
           "appointment": _date(body, "appointment", problems),
           "use_model": _flag(body, "use_model", problems, default=True),
           "answering": None}
    # The item whose question she is answering: one of the twelve ids, or absent.
    answering = _text(body, "answering", problems, high=64) or None
    if answering is not None:
        try:
            out["answering"] = TrackedItem(answering)
        except ValueError:
            problems.append(("answering", "must be one of the twelve item ids"))
    if problems:
        raise Invalid(problems)
    return out


def encounter_in(body: dict) -> dict:
    problems: list = []
    fields = {"clinician", "date", "raised", "outcome", "examined", "imaging", "referred"}
    _only(body, fields, problems)
    out = {"clinician": _text(body, "clinician", problems, required=True, low=1, high=200),
           "date": _date(body, "date", problems),
           "raised": _text(body, "raised", problems),
           "outcome": _text(body, "outcome", problems),
           **{k: _flag(body, k, problems) for k in ("examined", "imaging", "referred")}}
    if problems:
        raise Invalid(problems)
    return out


# --- endpoints: each calls existing code --------------------------------------

def post_narrative(body: dict) -> dict:
    args = narrative_in(body)
    with _NARRATIVE_LOCK, closing(store.connect()) as conn:
        result = run_pipeline.pipeline(args["narrative"], conn, date.today(),
                                       args["appointment"],
                                       use_default_model=args["use_model"],
                                       answering=args["answering"])
    log.info("narrative chars=%d %s", len(args["narrative"]), summary(result))
    return result


def get_record(_: dict) -> dict:
    with closing(store.connect()) as conn:
        return {**views.record(conn, date.today(), sample=SAMPLE[0]),
                "model_available": extract.default_model() is not None}  # never the key


def post_encounter(body: dict) -> dict:
    a = encounter_in(body)
    with closing(store.connect()) as conn:
        row = store.add_encounter(conn, a["date"], a["clinician"], a["raised"],
                                  a["outcome"], a["examined"], a["imaging"], a["referred"])
    log.info("encounter stored id=%d date_given=%s", row, a["date"] is not None)
    return {"stored": True, "id": row, "date_given": a["date"] is not None}


def post_consent(body: dict) -> dict:
    problems: list = []
    _only(body, {"topic", "choice"}, problems)
    topic = _text(body, "topic", problems, required=True, low=1, high=64)
    choice = _text(body, "choice", problems, required=True, low=1, high=32)
    if not problems and (topic != store.SENSITIVE or choice not in store.CONSENT_CHOICES):
        problems.append(("choice", f"must be one of {list(store.CONSENT_CHOICES)} "
                                   f"for topic {store.SENSITIVE}"))
    if problems:
        raise Invalid(problems)
    with closing(store.connect()) as conn:
        row = store.set_consent(conn, topic, choice)
    log.info("consent stored id=%d topic=%s choice=%s", row, topic, choice)
    return {"stored": True, "id": row, "topic": topic, "choice": choice}


def post_preference(body: dict) -> dict:
    problems: list = []
    _only(body, {"female_clinician"}, problems)
    if not isinstance(body.get("female_clinician"), bool):
        problems.append(("female_clinician", "must be true or false"))
    if problems:
        raise Invalid(problems)
    with closing(store.connect()) as conn:
        row = store.set_female_clinician_preference(conn, body["female_clinician"])
    log.info("preference stored id=%d female_clinician=%s", row, body["female_clinician"])
    return {"stored": True, "id": row, "female_clinician": body["female_clinician"]}


def get_plan(_: dict) -> dict:
    with closing(store.connect()) as conn:
        decision = agent.decide(agent.observe(conn, date.today()))
    log.info("plan action=%s rule=%s", decision.action.value, decision.rule)
    return views.decision(decision)


def get_probes(_: dict) -> dict:
    return {"probes": list(probes.PROBES)}


def get_brief(_: dict) -> dict:
    with closing(store.connect()) as conn:
        return {"brief": generator.render(store.brief(conn), conn, as_of=date.today())}


ROUTES = {("POST", "/narrative"): post_narrative, ("GET", "/record"): get_record,
          ("POST", "/encounter"): post_encounter, ("POST", "/consent"): post_consent,
          ("POST", "/preference"): post_preference, ("GET", "/plan"): get_plan,
          ("GET", "/brief"): get_brief, ("GET", "/probes"): get_probes}


def summary(result: dict) -> str:
    """Rule names and counts from a pipeline result. Never her words."""
    stages = {s["name"]: s for s in result["stages"]}
    guard = stages.get("guard", {}).get("sentences", [])
    parts = [f"model={result['model']['mode']}",
             f"guard_rules={sorted({s['rule'] for s in guard if s.get('rule')})}",
             f"halted={result['halted']}", f"warned={result['warned']}"]
    if "enforce" in stages:
        e = stages["enforce"]
        parts += [f"kept={len(e['kept'])}",
                  f"dropped={sorted(d['reason'] for d in e['dropped'])}"]
    if "plan" in stages:
        d = stages["plan"]["decision"]
        parts.append(f"plan={d['action']}:{d['rule']}")
    return " ".join(parts)


# --- HTTP ----------------------------------------------------------------------

def make_handler(origins: list[str], limiter: RateLimiter):
    allowed = set(origins)

    class Handler(BaseHTTPRequestHandler):
        server_version = "amanah"
        sys_version = ""

        def log_message(self, fmt: str, *args: Any) -> None:
            pass  # the default access log is replaced by log.info in _send

        # -- responses --
        def _send(self, status: int, payload: Any = None, *, raw: bytes | None = None,
                  content_type: str = "application/json", extra: dict | None = None,
                  cache: bool = False) -> None:
            body = raw if raw is not None else json.dumps(
                payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type +
                             ("; charset=utf-8" if content_type.startswith(("application/json", "text/")) else ""))
            self.send_header("Content-Length", str(len(body)))
            for k, v in {**SECURITY_HEADERS, **(extra or {})}.items():
                self.send_header(k, v)
            if not cache:
                self.send_header("Cache-Control", "no-store")  # health data
            origin = self.headers.get("Origin")
            if origin and origin in allowed:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            log.info("%s %s %d", self.command, self.path.split("?")[0], status)

        def _error(self, status: int, message: str, **extra) -> None:
            self._send(status, {"error": message, **extra.pop("body", {})}, **extra)

        # -- methods --
        def do_OPTIONS(self) -> None:
            origin = self.headers.get("Origin")
            if not origin or origin not in allowed:
                return self._error(400, "origin not allowed")
            self._send(204, raw=b"", extra={
                "Access-Control-Allow-Methods": "GET, POST",
                "Access-Control-Allow-Headers": "Content-Type",
                "Access-Control-Max-Age": "600"})

        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if ("GET", path) in ROUTES:
                return self._route(ROUTES[("GET", path)], {})
            self._static(path)

        def do_POST(self) -> None:
            path = self.path.split("?")[0]
            handler = ROUTES.get(("POST", path))
            if handler is None:
                return self._error(404, "not found")
            size = self.headers.get("Content-Length")
            if size is None or not size.isdigit():
                return self._error(411, "Content-Length required")
            if int(size) > MAX_BODY_BYTES:  # refused, never parsed
                self._discard(int(size))
                self.close_connection = True
                return self._error(413, f"request body over {MAX_BODY_BYTES} bytes",
                                   extra={"Connection": "close"})
            raw = self.rfile.read(int(size))  # at most 64 KB, read even if refused
            if path == "/narrative":
                wait = limiter.retry_after(self.client_address[0])
                if wait:
                    log.warning("rate_limited path=/narrative retry_after=%d", wait)
                    return self._error(429, "too many requests",
                                       extra={"Retry-After": str(wait)})
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                return self._error(400, "body must be JSON")
            if not isinstance(body, dict):
                return self._error(400, "body must be a JSON object")
            self._route(handler, body)

        def _discard(self, size: int) -> None:
            """Read and drop an oversized body (up to 1 MiB, in 8 KiB chunks), so
            the client sees the 413 instead of a reset. Nothing is kept or parsed;
            beyond 1 MiB the connection is just closed."""
            left = size if size <= DRAIN_LIMIT else 0
            while left > 0:
                chunk = self.rfile.read(min(8192, left))
                if not chunk:
                    break
                left -= len(chunk)

        def _route(self, handler, body: dict) -> None:
            run_pipeline.LAST_STAGE[0] = "start"
            try:
                self._send(200, handler(body))
            except Invalid as e:  # never echo the submitted text
                self._error(422, "invalid request", body={"detail": [
                    {"field": f, "problem": p} for f, p in e.problems]})
            except Exception as e:
                log.error("failed path=%s stage=%s error=%s", self.path,
                          run_pipeline.LAST_STAGE[0], type(e).__name__)
                self._error(500, "internal error",
                            body={"stage": run_pipeline.LAST_STAGE[0]})

        def _static(self, path: str) -> None:
            if path == "/favicon.ico":  # browsers ask; the page has no icon
                return self._send(204, raw=b"", cache=True)
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (STATIC / rel).resolve()
            if STATIC not in target.parents or not target.is_file():
                return self._error(404, "not found")  # also blocks ../ traversal
            kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self._send(200, raw=target.read_bytes(), content_type=kind, cache=True)

    return Handler


def make_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    """The server, configured from the environment. Refuses a "*" CORS origin."""
    handler = make_handler(cors_origins(), RateLimiter(*rate_limit()))
    return ThreadingHTTPServer((host, port), handler)


def use_sample_record() -> str:
    """Point AMANAH_DB at a fresh synthetic sample record in a temp file."""
    import tempfile
    path = os.path.join(tempfile.mkdtemp(prefix="amanah-sample-"), "sample.db")
    with closing(store.connect(path)) as conn:
        sample_record.seed(conn)
    os.environ["AMANAH_DB"] = path
    SAMPLE[0] = True
    log.info("serving the SYNTHETIC sample record (set AMANAH_DB for a real one)")
    return path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Amanah Health HTTP API")
    parser.add_argument("--host", default="127.0.0.1",
                        help="interface to bind (default 127.0.0.1: this machine only)")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if not os.environ.get("AMANAH_DB"):
        use_sample_record()
    server = make_server(args.host, args.port)
    log.info("serving on http://%s:%d", *server.server_address[:2])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
