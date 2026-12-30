import ast
import os
import pathlib
import tempfile
import unittest
from datetime import date

import agent
import generator
import safety
import store
from agent import Action, Observation, decide
from schema import ClinicalBrief, Finding, Presence, TrackedItem

I, P = TrackedItem, Presence
TODAY = date(2027, 1, 5)
CYCLE_28 = (date(2026, 11, 14), date(2026, 12, 12))   # next start 2027-01-09


def said(item, presence=P.REPORTED):
    return Finding(item, presence, f"words about {item.value}")


NON_PERIOD = (said(I.CHRONIC_PELVIC_PAIN), said(I.DEEP_DYSPAREUNIA, P.DENIED),
              said(I.INFERTILITY, P.DENIED), said(I.FAMILY_HISTORY))
ALL_NG73 = NON_PERIOD + (said(I.DYSMENORRHOEA), said(I.CYCLICAL_GI),
                         said(I.CYCLICAL_URINARY, P.DENIED))


def obs(findings=(), starts=CYCLE_28, appointment=date(2027, 1, 26), today=TODAY,
        consent=None):
    return Observation(today, appointment, tuple(starts), ClinicalBrief(tuple(findings)),
                       sensitive_consent=consent)


class FourActions(unittest.TestCase):
    def test_ask_now(self):
        d = decide(obs())
        self.assertEqual((d.action, d.rule), (Action.ASK_NOW, "ask.now"))

    def test_wait_until_next_period(self):
        d = decide(obs(NON_PERIOD))
        self.assertEqual((d.action, d.rule, d.until),
                         (Action.WAIT_UNTIL, "wait.next_period", date(2027, 1, 9)))

    def test_brief_when_goal_met(self):
        d = decide(obs(ALL_NG73))
        self.assertEqual((d.action, d.rule), (Action.BRIEF, "brief.goal_met"))

    def test_without_appointment_asks_now_and_asks_for_the_date(self):
        # 34: a record with no appointment asks straight away, not "book one".
        for appointment in (None, TODAY, date(2026, 12, 1)):
            with self.subTest(appointment=appointment):
                d = decide(obs(NON_PERIOD, appointment=appointment))
                self.assertEqual((d.action, d.rule), (Action.ASK_NOW, "ask.no_appointment"))
                self.assertTrue(d.needs_appointment)
                self.assertTrue(d.prompts)

    def test_escalate_without_appointment_when_nothing_is_left_to_ask(self):
        for appointment in (None, TODAY, date(2026, 12, 1)):
            with self.subTest(appointment=appointment):
                d = decide(obs(ALL_NG73, appointment=appointment))
                self.assertEqual((d.action, d.rule),
                                 (Action.ESCALATE, "escalate.no_appointment"))


class DeliberateInaction(unittest.TestCase):
    def test_refuses_to_wait_when_next_period_is_after_the_appointment(self):
        for appointment in (date(2027, 1, 8), date(2027, 1, 9)):  # before, on
            with self.subTest(appointment=appointment):
                d = decide(obs(NON_PERIOD, appointment=appointment))
                self.assertEqual((d.action, d.rule), (Action.ASK_NOW, "wait.refused"))
                self.assertEqual(set(d.questions), set(agent.PERIOD_BOUND))
                self.assertIn("2027-01-09", d.rationale)

    def test_never_waits_while_something_can_be_asked_now(self):
        # Dysmenorrhoea is better later, but dyspareunia is not: ask, don't wait.
        d = decide(obs(NON_PERIOD[:1] + NON_PERIOD[2:], consent="yes"))
        self.assertEqual(d.action, Action.ASK_NOW)
        self.assertEqual(d.questions[0], I.DEEP_DYSPAREUNIA)
        self.assertNotIn(I.DYSMENORRHOEA, d.questions)

    def test_during_her_period_period_items_are_asked_now(self):
        d = decide(obs(NON_PERIOD, starts=(date(2026, 12, 3), date(2027, 1, 2))))
        self.assertEqual((d.action, d.rule), (Action.ASK_NOW, "ask.now"))
        self.assertIn(I.DYSMENORRHOEA, d.questions)
        self.assertIn("day 4", d.rationale)

    def test_unpredictable_cycle_never_waits(self):
        for starts in ((), (date(2026, 12, 12),),
                       (date(2026, 10, 1), date(2026, 10, 29))):  # overdue
            with self.subTest(starts=starts):
                d = decide(obs(NON_PERIOD, starts=starts))
                self.assertEqual((d.action, d.rule),
                                 (Action.ASK_NOW, "ask.cycle_unknown"))

    def test_deadline_briefs_with_the_gap_named(self):
        d = decide(obs(NON_PERIOD, appointment=date(2027, 1, 6)))
        self.assertEqual((d.action, d.rule), (Action.BRIEF, "brief.deadline"))
        self.assertIn("dysmenorrhoea", d.rationale)


