"""The plan panel's reasons are the planner's own.

agent.decide checks its rules in RULE_ORDER and the first that holds
decides. For every action it did not choose it emits the rules that were
checked and did not hold, each in its own words from the facts it tested,
or, if that action's rules come after the deciding one, that it was not
reached. The page displays these and holds no rule names of its own."""

import json
import os
import pathlib
import re
import tempfile
import threading
import unittest
import urllib.request
from contextlib import closing
from datetime import date
from inspect import getsource
from unittest import mock

import agent
import api
import probes
import run_pipeline
import safety
import sample_record
import store
import verifier
import views
from agent import Action, Observation
from schema import ClinicalBrief, Finding, Presence, TrackedItem

I, P = TrackedItem, Presence
ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
TODAY = date(2027, 1, 5)
STARTS = (date(2026, 11, 14), date(2026, 12, 12))   # day 25: not in a period
ALL_BUT_PERIOD = tuple(Finding(i, P.DENIED, "no") for i in agent.GOAL
                       if i not in agent.PERIOD_BOUND)
ALL = tuple(Finding(i, P.DENIED, "no") for i in agent.GOAL)

# One observation per rule, each making that rule the one that decides.
SCENARIOS = {
    "escalate.no_appointment": Observation(TODAY, None, STARTS, ClinicalBrief(ALL)),
    "ask.no_appointment": Observation(TODAY, None, STARTS, ClinicalBrief()),
    "brief.goal_met": Observation(TODAY, date(2027, 1, 26), STARTS, ClinicalBrief(ALL)),
    "brief.deadline": Observation(TODAY, date(2027, 1, 6), STARTS, ClinicalBrief()),
    "ask.now": Observation(TODAY, date(2027, 1, 26), STARTS, ClinicalBrief()),
    "ask.cycle_unknown": Observation(TODAY, date(2027, 1, 26), (),
                                     ClinicalBrief(ALL_BUT_PERIOD)),
    "wait.next_period": Observation(TODAY, date(2027, 1, 26), STARTS,
                                    ClinicalBrief(ALL_BUT_PERIOD)),
    "wait.refused": Observation(TODAY, date(2027, 1, 8), STARTS,
                                ClinicalBrief(ALL_BUT_PERIOD)),
}


def assert_from_the_planner(case, d: dict) -> None:
    """THE CHECK: every ruled-out reason is one the rule order implies."""
    chosen = agent.RULE_ORDER.index(d["rule"])
    case.assertEqual({r["action"] for r in d["ruled_out"]},
                     {a.value for a in Action} - {d["action"]})
    for r in d["ruled_out"]:
        case.assertTrue(r["reason"]["en"] and r["reason"]["ar"], r)
        own = [x for x in agent.RULE_ORDER if agent.RULE_ACTION[x].value == r["action"]]
        if r["reached"]:
            # Checked before the deciding rule, did not hold, belong to that action.
            case.assertEqual(r["rules"], [x for x in own if agent.RULE_ORDER.index(x) < chosen])
        else:
            # Every rule of that action comes after the one that decided.
            case.assertEqual(r["rules"], [d["rule"]])
            case.assertTrue(all(agent.RULE_ORDER.index(x) > chosen for x in own), r)


