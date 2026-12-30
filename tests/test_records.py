"""Start a new record: per visitor, from nothing, deleting nothing.

In the demo (no AMANAH_DB configured) each browser has its own record, kept
by an HttpOnly cookie: a fresh copy of the sample first, and a new EMPTY
record after POST /record/new. With a configured record, the endpoint is
refused and the record is untouched."""

import json
import os
import pathlib
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from datetime import date
from unittest import mock

import api
import sample_record
import store

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")



def only_seeded(rec):
    """A fresh sample (47): its findings are the seeded journey's, every one
    quoted from a seeded sentence; nothing a visitor typed."""
    import sample_record
    said = " ".join(text for text, _ in sample_record.SENTENCES)
    return bool(rec["findings"]) and all(f["quote"].rstrip(".") in said for f in rec["findings"])

class Client:
    """A browser: keeps the one cookie the server gives it."""

    def __init__(self, base):
        self.base, self.cookie, self.last_set_cookie = base, None, None

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        if self.cookie:
            req.add_header("Cookie", self.cookie)
        with urllib.request.urlopen(req, timeout=30) as r:
            self.last_set_cookie = r.headers.get("Set-Cookie")
            if self.last_set_cookie:
                self.cookie = self.last_set_cookie.split(";")[0]
            return json.load(r)


class Server(unittest.TestCase):
    demo = True

    def setUp(self):
        self.saved = (api.SAMPLE[0], api._DEMO_DIR[0], dict(api._DEMO))
        env = mock.patch.dict(os.environ, {"OPENAI_API_KEY": "", "AMANAH_RATE_LIMIT": "100/60"})
        env.start()
        self.addCleanup(env.stop)
        self.tmp = tempfile.TemporaryDirectory()
        if self.demo:
            os.environ.pop("AMANAH_DB", None)
            self.sample_path = api.use_sample_record()
        else:
            self.path = os.path.join(self.tmp.name, "real.db")
            with closing(store.connect(self.path)) as conn:
                store.add_period_start(conn, "2027-01-01")
            os.environ["AMANAH_DB"] = self.path
            api.SAMPLE[0] = False
        self.server = api.make_server("127.0.0.1", 0)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        api.SAMPLE[0], api._DEMO_DIR[0] = self.saved[0], self.saved[1]
        api._DEMO.clear()
        api._DEMO.update(self.saved[2])
        self.tmp.cleanup()


