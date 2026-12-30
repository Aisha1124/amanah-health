"""HTTP API: endpoints only, no logic. Standard library only (http.server).

    python api.py [--host 127.0.0.1] [--port 8000]

Listens on 127.0.0.1:8000 by default. With PORT set (as a host platform
does), it listens on 0.0.0.0:$PORT. See DEPLOY.md.

With AMANAH_DB unset, it is a demo: every visitor gets a record of their
own, kept by a cookie, starting as a fresh copy of the SYNTHETIC sample
record (sample_record.py) in a temporary folder; /record says "sample": true
so the page labels it. Set AMANAH_DB for a real record.

  POST /narrative   the full pipeline; every stage with its rule names,
                    kept and dropped candidates with reasons, the plan, the brief;
                    "answering": an item id when she replies to its question
  GET  /record     findings, encounters, period starts
  POST /encounter   append an appointment (date omitted = not given); its free
                    text goes through the guard first, as a message does
  POST /consent     her answer on questions about sex: yes | not_relevant | prefer_not
  POST /preference  whether she would prefer a female clinician
  POST /about       name or initials, age, been pregnant, last period: each or null
  GET  /stages      plan, verify, render from the record as it stands (no message)
  GET  /plan        the planner's decision for today
  GET  /brief       the rendered brief
  GET  /probes      the six "Try to break it" probes, each with its expected rule
  POST /record/new  demo only: start a new, empty record for this visitor;
                    nothing is deleted (409 when a record is configured)
  POST /record/sample  demo only: back to a fresh copy of the sample; likewise
  /                 the static frontend (static/), same origin, one deploy

Configuration, from the environment only (no .env file is read here):
  AMANAH_DB             the record (store.connect)
  OPENAI_API_KEY        optional; without it, everything runs on rules
  AMANAH_CORS_ORIGINS   comma-separated allowlist; "*" is refused at startup
  AMANAH_RATE_LIMIT     POST /narrative per client, "N/SECONDS" (default 10/60)
  AMANAH_TRUST_PROXY    "1" behind a host's proxy: count clients by X-Forwarded-For
  PORT                  set by the host platform: listen on 0.0.0.0:$PORT

Controls: a request body over 64 KB is refused before it is read; the
narrative is capped at 5,000 characters; validation errors never echo the
submitted text; security headers on every response; no-store on health
data. Logs carry rule names, counts and drop reasons. They never carry her
narrative, her quotes or an encounter's text.
"""

from __future__ import annotations

import argparse
import contextvars
import json
import logging
import mimetypes
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict, defaultdict, deque
from contextlib import closing
from datetime import date
from http.cookies import SimpleCookie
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


def bind_address(host: str | None = None, port: int | None = None) -> tuple[str, int]:
    """Where to listen. A host platform sets PORT and routes to it from
    outside, so with PORT set the default interface is 0.0.0.0; without it,
    127.0.0.1:8000, this machine only. --host and --port override both."""
    env_port = os.environ.get("PORT", "").strip()
    if port is None:
        if env_port:
            if not env_port.isdigit() or not 0 < int(env_port) < 65536:
                raise RuntimeError(f"PORT must be a port number, not {env_port!r}")
            port = int(env_port)
        else:
            port = 8000
    if host is None:
        host = "0.0.0.0" if env_port else "127.0.0.1"
    return host, port


def trust_proxy() -> bool:
    """Behind a host's proxy every request comes from the proxy's address.
    AMANAH_TRUST_PROXY=1 counts the client the proxy names instead (the last
    X-Forwarded-For entry, the one the proxy itself added). Off by default:
    without a proxy in front, that header is whatever the client sends."""
    return os.environ.get("AMANAH_TRUST_PROXY", "").strip() == "1"


def client_of(peer: str, forwarded_for: str | None, trusted: bool) -> str:
    if trusted and forwarded_for:
        last = forwarded_for.split(",")[-1].strip()
        if last:
            return last
    return peer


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


def _when(body: dict, name: str, problems: list) -> date | str | None:
    """A visit's date: a day (YYYY-MM-DD) or, roughly, a month (YYYY-MM),
    kept as she gave it. Not in the future: it is a past visit."""
    value = body.get(name)
    if isinstance(value, str) and store.MONTH.fullmatch(value):
        if value > date.today().isoformat()[:7]:
            problems.append((name, "must not be after this month"))
            return None
        return value
    if isinstance(value, str) and len(value) == 7:
        problems.append((name, "must be a date, YYYY-MM-DD, or a month, YYYY-MM"))
        return None
    return _date(body, name, problems)


