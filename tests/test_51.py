"""51: the first load never shows an empty page.

On a cold start the shell arrives before the data. Until the record has
loaded, the headline, the conversation and the brief say it is waking up;
the first fetches are retried with a short backoff; if they still fail, the
conversation says so plainly."""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")


def block(lang):
    start = JS.index(f"\n  {lang}: {{")
    return JS[start:JS.index("\n  }", start)]


class TheLoadingState(unittest.TestCase):
    def test_said_in_both_languages(self):
        for key in ("waking", "wakingHead", "loadFailed", "loadFailedShort", "loadFailedHead"):
            for lang in ("en", "ar"):
                with self.subTest(key=key, lang=lang):
                    self.assertRegex(block(lang), rf"\n    {key}: ")
        self.assertIn('waking: "Waking up, this takes a moment on the free tier."', JS)

    def test_headline_conversation_brief_and_probes_say_it(self):
        show = JS[JS.index("function showLoading"):JS.index("function loadFailed")]
        for part in ('$("headline").textContent = t.wakingHead', '$("thread").replaceChildren(',
                     '$("brief-body").replaceChildren('):
            self.assertIn(part, show)
        self.assertIn('$("probes").replaceChildren(el("p", { cls: "loading-note", text: T().waking }));', JS)

    def test_shown_before_the_first_fetch(self):
        start = JS[JS.index('document.addEventListener("DOMContentLoaded"'):]
        self.assertLess(start.index("showLoading();"), start.index("await withRetry(refresh);"))

    def test_kept_through_a_language_switch_while_waking(self):
        self.assertIn("if (!state.record && !state.thread.length) showLoading();", JS)


class Retries(unittest.TestCase):
    def test_the_first_fetches_are_retried(self):
        self.assertIn("await withRetry(refresh);", JS)
        self.assertIn('withRetry(() => api("GET", "/probes"))', JS)

    def test_a_few_times_with_a_short_backoff_and_only_when_transient(self):
        delays = [int(d) for d in
                  re.search(r"const RETRY_DELAYS = \[([^\]]+)\]", JS).group(1).split(",")]
        # 51a: about a minute in all, to cover a free-tier spin-up; each wait
        # backs off, never longer than 10 s.
        self.assertEqual(delays, sorted(delays))
        self.assertLessEqual(max(delays), 10_000)
        self.assertTrue(55_000 <= sum(delays) <= 65_000, sum(delays))
        self.assertGreater(len(delays), 4)
        self.assertIn("const transient = (err) => !err.status || [502, 503, 504].includes(err.status);", JS)
        retry = JS[JS.index("async function withRetry"):]
        self.assertIn("if (i >= RETRY_DELAYS.length || !transient(err)) throw err;", retry[:400])


class IfItStillFails(unittest.TestCase):
    def test_said_plainly_in_the_conversation(self):
        failed = JS[JS.index("function loadFailed"):JS.index("const transient")]
        self.assertIn('state.thread = [{ who: "agent", ack: "loadFailed", problem: true }];', failed)
        self.assertIn("renderThread();", failed)
        start = JS[JS.index('document.addEventListener("DOMContentLoaded"'):]
        self.assertIn("} catch (err) {\n    // Still nothing after the retries: say so plainly, "
                      "in the conversation.\n    loadFailed();", start)

    def test_the_probes_never_add_a_second_message(self):
        self.assertIn('$("probes").replaceChildren(el("p", { cls: "loading-note", text: T().loadFailedShort }));', JS)


if __name__ == "__main__":
    unittest.main()