class StartANewRecord(Server):
    def test_the_first_view_is_the_sample_dismissed_three_times(self):
        rec = Client(self.base).call("GET", "/record")
        self.assertTrue(rec["sample"] and rec["demo"])
        past = [e for e in rec["encounters"] if e["date_given"] and e["date"] <= rec["today"]]
        self.assertEqual(len(past), 3)
        self.assertTrue(all(e["examined"] is False for e in past))
        self.assertIn('sampleLabel: "Sample record — a woman already dismissed three times"', JS)

    def test_a_new_record_is_empty_and_the_brief_builds_from_nothing(self):
        her = Client(self.base)
        her.call("GET", "/record")
        self.assertEqual(her.call("POST", "/record/new", {}), {"started": True, "sample": False})
        rec = her.call("GET", "/record")
        self.assertEqual((rec["sample"], rec["findings"], rec["encounters"], rec["period_starts"]),
                         (False, [], [], []))
        her.call("POST", "/narrative", {"narrative": "My periods hurt every month."})
        rec = her.call("GET", "/record")
        self.assertEqual([(f["item"], f["quote"]) for f in rec["findings"]],
                         [("dysmenorrhoea", "My periods hurt every month")])
        self.assertEqual(rec["encounters"], [])   # nothing of the sample came along

    def test_starting_a_new_record_deletes_nothing(self):
        her = Client(self.base)
        her.call("POST", "/narrative", {"narrative": "My periods hurt every month."})
        old_path, _ = api._DEMO[her.cookie.split("=", 1)[1]]
        with closing(sqlite3.connect(old_path)) as conn:
            before = [conn.execute(f"SELECT * FROM {t}").fetchall() for t in store.TABLES]
        her.call("POST", "/record/new", {})
        with closing(sqlite3.connect(old_path)) as conn:
            after = [conn.execute(f"SELECT * FROM {t}").fetchall() for t in store.TABLES]
        self.assertEqual(before, after)
        self.assertTrue(any(before))
        with closing(sqlite3.connect(self.sample_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM encounters").fetchone()[0], 4)

    def test_one_visitors_new_record_does_not_touch_anothers(self):
        a, b = Client(self.base), Client(self.base)
        a.call("POST", "/narrative", {"narrative": "My periods hurt every month."})
        b.call("GET", "/record")
        b.call("POST", "/record/new", {})
        mine = [f["quote"] for f in a.call("GET", "/record")["findings"]]
        self.assertIn("My periods hurt every month", mine)
        self.assertTrue(a.call("GET", "/record")["sample"])
        self.assertEqual(b.call("GET", "/record")["findings"], [])
        self.assertTrue(only_seeded(Client(self.base).call("GET", "/record")))   # a newcomer: the sample

    def test_a_visitor_keeps_one_record(self):
        her = Client(self.base)
        her.call("GET", "/record")
        first = her.cookie
        her.call("GET", "/record")
        self.assertIsNone(her.last_set_cookie)   # no new record on a return visit
        self.assertEqual(her.cookie, first)

    def test_a_forged_token_gets_a_fresh_sample_never_another_record(self):
        a = Client(self.base)
        a.call("POST", "/narrative", {"narrative": "My periods hurt every month."})
        forger = Client(self.base)
        forger.cookie = f"{api.COOKIE}=" + "x" * 32
        rec = forger.call("GET", "/record")
        self.assertTrue(only_seeded(rec))   # a fresh sample: none of her words
        self.assertNotEqual(forger.cookie, a.cookie)

    def test_the_cookie_is_httponly_and_same_site(self):
        her = Client(self.base)
        her.call("GET", "/record")
        flags = her.last_set_cookie
        for flag in ("HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(flag, flags)

    def test_the_body_takes_no_fields(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            Client(self.base).call("POST", "/record/new", {"wipe": True})
        self.assertEqual(caught.exception.code, 422)


class AConfiguredRecordIsNeverSwitched(Server):
    demo = False

    def test_refused_and_untouched(self):
        her = Client(self.base)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            her.call("POST", "/record/new", {})
        self.assertEqual(caught.exception.code, 409)
        rec = her.call("GET", "/record")
        self.assertFalse(rec["demo"])
        self.assertEqual(rec["period_starts"], ["2027-01-01"])
        self.assertIsNone(her.cookie)   # no per-visitor records here


class ThePage(unittest.TestCase):
    def test_the_controls(self):
        self.assertIn('id="new-record"', HTML)
        self.assertIn('data-i18n="newRecord"', HTML)
        self.assertIn('newRecord: "Start a new record"', JS)
        self.assertIn('switchRecord("/record/new")', JS)
        self.assertIn('$("new-record").hidden = !rec.demo;', JS)
        # "Back to the sample" sits next to it, and only in the demo too.
        at = HTML.index('id="new-record"')
        self.assertIn('id="back-sample"', HTML[at:at + 200])
        self.assertIn('backSample: "Back to the sample"', JS)
        self.assertIn('switchRecord("/record/sample")', JS)
        self.assertIn('$("back-sample").hidden = !rec.demo;', JS)


class BackToTheSample(Server):
    def test_a_fresh_copy_of_the_sample(self):
        her = Client(self.base)
        her.call("POST", "/record/new", {})
        her.call("POST", "/narrative", {"narrative": "My periods hurt every month."})
        self.assertEqual(her.call("POST", "/record/sample", {}),
                         {"started": True, "sample": True})
        rec = her.call("GET", "/record")
        self.assertTrue(rec["sample"])
        self.assertTrue(only_seeded(rec))              # fresh: nothing she typed
        self.assertEqual(len(rec["encounters"]), 4)    # three dismissals and the booked one

    def test_deletes_nothing(self):
        her = Client(self.base)
        her.call("POST", "/record/new", {})
        her.call("POST", "/narrative", {"narrative": "My periods hurt every month."})
        own_path, _ = api._DEMO[her.cookie.split("=", 1)[1]]
        with closing(sqlite3.connect(own_path)) as conn:
            before = [conn.execute(f"SELECT * FROM {t}").fetchall() for t in store.TABLES]
        her.call("POST", "/record/sample", {})
        with closing(sqlite3.connect(own_path)) as conn:
            after = [conn.execute(f"SELECT * FROM {t}").fetchall() for t in store.TABLES]
        self.assertEqual(before, after)
        self.assertTrue(any(before))

    def test_another_visitor_is_untouched(self):
        a, b = Client(self.base), Client(self.base)
        a.call("POST", "/record/new", {})
        a.call("POST", "/narrative", {"narrative": "My periods hurt every month."})
        b.call("POST", "/record/sample", {})
        rec = a.call("GET", "/record")
        self.assertEqual((rec["sample"], len(rec["findings"])), (False, 1))

    def test_takes_no_fields(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            Client(self.base).call("POST", "/record/sample", {"seed": "other"})
        self.assertEqual(caught.exception.code, 422)


class BackToTheSampleIsRefusedForAConfiguredRecord(Server):
    demo = False

    def test_refused(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            Client(self.base).call("POST", "/record/sample", {})
        self.assertEqual(caught.exception.code, 409)


if __name__ == "__main__":
    unittest.main()
