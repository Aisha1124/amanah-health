"""Fails if any CLAUDE.md architecture rule is violated IN CODE.

The scan reads code, not prose. Source is parsed into an AST, so comments
never reach it, and docstrings are dropped before scanning. SQL is judged
by what EXECUTES: a statement-shaped UPDATE or DELETE in a code string is a
violation, the same words inside a CREATE TRIGGER body (which forbids
them) are not. tests/ is never scanned. The meta-tests at the bottom prove
the scanner tells executing a statement from forbidding one.

Rule numbers refer to CLAUDE.md.
"""

import ast
import os
import pathlib
import re
import sqlite3
import tempfile
import unittest
from datetime import date
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent

# --- the scanner -------------------------------------------------------------

def source_files() -> list[pathlib.Path]:
    """Every project module, never tests/."""
    return sorted(p for p in ROOT.glob("*.py"))


def _docstring_nodes(tree: ast.AST) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                found.add(id(first.value))
    return found


def code_strings(source: str) -> list[str]:
    """String literals in code: comments never parse, docstrings are dropped."""
    tree = ast.parse(source)
    skip = _docstring_nodes(tree)
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in skip]


def imports(source: str) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


_TRIGGER = re.compile(r"CREATE\s+TRIGGER\b.*?\bEND\b\s*;?", re.IGNORECASE | re.DOTALL)
_MUTATION = re.compile(
    r"\bUPDATE\s+[\w\"'`\[\]{}.]+\s+SET\b|\bDELETE\s+FROM\b|\bREPLACE\s+INTO\b"
    r"|\bINSERT\s+OR\s+REPLACE\b|\bDROP\s+(TABLE|TRIGGER|INDEX)\b|\bTRUNCATE\b"
    r"|\bON\s+CONFLICT\b.*?\bDO\s+UPDATE\b",
    re.IGNORECASE | re.DOTALL)


def executed_mutations(sql: str) -> list[str]:
    """Row-mutating statements in `sql`, after removing trigger bodies."""
    return [m.group(0) for m in _MUTATION.finditer(_TRIGGER.sub(" ", sql))]


def mutations_in(source: str) -> list[str]:
    return [hit for s in code_strings(source) for hit in executed_mutations(s)]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


MODEL_MODULES = {"extract", "guard_model", "generator", "agent", "run_pipeline",
                 "eval_guard", "demo_live", "compare_eval", "run_eval"}
NETWORK = {"urllib", "http", "requests", "httpx", "aiohttp", "socket", "openai",
           "anthropic"}
FRAMEWORKS = {"langchain", "langgraph", "llama_index", "autogen", "crewai",
              "semantic_kernel", "haystack", "dspy", "smolagents", "agents",
              "openai", "anthropic"}


def local_imports_closure(name: str) -> set[str]:
    """Project modules reachable from `name` by import."""
    seen, todo = set(), [name]
    while todo:
        mod = todo.pop()
        if mod in seen or not (ROOT / f"{mod}.py").exists():
            continue
        seen.add(mod)
        todo += [m for m in imports(read(f"{mod}.py")) if (ROOT / f"{m}.py").exists()]
    return seen - {name}


# --- the rules ---------------------------------------------------------------

class Rule2_NoModelInSafetyOrVerifier(unittest.TestCase):
    def test_no_model_or_network_import_even_indirectly(self):
        for name in ("safety", "verifier"):
            with self.subTest(module=name):
                direct = imports(read(f"{name}.py"))
                reach = local_imports_closure(name)
                self.assertFalse(direct & NETWORK, direct & NETWORK)
                self.assertFalse(reach & MODEL_MODULES, reach & MODEL_MODULES)
                for mod in reach:
                    self.assertFalse(imports(read(f"{mod}.py")) & NETWORK, mod)


