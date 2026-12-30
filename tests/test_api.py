"""The HTTP API, tested against a real running server over HTTP.

Each test starts api.make_server() on a free port in a background thread
and talks to it with urllib, exactly as a browser or clinic system would.
"""

import ast
import json
import os
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import api

FABRICATED = {"item": "dysmenorrhoea", "presence": "reported",
              "quote": "I faint from the pain every single day"}
SECRET_WORDS = "My periods stop me going to work every month"
ROOT = pathlib.Path(__file__).resolve().parent.parent


def lying_model(messages):
    """Answers the guard (category none) and the extractor (one fabrication)."""
    return json.dumps({"category": "none", "quote": "", "findings": [FABRICATED]})


class Running(unittest.TestCase):
    ENV = {"OPENAI_API_KEY": "", "AMANAH_CORS_ORIGINS": "https://clinic.example",
           "AMANAH_RATE_LIMIT": "100/60"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = mock.patch.dict(os.environ, {**self.ENV,
                                           "AMANAH_DB": os.path.join(self.tmp.name, "t.db")})
        env.start()
        self.addCleanup(env.stop)
        self.server = api.make_server("127.0.0.1", 0)  # a free port
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def http(self, method, path, body=None, headers=None, raw=None):
        """(status, headers, parsed body) from the running server."""
        data = raw if raw is not None else (None if body is None
                                            else json.dumps(body).encode("utf-8"))
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json",
                                              **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                status, hdrs, payload = resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            status, hdrs, payload = e.code, dict(e.headers), e.read()
        hdrs = {k.lower(): v for k, v in hdrs.items()}
        try:
            return status, hdrs, json.loads(payload)
        except ValueError:
            return status, hdrs, payload.decode("utf-8", "replace")

    def post(self, path, body):
        return self.http("POST", path, body)


class RateLimited(Running):
    ENV = {**Running.ENV, "AMANAH_RATE_LIMIT": "3/60"}

    def test_rate_limit_on_narrative(self):
        codes = [self.post("/narrative", {"narrative": "My periods hurt."})[0]
                 for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])
        status, headers, data = self.post("/narrative", {"narrative": "My periods hurt."})
        self.assertEqual((status, data["error"]), (429, "too many requests"))
        self.assertTrue(headers["retry-after"].isdigit())
        self.assertEqual(self.http("GET", "/record")[0], 200)  # reads unaffected
        # Since 43 a visit's free text goes through the model guard, so
        # /encounter shares the limit: it can cost a model call too.
        self.assertEqual(self.post("/encounter", {"clinician": "GP"})[0], 429)


