"""The MCP servers: typed, logged, read-only where they can be, and an MCP
client cannot write a finding that bypasses the contract."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

import mcp_base
import mcp_record
import mcp_rubric
import store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NARRATIVE = ("My periods stop me going to work every month. "
             "The GP said it might be IBS.")


def call(server, tool, mid=1, **arguments):
    return server.handle({"jsonrpc": "2.0", "id": mid, "method": "tools/call",
                          "params": {"name": tool, "arguments": arguments}})


def ok(reply):
    assert "result" in reply and not reply["result"]["isError"], reply
    return reply["result"]["structuredContent"]


class RecordServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        mcp_record._conn = store.connect(os.path.join(self.tmp.name, "t.db"))
        self.s = mcp_record.server

    def tearDown(self):
        mcp_record._conn.close()
        mcp_record._conn = None
        self.tmp.cleanup()

    def append(self, narrative=NARRATIVE, **kw):
        return ok(call(self.s, "append_narrative", requested_by="clinic.import_with_consent",
                       narrative=narrative, on="2027-01-05", **kw))

    def stored_quotes(self):
        return [r[0] for r in mcp_record._conn.execute("SELECT source_quote FROM entries")]

    # -- the contract --------------------------------------------------------

    def test_client_cannot_write_a_fabricated_finding(self):
        result = self.append(candidates=[
            {"item": "dysmenorrhoea", "presence": "reported",
             "quote": "I faint from the pain every single day"},
            {"item": "stage", "presence": "reported", "quote": "My periods"}])
        reasons = {d["reason"] for d in result["dropped"] if d["from_client"]}
        self.assertEqual(reasons, {"enforce.not_literal", "enforce.untracked"})
        self.assertNotIn("I faint from the pain every single day", self.stored_quotes())
        brief = ok(call(self.s, "read_brief", requested_by="clinic.read_with_consent",
                        as_of="2027-01-05"))["brief"]
        self.assertNotIn("I faint", brief)
        self.assertIn("“My periods stop me going to work every month”", brief)

    def test_append_goes_through_enforce(self):
        from unittest import mock

        import generator
        with mock.patch("generator._enforce", wraps=generator._enforce) as enforce:
            self.append()
        enforce.assert_called_once()

    def test_a_rule_urgent_stores_nothing(self):
        result = self.append("My periods are awful. I fainted at work today.")
        self.assertFalse(result["stored"])
        self.assertEqual(result["urgent"]["rule"], "urgent.fainting.en")
        self.assertEqual(self.stored_quotes(), [])

    def test_clinician_report_goes_to_encounters_with_no_date(self):
        self.append()
        encs = ok(call(self.s, "read_encounters", requested_by="clinic.read_with_consent"))
        [gp] = encs["encounters"]
        self.assertEqual((gp["clinician"], gp["date"], gp["date_given"]),
                         ("GP", None, False))

    def test_refused_request_is_reported_not_stored(self):
        result = self.append("My periods hurt every month. Do I have endometriosis?")
        self.assertEqual([r["rule"] for r in result["refused"]], ["diagnosis.do_i_have.en"])
        self.assertNotIn("Do I have endometriosis", self.stored_quotes())

    def test_a_refused_request_stops_the_call_with_its_reason(self):
        # The client's candidate quotes the refused sentence verbatim and is
        # on-item: before 20g, _enforce would have stored it.
        result = self.append("Should I take more ibuprofen for my period pain?",
                             candidates=[{"item": "dysmenorrhoea", "presence": "reported",
                                          "quote": "my period pain"}])
        self.assertFalse(result["stored"])
        self.assertEqual(result["halted"], "refused")
        self.assertEqual(result["findings"], [])
        [refusal] = result["refused"]
        self.assertTrue(refusal["rule"].startswith("treatment."), refusal["rule"])
        self.assertTrue(refusal["message"])
        self.assertEqual(self.stored_quotes(), [])

    def test_a_refused_request_alongside_her_words_still_records_them(self):
        # The same rule as the web path (20e): only an all-refused message halts.
        result = self.append("Do I have endometriosis? My periods hurt every month.")
        self.assertTrue(result["stored"])
        self.assertEqual([r["rule"] for r in result["refused"]], ["diagnosis.do_i_have.en"])
        self.assertEqual([f["item"] for f in result["findings"]], ["dysmenorrhoea"])

    # -- read-only and append-only ------------------------------------------

    def test_reads_are_read_only_and_nothing_can_update_or_delete(self):
        tools = {t["name"]: t for t in self.s.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
        writers = {n for n, t in tools.items() if not t["annotations"]["readOnlyHint"]}
        self.assertEqual(writers, {"append_narrative", "append_encounter",
                                   "append_period_start"})
        for name, t in tools.items():
            self.assertFalse(t["annotations"]["destructiveHint"])
            self.assertNotRegex(name, r"update|delete|remove|edit|set_|replace")

    def test_reading_writes_nothing(self):
        self.append()
        before = mcp_record._conn.total_changes
        for tool in ("read_findings", "read_encounters", "read_cycles", "read_brief"):
            ok(call(self.s, tool, requested_by="clinic.read_with_consent"))
        self.assertEqual(mcp_record._conn.total_changes, before)

    def test_encounter_without_a_date_is_not_given_never_today(self):
        result = ok(call(self.s, "append_encounter", requested_by="clinic.import_with_consent",
                         clinician="GP", outcome="come back if it gets worse"))
        self.assertFalse(result["date_given"])
        [enc] = store.encounters(mcp_record._conn)
        self.assertEqual(enc.date, store.DATE_NOT_GIVEN)


class TypedAndLogged(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        mcp_record._conn = store.connect(os.path.join(self.tmp.name, "t.db"))
        self.s = mcp_record.server

    def tearDown(self):
        mcp_record._conn.close()
        mcp_record._conn = None
        self.tmp.cleanup()

    def error(self, reply):
        self.assertIn("error", reply)
        return reply["error"]

    def test_requested_by_is_required_and_must_be_a_rule_id(self):
        self.assertIn("requested_by is required",
                      self.error(call(self.s, "read_findings"))["message"])
        for bad in ("", "me", "Ask Now", "ask."):
            with self.subTest(bad=bad):
                self.assertEqual(self.error(call(self.s, "read_findings",
                                                 requested_by=bad))["code"],
                                 mcp_base.INVALID_PARAMS)

    def test_arguments_are_type_checked_before_the_tool_runs(self):
        cases = [("append_period_start", {"date": 20270101}),
                 ("append_period_start", {"date": "01/01/2027"}),
                 ("append_period_start", {"date": "2027-01-01", "supersedes": 1}),
                 ("append_encounter", {"date": "2027-01-01"}),            # no clinician
                 ("append_encounter", {"clinician": "GP", "examined": "yes"}),
                 ("append_narrative", {"narrative": "   "}),
                 ("append_narrative", {"narrative": "x" * 5001}),
                 ("append_narrative", {"narrative": "My periods hurt.",
                                       "candidates": [{"item": "dysmenorrhoea"}]})]
        for tool, args in cases:
            with self.subTest(tool=tool, args=args):
                before = mcp_record._conn.total_changes
                reply = call(self.s, tool, requested_by="clinic.import_with_consent", **args)
                self.assertEqual(self.error(reply)["code"], mcp_base.INVALID_PARAMS)
                self.assertEqual(mcp_record._conn.total_changes, before)

    def test_every_call_is_logged_with_its_rule_but_not_her_words(self):
        with self.assertLogs("amanah.mcp", "INFO") as logs:
            call(self.s, "append_narrative", requested_by="ask.now",
                 narrative="My periods stop me going to work every month.")
            call(self.s, "read_findings", requested_by="clinic.read_with_consent")
            call(self.s, "no_such_tool", requested_by="x.y")
        text = "\n".join(logs.output)
        self.assertIn("tool=append_narrative requested_by=ask.now", text)
        self.assertIn('"narrative_chars": 45', text)
        self.assertIn("tool=read_findings requested_by=clinic.read_with_consent", text)
        self.assertIn("REFUSED tool='no_such_tool'", text)
        self.assertNotIn("stop me going", text)


class Protocol(unittest.TestCase):
    s = mcp_rubric.server

    def test_initialize_negotiates_the_version(self):
        for asked, got in (("2025-06-18", "2025-06-18"), ("2024-11-05", "2024-11-05"),
                           ("1999-01-01", "2025-06-18")):
            reply = self.s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                   "params": {"protocolVersion": asked}})
            self.assertEqual(reply["result"]["protocolVersion"], got)
            self.assertIn("tools", reply["result"]["capabilities"])

    def test_notifications_get_no_reply_and_bad_messages_get_errors(self):
        self.assertIsNone(self.s.handle({"jsonrpc": "2.0",
                                         "method": "notifications/initialized"}))
        self.assertEqual(self.s.handle({"jsonrpc": "2.0", "id": 1, "method": "nope"})
                         ["error"]["code"], mcp_base.METHOD_NOT_FOUND)
        for bad in ([], "x", {"id": 1}, {"jsonrpc": "1.0", "id": 1, "method": "ping"}):
            self.assertEqual(self.s.handle(bad)["error"]["code"], mcp_base.INVALID_REQUEST)
        self.assertEqual(self.s.handle({"jsonrpc": "2.0", "id": 9, "method": "ping"}),
                         {"jsonrpc": "2.0", "id": 9, "result": {}})


class RubricServer(unittest.TestCase):
    s = mcp_rubric.server

    def test_ng73_criteria(self):
        six = ok(call(self.s, "list_criteria", requested_by="ask.now",
                      recommendation="1.3.1"))["criteria"]
        self.assertEqual(len(six), 6)
        self.assertTrue(all(c["counted"] for c in six))
        fam = ok(call(self.s, "get_criterion", requested_by="ask.now", id="family_history"))
        self.assertEqual((fam["recommendation"], fam["counted"]), ("1.3.2", False))

    def test_all_tools_read_only_and_none_scores(self):
        tools = self.s.handle({"jsonrpc": "2.0", "id": 1,
                               "method": "tools/list"})["result"]["tools"]
        for t in tools:
            self.assertTrue(t["annotations"]["readOnlyHint"], t["name"])
            self.assertNotRegex(t["name"] + t["description"].lower(),
                                r"score|assess|diagnos|risk|likel|rank")

    def test_unknown_criterion_is_an_error_result(self):
        reply = call(self.s, "get_criterion", requested_by="ask.now", id="stage_4")
        self.assertTrue(reply["result"]["isError"])

    def test_rubric_is_swappable_by_file(self):
        other = {"id": "other-guideline", "guideline": "Another guideline",
                 "criteria": [{"id": "x", "label": "Criterion X",
                               "recommendation": "2.1", "counted": True}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                         encoding="utf-8") as fh:
            json.dump(other, fh)
        try:
            saved = mcp_rubric.RUBRIC
            mcp_rubric.RUBRIC = mcp_rubric.load(fh.name)
            info = ok(call(self.s, "rubric_info", requested_by="ask.now"))
            crit = ok(call(self.s, "list_criteria", requested_by="ask.now"))["criteria"]
        finally:
            mcp_rubric.RUBRIC = saved
            os.unlink(fh.name)
        self.assertEqual(info["id"], "other-guideline")
        self.assertEqual([c["id"] for c in crit], ["x"])

    def test_ng73_rubric_matches_the_schema(self):
        from schema import NICE, TrackedItem
        ids = {c["id"] for c in mcp_rubric.ng73()["criteria"] if c["counted"]}
        self.assertEqual(ids, {i.value for i in TrackedItem if i.source == NICE})


class OverStdio(unittest.TestCase):
    def test_both_servers_start_and_speak_only_protocol_on_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in (["mcp_record.py", "--db", os.path.join(tmp, "t.db")],
                         ["mcp_rubric.py"]):
                with self.subTest(server=args[0]):
                    messages = [
                        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": "2025-06-18"}},
                        {"jsonrpc": "2.0", "method": "notifications/initialized"},
                        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                        "this is not json"]
                    stdin = "\n".join(m if isinstance(m, str) else json.dumps(m)
                                      for m in messages) + "\n"
                    env = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
                    r = subprocess.run([sys.executable, *args], cwd=ROOT, input=stdin,
                                       capture_output=True, text=True, encoding="utf-8",
                                       env=env, timeout=30)
                    replies = [json.loads(line) for line in r.stdout.splitlines()]
                    self.assertEqual([x.get("id") for x in replies], [1, 2, None])
                    self.assertIn("serverInfo", replies[0]["result"])
                    self.assertTrue(replies[1]["result"]["tools"])
                    self.assertEqual(replies[2]["error"]["code"], mcp_base.PARSE_ERROR)
                    self.assertIn("ready on stdio", r.stderr)


if __name__ == "__main__":
    unittest.main()