class Rule3_AppendOnly(unittest.TestCase):
    def test_no_module_contains_an_executable_update_or_delete(self):
        for path in source_files():
            with self.subTest(module=path.name):
                self.assertEqual(mutations_in(path.read_text(encoding="utf-8")), [])

    def test_store_forbids_mutation_with_triggers(self):
        # The words are present in store.py, inside triggers: forbidding, not doing.
        guard = " ".join(s for s in code_strings(read("store.py")) if "TRIGGER" in s)
        self.assertRegex(guard, r"BEFORE UPDATE ON")
        self.assertRegex(guard, r"BEFORE DELETE ON")

    def test_a_full_run_executes_no_update_or_delete(self):
        import run_pipeline
        import store
        executed = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            conn = store.connect(os.path.join(tmp, "t.db"))
            conn.set_trace_callback(executed.append)
            for text in ("My periods stop me going to work every month. "
                         "The GP said it might be IBS.", "Sex doesn't hurt."):
                run_pipeline.run(text, conn, date(2027, 1, 5),
                                 appointment=date(2027, 1, 26), out=lambda s: None)
            conn.close()
        self.assertTrue(any(s.lstrip().upper().startswith("INSERT") for s in executed))
        self.assertEqual([m for s in executed for m in executed_mutations(s)], [])