class EveryReasonComesFromThePlanner(unittest.TestCase):
    def test_each_rule_decides_its_scenario(self):
        for rule, obs in SCENARIOS.items():
            with self.subTest(rule=rule):
                d = views.decision(agent.decide(obs))
                self.assertEqual(d["rule"], rule)
                assert_from_the_planner(self, d)
                self.assertTrue(d["explanation"]["en"] and d["explanation"]["ar"])

    def test_reasons_are_written_from_the_facts_tested(self):
        d = views.decision(agent.decide(SCENARIOS["wait.refused"]))
        wait = next(r for r in d["ruled_out"] if r["action"] == "WAIT_UNTIL")
        self.assertEqual(wait["rules"], ["wait.next_period"])
        self.assertIn("9 Jan 2027", wait["reason"]["en"])     # her next period
        self.assertIn("8 Jan 2027", wait["reason"]["en"])     # the appointment
        self.assertTrue(d["refused_wait"])
        d = views.decision(agent.decide(SCENARIOS["ask.now"]))
        escalate = next(r for r in d["ruled_out"] if r["action"] == "ESCALATE")
        self.assertEqual(escalate["reason"]["en"], "An appointment is booked for 26 Jan 2027.")
        wait = next(r for r in d["ruled_out"] if r["action"] == "WAIT_UNTIL")
        self.assertEqual((wait["reached"], wait["rules"]), (False, ["ask.now"]))

    def test_the_rule_order_is_the_order_decide_checks_them(self):
        src = getsource(agent._decide) + getsource(agent._ask)
        returned = re.findall(r'"((?:escalate|brief|ask|wait)\.[a-z_]+)"', getsource(agent._decide))
        self.assertEqual(list(dict.fromkeys(returned)), list(agent.RULE_ORDER))
        self.assertTrue(src)

    def test_through_the_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sample.db")
            with closing(store.connect(path)) as conn:
                sample_record.seed(conn)
            with mock.patch.dict(os.environ, {"AMANAH_DB": path, "OPENAI_API_KEY": "",
                                              "AMANAH_RATE_LIMIT": "100/60"}):
                server = api.make_server("127.0.0.1", 0)
                base = "http://127.0.0.1:%d" % server.server_address[1]
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    req = urllib.request.Request(
                        base + "/narrative", method="POST",
                        data=json.dumps({"narrative": "My periods hurt every month."}).encode(),
                        headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=30) as r:
                        result = json.load(r)
                    with urllib.request.urlopen(base + "/plan", timeout=30) as r:
                        plan = json.load(r)
                    with urllib.request.urlopen(base + "/probes", timeout=30) as r:
                        served = json.load(r)["probes"]
                finally:
                    server.shutdown()
                    server.server_close()
        decided = next(s for s in result["stages"] if s["name"] == "plan")["decision"]
        for d in (decided, plan):
            assert_from_the_planner(self, d)
        self.assertEqual(served, list(probes.PROBES))


class ThePageHoldsNoRuleNames(unittest.TestCase):
    def known_rule_ids(self) -> set[str]:
        ids = set(agent.RULE_ORDER)
        ids |= {r.id for rules in safety.RULES.values() for r in rules}
        ids |= {p["expect"].split(" ")[0] for p in probes.PROBES if "." in p["expect"].split(" ")[0]}
        literal = re.compile(r'"([a-z]+(?:_[a-z]+)*\.[a-z_]+(?:\.[a-z]{2})?)"')
        for module in (verifier, run_pipeline, agent, safety):
            ids |= set(literal.findall(getsource(module)))
        return ids

    def test_app_js_contains_no_rule_identifiers(self):
        ids = self.known_rule_ids()
        self.assertGreater(len(ids), 30)
        for rule in sorted(ids):
            with self.subTest(rule=rule):
                self.assertNotIn(rule, JS)

    def test_no_string_in_app_js_is_shaped_like_a_rule_id(self):
        shaped = re.findall(r'["\'`]([a-z]+(?:_[a-z]+)*\.[a-z_]+(?:\.[a-z]{2})?)["\'`]', JS)
        self.assertEqual(shaped, [])

    def test_the_page_shows_what_it_is_given(self):
        self.assertIn("(d.ruled_out || []).find((x) => x.action === a)", JS)
        self.assertIn("said(r.reason)", JS)
        self.assertIn("said(d.explanation)", JS)
        self.assertIn("said(why.text)", JS)
        self.assertIn('api("GET", "/probes")', JS)
        for gone in ("RULE_ORDER", "RULE_ACTION", "didNotHold", "notReached", "whyNothing"):
            self.assertNotIn(gone, JS)


if __name__ == "__main__":
    unittest.main()