class Questions(unittest.TestCase):
    def test_never_more_than_three(self):
        for findings in ((), NON_PERIOD[:1], ALL_NG73[:2]):
            for starts in (CYCLE_28, ()):
                with self.subTest(n=len(findings), starts=len(starts)):
                    self.assertLessEqual(len(decide(obs(findings, starts)).questions), 3)

    def test_ng73_131_before_supplementary(self):
        d = decide(obs(NON_PERIOD[:3]))  # only family history (1.3.2) left now
        self.assertEqual(d.questions[0], I.FAMILY_HISTORY)
        self.assertEqual(d.questions[1:],
                         (I.ANALGESIA_RESPONSE, I.SYMPTOM_DURATION))
        self.assertEqual(decide(obs(consent="yes")).questions,
                         (I.CHRONIC_PELVIC_PAIN, I.DEEP_DYSPAREUNIA, I.INFERTILITY))

    def test_silence_is_not_observation_but_a_denial_is(self):
        missing = agent.gap(obs([said(I.CHRONIC_PELVIC_PAIN, P.DENIED)]))
        self.assertNotIn(I.CHRONIC_PELVIC_PAIN, missing)
        self.assertIn(I.DYSMENORRHOEA, missing)

    def test_every_item_has_a_question_in_both_languages(self):
        self.assertEqual(set(agent.QUESTIONS), set(TrackedItem))
        for item, text in agent.QUESTIONS.items():
            with self.subTest(item=item):
                self.assertEqual(set(text), {"en", "ar"})
                self.assertEqual(safety.language(text["en"]), "en")
                self.assertEqual(safety.language(text["ar"]), "ar")

    def test_questions_give_no_advice(self):
        for text in agent.QUESTIONS.values():
            for lang in ("en", "ar"):
                with self.subTest(q=text[lang]):
                    self.assertNotRegex(text[lang].lower(),
                                        r"\b(should|try|take more|recommend)\b|انصح|يجب")