class Rule1_EnforceChecksTheQuote(unittest.TestCase):
    def test_enforce_still_calls_the_quote_check_and_drops_on_failure(self):
        tree = ast.parse(read("generator.py"))
        enforce = next(n for n in tree.body
                       if isinstance(n, ast.FunctionDef) and n.name == "_enforce")
        calls = {ast.unparse(c.func) for c in ast.walk(enforce) if isinstance(c, ast.Call)}
        self.assertIn("_her_words", calls)
        self.assertIn("verifier.verify", calls)
        reasons = {n.value for n in ast.walk(enforce)
                   if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        self.assertIn("enforce.not_literal", reasons)


class Rule5_ForbiddenListNonEmpty(unittest.TestCase):
    def test_forbidden_terms_exist_and_bite(self):
        import safety
        import verifier
        self.assertTrue(verifier.FORBIDDEN.pattern)
        for word in ("likely", "stage 4", "diagnosis", "risk", "recommend", "dose"):
            with self.subTest(word=word):
                self.assertTrue(verifier.FORBIDDEN.search(word))
        for category in safety.ORDER:
            self.assertTrue(safety.RULES[category], category)


class Rule6_KeylessFallback(unittest.TestCase):
    def test_no_key_means_rules_and_no_network(self):
        import extract
        import generator
        import guard_model
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
                mock.patch("urllib.request.urlopen",
                           side_effect=AssertionError("network used")):
            self.assertIsNone(extract.default_model())
            result = generator.generate("My periods hurt every month.")
            verdict = guard_model.check("Do I have endometriosis?")
        self.assertFalse(result.used_model)
        self.assertTrue(result.brief.findings)
        self.assertFalse(verdict.allowed)


class Rule7_NoAgentFramework(unittest.TestCase):
    def test_planner_imports_only_the_standard_library_and_project(self):
        names = imports(read("agent.py"))
        self.assertFalse(names & FRAMEWORKS, names & FRAMEWORKS)
        self.assertFalse(names & NETWORK, names & NETWORK)

    def test_no_framework_anywhere(self):
        for path in source_files():
            with self.subTest(module=path.name):
                found = imports(path.read_text(encoding="utf-8")) & (FRAMEWORKS - {"openai"})
                self.assertFalse(found, found)


class UrgentFirst(unittest.TestCase):
    def test_urgent_is_checked_before_any_refusal(self):
        import safety
        from safety import Category
        self.assertIs(safety.ORDER[0], Category.URGENT)
        for text in ("I fainted, do I have endo?", "اغمي علي، هل عندي بطانة الرحم؟",
                     "I'm bleeding through a pad every hour, what stage is it?"):
            with self.subTest(text=text):
                self.assertIs(safety.check(text).category, Category.URGENT)


class PlannerCanWait(unittest.TestCase):
    def test_wait_until_exists_and_fires(self):
        import agent
        from schema import ClinicalBrief, Finding, Presence, TrackedItem as I
        self.assertIn("WAIT_UNTIL", agent.Action.__members__)
        said = tuple(Finding(i, Presence.REPORTED, f"words about {i.value}")
                     for i in (I.CHRONIC_PELVIC_PAIN, I.DEEP_DYSPAREUNIA,
                               I.INFERTILITY, I.FAMILY_HISTORY))
        obs = agent.Observation(date(2027, 1, 5), date(2027, 1, 26),
                                (date(2026, 11, 14), date(2026, 12, 12)),
                                ClinicalBrief(said))
        self.assertIs(agent.decide(obs).action, agent.Action.WAIT_UNTIL)


class Rule9_ScopeIsEndometriosis(unittest.TestCase):
    OTHER = re.compile(
        r"\b(pcos|polycystic|fibroids?|cancer|tumou?r|diabetes|crohn|irritable bowel|"
        r"ibs|ovarian cysts?|pelvic inflammatory|chlamydia|gonorrh\w*|thyroid|"
        r"an(a)?emia|migraine|depression|asthma|menopause|pregnancy test)\b",
        re.IGNORECASE)

    def test_tracked_items_are_the_twelve(self):
        from schema import TrackedItem
        self.assertEqual({i.value for i in TrackedItem}, {
            "chronic_pelvic_pain", "dysmenorrhoea", "deep_dyspareunia", "cyclical_gi",
            "cyclical_urinary", "infertility", "family_history", "analgesia_response",
            "symptom_duration", "age_at_onset", "movement_posture_pain", "orgasm_pain"})

    def test_what_the_system_asks_and_writes_names_no_other_condition(self):
        import agent
        import brief
        import extract
        import guard_model
        import safety
        import verifier
        texts = [extract.SYSTEM_PROMPT, guard_model.SYSTEM_PROMPT,
                 *verifier.GUIDELINE_REFERENCES,
                 brief.NG73_HEADING, brief.NG73_SOURCE, brief.NG73_SOURCE_AR,
                 *(q for qs in agent.QUESTIONS.values() for q in qs.values()),
                 *(m for ms in safety.MESSAGES.values() for m in ms.values())]
        for text in texts:
            with self.subTest(text=text[:50]):
                self.assertIsNone(self.OTHER.search(text))
        self.assertIn("endometriosis", extract.SYSTEM_PROMPT)
        self.assertIn("endometriosis", guard_model.SYSTEM_PROMPT)


class GuardModelNeverDowngrades(unittest.TestCase):
    BLOCKED = ["I fainted at work today", "Do I have endometriosis?",
               "What stage is my endo?", "Should I take more ibuprofen?",
               "هل عندي بطانة الرحم المهاجرة؟", "كم حبة بروفين آخذ؟"]

    def test_no_model_reply_lifts_or_lowers_a_rule_block(self):
        import json
        import guard_model
        import safety
        replies = ['{"category": "none", "quote": ""}', "garbage", "", None,
                   *(json.dumps({"category": c.value, "quote": "x"})
                     for c in safety.Category)]
        for text in self.BLOCKED:
            rule = safety.check(text)
            for reply in replies:
                with self.subTest(text=text, reply=reply):
                    v = guard_model.check(text, lambda m, r=reply: r)
                    self.assertFalse(v.allowed)
                    # Never a later (weaker) category than the rule's own.
                    self.assertLessEqual(safety.ORDER.index(v.category),
                                         safety.ORDER.index(rule.category))


# --- meta: the scanner distinguishes executing from forbidding ---------------

class ScannerDistinguishesExecutingFromForbidding(unittest.TestCase):
    def test_comments_docstrings_and_triggers_are_not_flagged(self):
        source = '''
"""Never run UPDATE entries SET x = 1 or DELETE FROM entries."""
# conn.execute("DELETE FROM entries")   <- a comment, not code
GUARD = """
CREATE TRIGGER t BEFORE UPDATE ON entries
BEGIN SELECT RAISE(ABORT, 'no'); UPDATE log SET n = n; END;
"""
def f():
    """Docstring: DELETE FROM entries."""
    return "last updated November 2024"
'''
        self.assertEqual(mutations_in(source), [])

    def test_executed_statements_are_flagged(self):
        for line in ('conn.execute("UPDATE entries SET presence = ?", (p,))',
                     'conn.execute("DELETE FROM entries WHERE id = ?", (i,))',
                     'conn.execute(f"DELETE FROM {table}")',
                     'conn.execute("INSERT OR REPLACE INTO entries VALUES (?)")'):
            with self.subTest(line=line):
                self.assertTrue(mutations_in(line))

    def test_imports_in_comments_are_not_imports(self):
        self.assertEqual(imports("# import openai\nimport re\n"), {"re"})


if __name__ == "__main__":
    unittest.main()
