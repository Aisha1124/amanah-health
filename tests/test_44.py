"""44: an empty message is never sent, and a problem is said in plain words
in the conversation, never as a raw server string at the top of the page."""

import json
import os
import pathlib
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import api

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def strings(lang):
    start = JS.index(f"\n  {lang}: {{")
    return JS[start:JS.index("\n  }", start)]


class AnEmptyMessageIsNeverSent(unittest.TestCase):
    def test_send_is_disabled_unless_there_is_something_to_send(self):
        self.assertIn('$("send").disabled = state.sending || !$("narrative").value.trim();', JS)
        counter = JS[JS.index("function updateCounter"):JS.index("document.addEventListener")]
        self.assertIn("canSend();", counter)            # on every keystroke

    def test_enter_on_an_empty_box_does_nothing(self):
        keys = JS[JS.index('addEventListener("keydown"'):]
        keys = keys[:keys.index("});")]
        self.assertIn("e.preventDefault();", keys)       # never a blank line either
        self.assertIn('if (!$("send").disabled) send(', keys)

    def test_send_itself_returns_silently(self):
        body = JS[JS.index("async function send(text)"):]
        self.assertIn("if (!text.trim() || state.sending) return;", body[:300])
        self.assertNotIn("emptyNarrative", JS)           # no message about it either


class ProblemsAreSaidInTheConversation(unittest.TestCase):
    def test_no_error_line_at_the_top_of_the_page(self):
        self.assertNotIn('id="error"', HTML)
        self.assertNotIn("showError", JS)
        self.assertNotIn("err.message", JS)              # a server string is never shown

    def test_every_problem_goes_through_the_thread(self):
        say = JS[JS.index("function sayError"):JS.index("function canSend")]
        self.assertIn('state.thread.push({ who: "agent", ack: plainError(err), problem: true });', say)
        catches = re.findall(r"catch \((err)\) \{\s*([^\n]+)", JS)
        self.assertTrue(catches)

    def test_plain_words_in_both_languages(self):
        for key in ("errFailed", "errBusy", "errCheck", "overCap", "visitWhoNeeded"):
            for lang in ("en", "ar"):
                with self.subTest(key=key, lang=lang):
                    self.assertRegex(strings(lang), rf"\b{key}: ")
        for lang in ("en", "ar"):
            text = strings(lang)
            for dev in ("HTTP", "error:", "internal", "Traceback", "429", "500", "narrative"):
                line = [l for l in text.splitlines() if re.search(r"\berr(Failed|Busy|Check)\b", l)]
                self.assertFalse(any(dev in l for l in line), (lang, dev))

    def test_the_status_decides_the_sentence(self):
        plain = JS[JS.index("function plainError"):JS.index("function sayError")]
        self.assertIn('if (err && err.status === 429) return "errBusy";', plain)
        self.assertIn('return "errFailed";   // a server error, or no connection at all', plain)


class TheServerSaysNothingDeveloperish(unittest.TestCase):
    def test_a_forced_server_error_carries_no_traceback(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"AMANAH_DB": os.path.join(tmp, "t.db"),
                                             "OPENAI_API_KEY": ""}), \
                mock.patch("run_pipeline.pipeline", side_effect=RuntimeError("secret detail")):
            server = api.make_server("127.0.0.1", 0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                req = urllib.request.Request(
                    "http://127.0.0.1:%d/narrative" % server.server_address[1], method="POST",
                    data=json.dumps({"narrative": "My periods hurt."}).encode(),
                    headers={"Content-Type": "application/json"})
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(req, timeout=30)
                self.assertEqual(caught.exception.code, 500)
                body = caught.exception.read().decode()
                self.assertNotIn("secret detail", body)
                self.assertNotIn("Traceback", body)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