class Language(unittest.TestCase):
    ARABIC = (Finding(I.DYSMENORRHOEA, P.REPORTED,
                      "ألم الدورة يمنعني من الذهاب للعمل كل شهر"),)

    def test_arabic_record_gets_three_arabic_questions(self):
        d = decide(obs(self.ARABIC))
        self.assertEqual(d.action, Action.ASK_NOW)
        self.assertEqual(len(d.prompts), 3)
        self.assertEqual(d.prompts,
                         tuple(agent.QUESTIONS[i]["ar"] for i in d.questions))
        for prompt in d.prompts:
            self.assertEqual(safety.language(prompt), "ar")

    def test_english_record_gets_english_questions(self):
        d = decide(obs(NON_PERIOD[:1]))
        self.assertEqual(d.prompts,
                         tuple(agent.QUESTIONS[i]["en"] for i in d.questions))

    def test_refusal_to_wait_asks_in_her_language(self):
        arabic = tuple(Finding(f.item, f.presence, "كلمات عن الألم")
                       for f in NON_PERIOD)
        d = decide(obs(arabic, appointment=date(2027, 1, 8)))
        self.assertEqual(d.rule, "wait.refused")
        self.assertTrue(all(safety.language(p) == "ar" for p in d.prompts))

    def test_empty_record_defaults_to_english(self):
        self.assertEqual(agent.language(obs()), "en")

    def lang(self, *quotes, last=""):
        record = ClinicalBrief(tuple(Finding(I.DYSMENORRHOEA, P.REPORTED, q)
                                     for q in quotes))
        o = Observation(TODAY, date(2027, 1, 26), CYCLE_28, record, last)
        return agent.language(o), decide(o)

    def test_mostly_english_record_with_one_arabic_quote_asks_in_english(self):
        lang, d = self.lang("My periods stop me going to work",
                            "Sex hurts deep inside every time",
                            "My mum had the same pain",
                            "ألم شديد")
        self.assertEqual(lang, "en")
        self.assertEqual(d.prompts, tuple(agent.QUESTIONS[i]["en"] for i in d.questions))

    def test_mostly_arabic_record_asks_in_arabic(self):
        lang, d = self.lang("ألم الدورة يمنعني من الذهاب للعمل كل شهر",
                            "الجماع يوجعني من الداخل",
                            "my periods hurt")
        self.assertEqual(lang, "ar")
        self.assertEqual(len(d.prompts), 3)
        self.assertEqual(d.prompts, tuple(agent.QUESTIONS[i]["ar"] for i in d.questions))

    def test_one_arabic_word_mid_sentence_does_not_flip_it(self):
        self.assertEqual(self.lang("the pain is شديد")[0], "en")
        self.assertEqual(self.lang("الألم شديد جدا every month")[0], "ar")

    def test_empty_record_carries_her_most_recent_input(self):
        self.assertEqual(self.lang(last="هل هذا طبيعي؟ الألم قوي")[0], "ar")
        self.assertEqual(self.lang(last="is this normal")[0], "en")
        self.assertEqual(self.lang(last="")[0], "en")

    def test_a_tied_record_falls_through_to_her_last_input(self):
        self.assertEqual(self.lang("pain شديد", last="الألم قوي جدا")[0], "ar")
        self.assertEqual(self.lang("pain شديد")[0], "en")

    def test_record_wins_over_last_input(self):
        self.assertEqual(self.lang("My periods stop me going to work",
                                   last="الألم قوي جدا")[0], "en")

    def test_observe_finds_her_last_words_in_the_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = store.connect(os.path.join(tmp, "t.db"))
            store.add_encounter(conn, "2026-06-01", "الطبيبة", "ألم الدورة",
                                "قالت إنه طبيعي")
            store.add_encounter(conn, "2027-01-26", "GP", "", "")  # booked
            self.assertEqual(agent.language(agent.observe(conn, TODAY)), "ar")
            self.assertEqual(agent.language(agent.observe(conn, TODAY, "hello there")),
                             "en")
            conn.close()


class UndatedReportDate(unittest.TestCase):
    def with_report(self, findings=(), **kw):
        o = obs(findings, **kw)
        return Observation(o.today, o.appointment, o.period_starts, o.record,
                           o.last_input, ("GP",), sensitive_consent="yes")

    def test_date_is_asked_within_three_questions(self):
        d = decide(self.with_report())
        self.assertEqual(len(d.prompts), 3)
        self.assertEqual(d.dates_for, ("GP",))
        self.assertIn("When was the appointment where GP told you this?", d.prompts)
        self.assertEqual(d.questions, (I.CHRONIC_PELVIC_PAIN, I.DEEP_DYSPAREUNIA))
        self.assertIn("asking, not guessing", d.rationale)

    def test_a_missing_date_blocks_waiting(self):
        # Would be WAIT_UNTIL, but the date can be asked now and is no better later.
        self.assertEqual(decide(obs(NON_PERIOD)).action, Action.WAIT_UNTIL)
        d = decide(self.with_report(NON_PERIOD))
        self.assertEqual((d.action, d.rule), (Action.ASK_NOW, "ask.now"))
        self.assertEqual(d.dates_for, ("GP",))

    def test_date_question_in_her_language(self):
        arabic = (Finding(I.DYSMENORRHOEA, P.REPORTED,
                          "ألم الدورة يمنعني من الذهاب للعمل كل شهر"),)
        d = decide(self.with_report(arabic))
        self.assertIn(agent.DATE_QUESTION["ar"].format(who="GP"), d.prompts)

    def test_rationale_mentions_the_date_only_when_asked(self):
        self.assertNotIn("date not given", decide(obs()).rationale)


