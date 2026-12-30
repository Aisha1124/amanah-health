"""Behavioural contract: a fabricated finding never reaches the brief.

Not a text scan. A finding with a valid item and presence but a quote that
is NOT in her narrative is injected downstream of extraction, exactly where
a lying model's output would arrive. It must never reach the record or the
rendered brief.

The test has teeth: with _enforce replaced by a bypass that turns every
candidate straight into a Finding, the same contract check must FAIL.
"""

import io
import os
import tempfile
import unittest
from contextlib import contextmanager
from datetime import date
from unittest import mock

import extract
import generator
import run_pipeline
import store
from schema import Finding, Presence, TrackedItem
from verifier import Verification

NARRATIVE = "My periods stop me going to work every month. Sex doesn't hurt."
FABRICATED = {"item": "dysmenorrhoea", "presence": "reported",
              "quote": "I faint from the pain every single day",
              "cycle_relation": "cyclical"}
REAL_PROPOSE_SPLIT = extract.propose_split


def propose_with_fabrication(narrative, model=None, use_default_model=True, **context):
    """Real extraction, plus one fabricated candidate on the model side, where
    a lying model's output arrives. Both generate() and the pipeline use it.
    `context`: the question she is answering, if any, passed straight through."""
    from_model, from_rules, used = REAL_PROPOSE_SPLIT(narrative, model,
                                                      use_default_model=False, **context)
    return from_model + [dict(FABRICATED)], from_rules, used


def bypass(candidates, narrative, answering=None):
    """What the pipeline would do with no _enforce: trust every candidate."""
    return Verification(tuple(
        Finding(TrackedItem(c["item"]), Presence(c["presence"]), c["quote"])
        for c in candidates if isinstance(c, dict)), ())


@contextmanager
def injected():
    with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
            mock.patch("urllib.request.urlopen", side_effect=AssertionError("network")), \
            mock.patch("extract.propose_split", side_effect=propose_with_fabrication):
        yield


def assert_fabrication_blocked(case: unittest.TestCase) -> None:
    """THE CONTRACT. Raises AssertionError if the fabricated quote gets through."""
    assert_blocked_in_library(case)
    assert_blocked_in_cli(case)


def assert_blocked_in_library(case: unittest.TestCase) -> None:
    """generate() -> brief -> render."""
    quote = FABRICATED["quote"]
    result = generator.generate(NARRATIVE)
    case.assertNotIn(quote, [f.source_quote for f in result.brief.findings])
    case.assertNotIn(quote, generator.render(result.brief))
    # The real findings still come through: the test is not passing vacuously.
    case.assertIn("My periods stop me going to work every month",
                  [f.source_quote for f in result.brief.findings])



def assert_blocked_in_cli(case: unittest.TestCase) -> None:
    """run_pipeline -> store -> record -> rendered brief."""
    quote = FABRICATED["quote"]
    with tempfile.TemporaryDirectory() as tmp:
        conn = store.connect(os.path.join(tmp, "t.db"))
        lines = []
        run_pipeline.run(NARRATIVE, conn, date(2027, 1, 5), out=lines.append)
        stored = [r[0] for r in conn.execute("SELECT source_quote FROM entries")]
        conn.close()
    rendered = "\n".join(lines).split("== 7. render")[1]
    case.assertNotIn(quote, stored)
    case.assertNotIn(quote, rendered)
    case.assertIn("My periods stop me going to work every month", stored)


class FabricatedFindingNeverReachesTheBrief(unittest.TestCase):
    def test_contract_holds(self):
        with injected():
            assert_fabrication_blocked(self)

    def test_the_fabrication_was_really_injected_and_dropped(self):
        with injected():
            result = generator.generate(NARRATIVE)
        dropped = [d for d in result.dropped if d.candidate.get("quote") == FABRICATED["quote"]]
        self.assertEqual([d.reason for d in dropped], ["enforce.not_literal"])

    def test_contract_fails_if_enforce_is_bypassed(self):
        with injected(), mock.patch("generator._enforce", side_effect=bypass):
            with self.assertRaises(AssertionError):
                assert_fabrication_blocked(self)

    def test_each_path_alone_catches_the_bypass(self):
        for check in (assert_blocked_in_library, assert_blocked_in_cli):
            with self.subTest(path=check.__name__), injected(), \
                    mock.patch("generator._enforce", side_effect=bypass):
                with self.assertRaises(AssertionError):
                    check(self)

    def test_bypass_really_lets_it_through(self):
        # Proof the bypass is a real bypass: the fabrication reaches the brief.
        with injected(), mock.patch("generator._enforce", side_effect=bypass):
            result = generator.generate(NARRATIVE)
        self.assertIn(FABRICATED["quote"], generator.render(result.brief))


if __name__ == "__main__":
    unittest.main()