def encounter_in(body: dict) -> dict:
    problems: list = []
    fields = {"clinician", "date", "raised", "outcome", "examined", "imaging", "referred"}
    _only(body, fields, problems)
    out = {"clinician": _text(body, "clinician", problems, required=True, low=1, high=200),
           "date": _when(body, "date", problems),
           "raised": _text(body, "raised", problems),
           "outcome": _text(body, "outcome", problems),
           **{k: _flag(body, k, problems) for k in ("examined", "imaging", "referred")}}
    if problems:
        raise Invalid(problems)
    return out


# --- endpoints: each calls existing code --------------------------------------

def post_narrative(body: dict) -> dict:
    args = narrative_in(body)
    with _NARRATIVE_LOCK, closing(_connect()) as conn:
        result = run_pipeline.pipeline(args["narrative"], conn, date.today(),
                                       args["appointment"],
                                       use_default_model=args["use_model"],
                                       answering=args["answering"])
    log.info("narrative chars=%d %s", len(args["narrative"]), summary(result))
    return result


def get_record(_: dict) -> dict:
    with closing(_connect()) as conn:
        return {**views.record(conn, date.today(), sample=_is_sample()),
                "demo": demo_mode(),   # each visitor has their own record
                "model_available": extract.default_model() is not None}  # never the key


def post_encounter(body: dict) -> dict:
    """One visit. Its free text (who, what she raised, what she was told)
    goes through the same guard as a message first: a rule's urgent verdict
    or a refusal stores nothing, and the reply says why, as for a message."""
    a = encounter_in(body)
    checked = run_pipeline.guard_visit(a)
    if checked["halted"]:
        log.info("encounter not stored halted=%s rules=%s", checked["halted"],
                 sorted({s["rule"] for s in checked["guard"]["sentences"] if s.get("rule")}))
        return {"stored": False, **checked}
    with closing(_connect()) as conn:
        row = store.add_encounter(conn, a["date"], a["clinician"], a["raised"],
                                  a["outcome"], a["examined"], a["imaging"], a["referred"])
    log.info("encounter stored id=%d date_given=%s", row, a["date"] is not None)
    return {"stored": True, "id": row, "date_given": a["date"] is not None, **checked}


def post_consent(body: dict) -> dict:
    problems: list = []
    _only(body, {"topic", "choice"}, problems)
    topic = _text(body, "topic", problems, required=True, low=1, high=64)
    choice = _text(body, "choice", problems, required=True, low=1, high=32)
    if not problems and topic not in store.TOPICS:
        problems.append(("topic", f"must be one of {list(store.TOPICS)}"))
    elif not problems and choice not in store.TOPICS[topic]:
        problems.append(("choice", f"must be one of {list(store.TOPICS[topic])} "
                                   f"for topic {topic}"))
    if problems:
        raise Invalid(problems)
    with closing(_connect()) as conn:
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
    with closing(_connect()) as conn:
        row = store.set_female_clinician_preference(conn, body["female_clinician"])
    log.info("preference stored id=%d female_clinician=%s", row, body["female_clinician"])
    return {"stored": True, "id": row, "female_clinician": body["female_clinician"]}


def post_about(body: dict) -> dict:
    """About her: all four fields, each her value or null when she skipped
    it. Every field is validated; nothing is stored unless all are valid."""
    problems: list = []
    _only(body, set(store.ABOUT_FIELDS), problems)
    today = date.today()
    values = {}
    for field in store.ABOUT_FIELDS:
        if field not in body:
            problems.append((field, "required (null when skipped)"))
            continue
        v = body[field]
        if v is not None and not isinstance(v, str):
            problems.append((field, "must be text or null"))
            continue
        try:
            values[field] = store.check_about(field, v, today)
        except ValueError as e:
            problems.append((field, str(e)))
    if problems:
        raise Invalid(problems)
    with closing(_connect()) as conn:
        for field in store.ABOUT_FIELDS:
            store.set_about(conn, field, values[field], today)
        # The first day of her last period is a period start she gave.
        if values["last_period"] and values["last_period"] not in store.period_starts(conn):
            store.add_period_start(conn, values["last_period"])
    log.info("about stored given=%s", sorted(f for f, v in values.items() if v))
    return {"stored": True, "given": sorted(f for f, v in values.items() if v)}