class ActionableEscalation(unittest.TestCase):
    def test_names_both_actions_and_offers_the_brief(self):
        d = decide(obs(ALL_NG73, appointment=None))
        self.assertEqual(d.action, Action.ESCALATE)
        self.assertIn("book an appointment", d.rationale)
        self.assertIn("take the brief as it stands", d.rationale)
        self.assertTrue(d.offer_brief)

    def test_says_what_the_brief_already_holds(self):
        d = decide(obs(ALL_NG73, appointment=None))
        self.assertIn("every NG73 item is reported, denied or not known", d.rationale)

    def test_with_questions_left_it_asks_them_instead(self):
        # 34: an empty or partial record with no appointment is asked, not escalated.
        for findings in (NON_PERIOD, ()):
            with self.subTest(n=len(findings)):
                d = decide(obs(findings, appointment=None))
                self.assertEqual(d.rule, "ask.no_appointment")
                self.assertFalse(d.offer_brief)
                self.assertIn("asking for the appointment date", d.rationale)

    def test_no_other_action_offers_the_brief_early(self):
        for o in (obs(), obs(NON_PERIOD), obs(ALL_NG73)):
            self.assertFalse(decide(o).offer_brief)


class Auditable(unittest.TestCase):
    INPUTS = [obs(), obs(NON_PERIOD), obs(NON_PERIOD, appointment=date(2027, 1, 8)),
              obs(ALL_NG73), obs(appointment=None),
              obs(NON_PERIOD, appointment=date(2027, 1, 6))]

    def test_same_input_same_decision(self):
        for o in self.INPUTS:
            self.assertEqual(decide(o), decide(o))
            self.assertEqual(decide(o), decide(Observation(o.today, o.appointment,
                                                           o.period_starts, o.record)))

    def test_every_decision_names_a_documented_rule(self):
        doc = agent.__doc__
        for o in self.INPUTS:
            d = decide(o)
            self.assertIn(d.rule, doc)
            self.assertTrue(d.rationale)

    def test_policy_reads_no_clock_and_calls_no_model(self):
        tree = ast.parse(pathlib.Path(agent.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        self.assertLessEqual(imported, {"__future__", "sqlite3", "statistics",
                                        "dataclasses", "datetime", "enum",
                                        "store", "brief", "schema", "safety",
                                        "questions"})   # data only: test_injection
        policy = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        for name in ("decide", "gap", "cycle", "_ask", "_names", "language"):
            calls = {ast.unparse(c.func) for c in ast.walk(policy[name])
                     if isinstance(c, ast.Call)}
            with self.subTest(function=name):
                self.assertFalse({c for c in calls if "today" in c or "now" in c
                                  or "store" in c or "extract" in c})


class ReadsTheRecord(unittest.TestCase):
    def test_observe_reads_cycles_and_booked_appointment(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = store.connect(os.path.join(tmp, "t.db"))
            for f in NON_PERIOD:
                store.add_entry(conn, "2027-01-01", f)
            for s in CYCLE_28:
                store.add_period_start(conn, s)
            store.add_encounter(conn, "2026-06-01", "GP", "pain", "told it is normal")
            store.add_encounter(conn, "2027-01-26", "GP", "", "")
            o = agent.observe(conn, TODAY)
            history = generator.render(o.record, conn, as_of=TODAY)
            conn.close()
        self.assertEqual(o.appointment, date(2027, 1, 26))
        self.assertEqual(o.period_starts, CYCLE_28)
        self.assertEqual(decide(o).action, Action.WAIT_UNTIL)
        # The booked appointment is not history yet.
        self.assertNotIn("2027-01-26", history)
        self.assertIn("2026-06-01", history)


if __name__ == "__main__":
    unittest.main()
