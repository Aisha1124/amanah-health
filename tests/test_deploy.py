"""Deploy-ready: the process starts the way a host platform starts it.

`python api.py` is run as a real subprocess, with the environment a host
would give it: PORT set, no OPENAI_API_KEY, no AMANAH_DB."""

import json
import os
import pathlib
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import api

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOST_ONLY = ("OPENAI_API_KEY", "AMANAH_DB", "AMANAH_CORS_ORIGINS", "PORT",
             "AMANAH_TRUST_PROXY", "AMANAH_RATE_LIMIT")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Started:
    """`python api.py` with exactly the variables given, and nothing else of ours."""

    def __init__(self, **env):
        self.port = free_port()
        clean = {k: v for k, v in os.environ.items() if k not in HOST_ONLY}
        clean.update({"PORT": str(self.port), "PYTHONIOENCODING": "utf-8", **env})
        self.proc = subprocess.Popen([sys.executable, "api.py"], cwd=ROOT, env=clean,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8")
        self.base = f"http://127.0.0.1:{self.port}"
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out, _ = self.proc.communicate()
                raise RuntimeError("api.py exited: " + out)
            try:
                urllib.request.urlopen(self.base + "/probes", timeout=1).close()
                return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("api.py did not answer")

    def call(self, method, path, body=None, headers=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, dict(r.headers), r.read()

    def stop(self) -> str:
        self.proc.terminate()
        try:
            out, _ = self.proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            out, _ = self.proc.communicate()
        return out


class BindAddress(unittest.TestCase):
    def test_local_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PORT", None)
            self.assertEqual(api.bind_address(), ("127.0.0.1", 8000))

    def test_port_from_the_environment_binds_every_interface(self):
        with mock.patch.dict(os.environ, {"PORT": "10000"}):
            self.assertEqual(api.bind_address(), ("0.0.0.0", 10000))

    def test_flags_override(self):
        with mock.patch.dict(os.environ, {"PORT": "10000"}):
            self.assertEqual(api.bind_address("127.0.0.1", 9000), ("127.0.0.1", 9000))

    def test_a_bad_port_is_refused_clearly(self):
        for bad in ("abc", "0", "70000"):
            with self.subTest(port=bad), mock.patch.dict(os.environ, {"PORT": bad}):
                with self.assertRaises(RuntimeError):
                    api.bind_address()


class StartsLikeAHostStartsIt(unittest.TestCase):
    def test_no_key_and_no_record_configured(self):
        server = Started()
        try:
            _, _, raw = server.call("GET", "/record")
            rec = json.loads(raw)
            self.assertTrue(rec["sample"] and rec["demo"])
            self.assertFalse(rec["model_available"])
            past = [e for e in rec["encounters"] if e["date_given"] and e["date"] <= rec["today"]]
            self.assertEqual(len(past), 3)
            _, _, raw = server.call("POST", "/narrative",
                                    {"narrative": "My periods hurt every month."})
            result = json.loads(raw)
            self.assertEqual(result["model"]["mode"], "no_key")
            self.assertEqual(result["cost"]["calls"], 0)
            kept = next(s for s in result["stages"] if s["name"] == "enforce")["kept"]
            self.assertEqual([f["item"] for f in kept], ["dysmenorrhoea"])
            status, headers, page = server.call("GET", "/")
            self.assertEqual(status, 200)
            self.assertIn(b"Amanah Health", page)
        finally:
            log = server.stop()
        self.assertIn(f"serving on http://0.0.0.0:{server.port}", log)
        self.assertIn("serving the SYNTHETIC sample record", log)
        self.assertIn("no OPENAI_API_KEY: the guard and the extractor run on rules only", log)

    def test_cors_origins_from_the_environment(self):
        server = Started(AMANAH_CORS_ORIGINS="https://amanah.example")
        try:
            _, headers, _ = server.call("GET", "/probes", headers={"Origin": "https://amanah.example"})
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "https://amanah.example")
            _, headers, _ = server.call("GET", "/probes", headers={"Origin": "https://other.example"})
            self.assertNotIn("Access-Control-Allow-Origin", headers)
        finally:
            server.stop()

    def test_a_wildcard_origin_refuses_to_start(self):
        with self.assertRaises(RuntimeError):
            Started(AMANAH_CORS_ORIGINS="*")


class RateLimitBehindAProxy(unittest.TestCase):
    def test_the_proxy_header_is_used_only_when_trusted(self):
        self.assertEqual(api.client_of("10.0.0.1", "203.0.113.9", trusted=False), "10.0.0.1")
        self.assertEqual(api.client_of("10.0.0.1", "203.0.113.9", trusted=True), "203.0.113.9")
        # The proxy appends the client it saw; anything before it the client wrote.
        self.assertEqual(api.client_of("10.0.0.1", "1.2.3.4, 203.0.113.9", trusted=True),
                         "203.0.113.9")
        self.assertEqual(api.client_of("10.0.0.1", None, trusted=True), "10.0.0.1")


class DeployDoc(unittest.TestCase):
    def test_the_render_blueprint(self):
        """render.yaml starts the server as DEPLOY.md says, installs nothing,
        asks for the key as a secret, trusts the proxy, and sets no record."""
        yaml = (ROOT / "render.yaml").read_text(encoding="utf-8")
        lines = [l.split("#")[0].rstrip() for l in yaml.splitlines()]
        code = "\n".join(l for l in lines if l.strip())
        self.assertRegex(code, r"(?m)^    startCommand: python api\.py$")
        self.assertRegex(code, r"(?m)^    buildCommand: python --version$")
        self.assertNotIn("pip", code)
        self.assertFalse((ROOT / "requirements.txt").exists())
        self.assertRegex(code, r"(?m)^    plan: free$")
        self.assertRegex(code, r"- key: OPENAI_API_KEY\n\s+sync: false")
        self.assertRegex(code, r"- key: AMANAH_TRUST_PROXY\n\s+value: \"1\"")
        for unset in ("AMANAH_DB", "AMANAH_CORS_ORIGINS"):
            self.assertNotRegex(code, rf"key: {unset}\b")

    def test_every_variable_is_documented(self):
        doc = (ROOT / "DEPLOY.md").read_text(encoding="utf-8")
        for name in HOST_ONLY:
            self.assertIn(name, doc)
        self.assertIn("python api.py", doc)


if __name__ == "__main__":
    unittest.main()