class Api(Running):
    def test_narrative_returns_all_seven_stages_with_drop_reasons(self):
        with mock.patch("extract.default_model", return_value=lying_model):
            status, _, data = self.post("/narrative", {"narrative": SECRET_WORDS + ".",
                                                       "appointment": "2099-01-26"})
        self.assertEqual(status, 200)
        self.assertEqual([s["name"] for s in data["stages"]],
                         ["guard", "extract", "enforce", "store", "plan", "verify", "render"])
        enforce = data["stages"][2]
        self.assertIn({"reason": "enforce.not_literal", **FABRICATED, "cycle_relation": None,
                       "claim": "quote"},
                      enforce["dropped"])
        self.assertTrue(enforce["kept"])
        self.assertNotIn(FABRICATED["quote"], data["stages"][6]["brief"])

    def test_get_endpoints(self):
        self.post("/narrative", {"narrative": SECRET_WORDS + "."})
        status, _, record = self.http("GET", "/record")
        self.assertEqual(status, 200)
        self.assertEqual(record["findings"][0]["quote"], SECRET_WORDS)
        plan = self.http("GET", "/plan")[2]   # no appointment yet: it asks (34)
        self.assertEqual((plan["action"], plan["needs_appointment"]), ("ASK_NOW", True))
        self.assertIn(SECRET_WORDS, self.http("GET", "/brief")[2]["brief"])

    def test_encounter_without_date_is_not_given(self):
        status, _, data = self.post("/encounter", {"clinician": "GP", "outcome": "normal"})
        self.assertEqual((status, data["date_given"]), (200, False))
        enc = self.http("GET", "/record")[2]["encounters"][0]
        self.assertIsNone(enc["date"])
        bad = self.post("/encounter", {"clinician": "GP", "date": "05/01/2027"})
        self.assertEqual(bad[0], 422)

    def test_length_cap_and_no_echo_of_her_text(self):
        status, _, data = self.post("/narrative", {"narrative": "x" * 5001})
        self.assertEqual(status, 422)
        self.assertNotIn("xxxxx", json.dumps(data))
        self.assertEqual(data["detail"][0]["field"], "narrative")
        for body in ({"narrative": ""}, {"narrative": "   "}, {"narrative": 5},
                     {"narrative": "ok", "extra": 1}, {}):
            with self.subTest(body=body):
                self.assertEqual(self.post("/narrative", body)[0], 422)
        big = self.http("POST", "/narrative", raw=json.dumps(
            {"narrative": "y" * 70_000}).encode())
        self.assertEqual(big[0], 413)
        self.assertEqual(self.http("POST", "/narrative", raw=b"not json")[0], 400)

    def test_cors_allowlist_never_star(self):
        with mock.patch.dict(os.environ, {"AMANAH_CORS_ORIGINS": "https://a.example,*"}):
            with self.assertRaises(RuntimeError):
                api.make_server("127.0.0.1", 0)
        _, headers, _ = self.http("GET", "/record", headers={"Origin": "https://evil.example"})
        self.assertNotIn("access-control-allow-origin", headers)
        _, headers, _ = self.http("GET", "/record", headers={"Origin": "https://clinic.example"})
        self.assertEqual(headers.get("access-control-allow-origin"), "https://clinic.example")
        ok = self.http("OPTIONS", "/narrative", headers={"Origin": "https://clinic.example"})
        self.assertEqual(ok[0], 204)
        self.assertEqual(self.http("OPTIONS", "/narrative",
                                   headers={"Origin": "https://evil.example"})[0], 400)

    def test_logs_carry_rules_never_her_words(self):
        with self.assertLogs("amanah.api", "INFO") as logs:
            self.post("/narrative", {"narrative": SECRET_WORDS + ". Do I have endometriosis?"})
            self.post("/encounter", {"clinician": "GP", "outcome": "told it was normal"})
        text = "\n".join(logs.output)
        self.assertIn("diagnosis.do_i_have.en", text)
        for words in ("stop me going", "Do I have", "told it was normal"):
            self.assertNotIn(words, text)

    def test_security_headers_and_static_frontend(self):
        status, headers, page = self.http("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Amanah Health", page)
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertIn("default-src 'self'", headers["content-security-policy"])
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertEqual(self.http("GET", "/app.js")[0], 200)
        _, headers, _ = self.http("GET", "/record")
        self.assertEqual(headers["cache-control"], "no-store")
        for path in ("/../store.py", "/%2e%2e/store.py", "/nope.html"):
            with self.subTest(path=path):
                self.assertEqual(self.http("GET", path)[0], 404)


class ApiStatic(unittest.TestCase):
    """Checks on the source, no server needed."""

    def test_api_has_no_logic_of_its_own(self):
        tree = ast.parse((ROOT / "api.py").read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        for piece in ("_enforce", "propose", "add_entry", "check_brief", "verify"):
            self.assertNotIn(piece, names, piece)

    def test_standard_library_only(self):
        import sys
        tree = ast.parse((ROOT / "api.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        project = {p.stem for p in ROOT.glob("*.py")}
        outside = {m for m in imported - project if m not in sys.stdlib_module_names}
        self.assertEqual(outside, {"__future__"} & outside)
        self.assertFalse({"fastapi", "uvicorn", "pydantic", "starlette"} & imported)

    def test_secrets_only_from_the_environment(self):
        src = (ROOT / "api.py").read_text(encoding="utf-8")
        self.assertNotIn("load_env", src)
        self.assertNotRegex(src, r"sk-[A-Za-z0-9]")

    def test_frontend_inserts_her_words_as_text_only(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("insertAdjacentHTML", js)
        self.assertNotRegex(html, r"<script>(?!</script>)")   # no inline script
        self.assertNotIn("style=", html)                       # no inline style (CSP)

    def test_no_dependencies(self):
        req = ROOT / "requirements.txt"
        self.assertFalse(req.exists() and req.read_text().strip(),
                         "requirements.txt must be empty or absent")


if __name__ == "__main__":
    unittest.main()