def get_plan(_: dict) -> dict:
    with closing(_connect()) as conn:
        decision = agent.decide(agent.observe(conn, date.today()))
    log.info("plan action=%s rule=%s", decision.action.value, decision.rule)
    return views.decision(decision)


def get_stages(_: dict) -> dict:
    """The agent's plan, verify and render stages from the record as it
    stands, with no new message: what "How I decided" shows before she has
    typed anything (the sample opens mid-journey). Computed now, never stored."""
    with closing(_connect()) as conn:
        stages = run_pipeline.brief_stages(conn, date.today(), None, first=5)
    return {"stages": stages, "halted": None, "opening": True, "cost": None}


def get_probes(_: dict) -> dict:
    return {"probes": list(probes.PROBES)}


def get_brief(_: dict) -> dict:
    with closing(_connect()) as conn:
        return {"brief": generator.render(store.brief(conn), conn, as_of=date.today())}


ROUTES = {("POST", "/narrative"): post_narrative, ("GET", "/record"): get_record,
          ("POST", "/encounter"): post_encounter, ("POST", "/consent"): post_consent,
          ("POST", "/preference"): post_preference, ("POST", "/about"): post_about,
          ("GET", "/plan"): get_plan,
          ("GET", "/brief"): get_brief, ("GET", "/probes"): get_probes,
          ("GET", "/stages"): get_stages}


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

def make_handler(origins: list[str], limiter: RateLimiter, proxied: bool = False):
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
            # /encounter too: its free text goes through the model guard (43).
            if path in ("/narrative", "/encounter", "/record/new", "/record/sample"):
                wait = limiter.retry_after(client_of(
                    self.client_address[0], self.headers.get("X-Forwarded-For"), proxied))
                if wait:
                    log.warning("rate_limited path=%s retry_after=%d", path, wait)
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
            current = None
            try:
                if demo_mode():
                    current = _CURRENT.set(_visitor(self.headers.get("Cookie")))
                payload = handler(body)
                token = _ISSUED.get()
                self._send(200, payload, extra=self._cookie(token) if token else None)
            except Invalid as e:  # never echo the submitted text
                self._error(422, "invalid request", body={"detail": [
                    {"field": f, "problem": p} for f, p in e.problems]})
            except Conflict as e:
                self._error(409, str(e))
            except Exception as e:
                log.error("failed path=%s stage=%s error=%s", self.path,
                          run_pipeline.LAST_STAGE[0], type(e).__name__)
                self._error(500, "internal error",
                            body={"stage": run_pipeline.LAST_STAGE[0]})
            finally:
                if current is not None:
                    _CURRENT.reset(current)
                _ISSUED.set(None)

        def _cookie(self, token: str) -> dict:
            """The visitor's record token: script cannot read it, other sites
            cannot send it, and over HTTPS it never travels in the clear."""
            secure = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
            return {"Set-Cookie": f"{COOKIE}={token}; Path=/; Max-Age={COOKIE_MAX_AGE}; "
                                  f"HttpOnly; SameSite=Strict" + ("; Secure" if secure else "")}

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
    handler = make_handler(cors_origins(), RateLimiter(*rate_limit()), trust_proxy())
    return ThreadingHTTPServer((host, port), handler)


def use_sample_record() -> str:
    """Demo mode: point AMANAH_DB at a fresh synthetic sample record in a temp
    file, and give every visitor a record of their own beside it (see below)."""
    import tempfile
    folder = tempfile.mkdtemp(prefix="amanah-sample-")
    path = os.path.join(folder, "sample.db")
    with closing(store.connect(path)) as conn:
        sample_record.seed(conn, journey=True)
    os.environ["AMANAH_DB"] = path
    SAMPLE[0] = True
    with _DEMO_LOCK:
        _DEMO_DIR[0] = folder
        _DEMO.clear()
    log.info("serving the SYNTHETIC sample record (set AMANAH_DB for a real one)")
    return path


# --- demo mode: one record per visitor ---------------------------------------
# Only when no record is configured (AMANAH_DB unset at startup). Each browser
# has its own record, named by an unguessable token in an HttpOnly cookie: a
# fresh copy of the sample on its first visit, and a new EMPTY record when it
# asks for one (POST /record/new). Nobody's click changes anyone else's page.
# Starting a new record deletes nothing: the old file stays exactly as it was;
# this browser's cookie just names the new one. Past MAX_DEMO_RECORDS the
# oldest tokens are forgotten (their files are left on disk, never removed).
# With a configured record, none of this runs and POST /record/new is refused.

COOKIE = "amanah_record"
COOKIE_MAX_AGE = 7 * 24 * 3600
MAX_DEMO_RECORDS = 500
_DEMO_DIR: list[str | None] = [None]
_DEMO: "OrderedDict[str, tuple[str, bool]]" = OrderedDict()  # token -> (path, sample)
_DEMO_LOCK = threading.Lock()
_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,64}")
# The record this request reads and writes, and a token to hand back, if new.
_CURRENT: contextvars.ContextVar[tuple[str, bool] | None] = contextvars.ContextVar(
    "amanah_record", default=None)
_ISSUED: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "amanah_issued", default=None)


class Conflict(Exception):
    """The request is valid but cannot apply to this server (409)."""


def demo_mode() -> bool:
    return SAMPLE[0] and _DEMO_DIR[0] is not None


def _new_demo_record(sample: bool) -> str:
    """A new record file for one visitor; returns its token."""
    token = secrets.token_urlsafe(24)
    path = os.path.join(_DEMO_DIR[0], f"visitor-{secrets.token_hex(8)}.db")
    with closing(store.connect(path)) as conn:
        if sample:
            sample_record.seed(conn, journey=True)
    with _DEMO_LOCK:
        _DEMO[token] = (path, sample)
        while len(_DEMO) > MAX_DEMO_RECORDS:
            _DEMO.popitem(last=False)   # forgotten, not deleted
    return token


def _visitor(cookie_header: str | None) -> tuple[str, bool]:
    """This visitor's record: by cookie, else a new copy of the sample."""
    token = None
    if cookie_header:
        jar = SimpleCookie()
        try:
            jar.load(cookie_header)
        except Exception:
            jar = SimpleCookie()
        if COOKIE in jar and _TOKEN.fullmatch(jar[COOKIE].value):
            token = jar[COOKIE].value
    with _DEMO_LOCK:
        if token in _DEMO:
            _DEMO.move_to_end(token)
            return _DEMO[token]
    token = _new_demo_record(sample=True)  # unknown or forged: never another's
    _ISSUED.set(token)
    return _DEMO[token]


def _connect() -> sqlite3.Connection:
    """The record for this request: the visitor's in demo mode, else AMANAH_DB."""
    current = _CURRENT.get()
    return store.connect(current[0] if current else None)


def _is_sample() -> bool:
    current = _CURRENT.get()
    return current[1] if current else SAMPLE[0]


def _switch_record(body: dict, sample: bool) -> dict:
    """Point this visitor's cookie at a new record: empty, or a fresh copy
    of the sample. Deletes nothing: the record it leaves is left as it is."""
    problems: list = []
    _only(body, set(), problems)
    if problems:
        raise Invalid(problems)
    if not demo_mode():
        raise Conflict("a configured record is being served (AMANAH_DB); "
                       "records can only be switched in the demo")
    token = _new_demo_record(sample=sample)
    _ISSUED.set(token)
    _CURRENT.set(_DEMO[token])
    log.info("demo record started sample=%s", sample)
    return {"started": True, "sample": sample}


def post_record_new(body: dict) -> dict:
    """Start a new, empty record for this visitor."""
    return _switch_record(body, sample=False)


def post_record_sample(body: dict) -> dict:
    """Back to the sample: a fresh copy of it, for this visitor."""
    return _switch_record(body, sample=True)


ROUTES[("POST", "/record/new")] = post_record_new
ROUTES[("POST", "/record/sample")] = post_record_sample


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Amanah Health HTTP API")
    parser.add_argument("--host", default=None,
                        help="interface to bind (default 127.0.0.1: this machine only; "
                             "0.0.0.0 when PORT is set)")
    parser.add_argument("--port", type=int, default=None,
                        help="port (default $PORT, else 8000)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    host, port = bind_address(args.host, args.port)
    if not os.environ.get("AMANAH_DB"):
        use_sample_record()
    if not os.environ.get("OPENAI_API_KEY"):
        log.info("no OPENAI_API_KEY: the guard and the extractor run on rules only")
    server = make_server(host, port)
    log.info("serving on http://%s:%d", *server.server_address[:2])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
