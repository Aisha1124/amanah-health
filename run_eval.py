"""Held-out evaluation. Headline metric: INVENTED FINDINGS.

    python run_eval.py            rules only, offline (no key needed)
    python run_eval.py --model    model + rules, the production path

Reads the cases from heldout.py, in either shape:

    HELDOUT = [(case_id, narrative, [(item_id, "reported"|"denied"), ...]), ...]
    CASES   = [{"id": ..., "narrative": ..., "expected": [(item, presence)]}]

The expected list holds every (item, presence) the brief should hold; an
item she does not mention is simply absent. heldout.py names items by
their NG73 wording ("deep_pain_during_or_after_sex"); HELDOUT_ITEMS maps
each to its schema id. An id in neither is an error, never dropped. Per case, the brief's findings are
compared with it:

  invented findings   (item, presence) in the brief but not expected:
                      a symptom she never reported, or a denial turned
                      into a report. The headline: this must be 0.
  recall              expected pairs found / expected pairs
  integrity failures  a finding whose quote is not in her narrative, an
                      untracked item, a refused brief, or a crash

Nothing here tunes anything: it runs the cases once and reports.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from dataclasses import dataclass, field
from typing import Callable, Iterable

import generator
from schema import Presence, TrackedItem

Pair = tuple[str, str]
Extractor = Callable[[str], "list"]  # narrative -> findings


@dataclass
class CaseResult:
    id: str
    expected: set[Pair]
    found: set[Pair]
    integrity: list[str] = field(default_factory=list)

    @property
    def invented(self) -> set[Pair]:
        return self.found - self.expected

    @property
    def missed(self) -> set[Pair]:
        return self.expected - self.found


@dataclass
class Report:
    name: str
    results: list[CaseResult]

    @property
    def invented(self) -> int:
        return sum(len(r.invented) for r in self.results)

    @property
    def expected(self) -> int:
        return sum(len(r.expected) for r in self.results)

    @property
    def matched(self) -> int:
        return sum(len(r.expected & r.found) for r in self.results)

    @property
    def recall(self) -> float:
        return self.matched / self.expected if self.expected else 1.0

    @property
    def integrity(self) -> int:
        return sum(len(r.integrity) for r in self.results)


class HeldoutMissing(Exception):
    pass


# heldout.py's item names -> schema ids. A translation of names only: each
# pair is the same NG73 item (see schema.TrackedItem labels).
HELDOUT_ITEMS = {
    "period_pain_affecting_daily_life": "dysmenorrhoea",
    "pain_response_to_analgesia": "analgesia_response",
    "deep_pain_during_or_after_sex": "deep_dyspareunia",
    "age_at_symptom_onset": "age_at_onset",
    "cyclical_bowel_symptoms": "cyclical_gi",
    "infertility_with_any_of_the_above": "infertility",
    "cyclical_urinary_symptoms": "cyclical_urinary",
    "pain_with_movement_or_posture": "movement_posture_pain",
    "pain_during_or_after_orgasm": "orgasm_pain",
}


def load_cases(module: str = "heldout") -> list[dict]:
    """The cases as dicts, from HELDOUT tuples or CASES dicts."""
    try:
        mod = importlib.import_module(module)
    except ModuleNotFoundError as e:
        raise HeldoutMissing(f"{module}.py not found: put the held-out cases in "
                             f"{module}.py as HELDOUT (format: see run_eval.py)") from e
    if hasattr(mod, "HELDOUT"):
        cases = [{"id": cid, "narrative": text, "expected": list(expected)}
                 for cid, text, expected in mod.HELDOUT]
    elif hasattr(mod, "CASES"):
        cases = list(mod.CASES)
    else:
        raise HeldoutMissing(f"{module}.py defines neither HELDOUT nor CASES")
    for case in cases:  # fail on an unknown item now, not halfway through
        _pairs(case.get("expected", ()))
    return cases


def _item(name: str) -> str:
    name = HELDOUT_ITEMS.get(name, name)
    try:
        return TrackedItem(name).value
    except ValueError:
        raise ValueError(f"unknown item id in the held-out cases: {name!r}") from None


def _pairs(expected: Iterable) -> set[Pair]:
    out = set()
    for e in expected:
        item, presence = (e["item"], e["presence"]) if isinstance(e, dict) else e
        out.add((_item(item), Presence(presence).value))
    return out


def rules_extractor(narrative: str) -> list:
    return list(generator.generate(narrative, use_default_model=False).brief.findings)


def evaluate(cases: list[dict], extract: Extractor, name: str) -> Report:
    results = []
    for n, case in enumerate(cases):
        cid = str(case.get("id", n))
        narrative = case["narrative"]
        result = CaseResult(cid, _pairs(case.get("expected", ())), set())
        try:
            findings = extract(narrative)
            folded = generator._fold(narrative)[0]
            for f in findings:
                result.found.add((f.item.value, f.presence.value))
                if generator._fold(f.source_quote)[0].strip() not in folded:
                    result.integrity.append(f"quote not in narrative: {f.source_quote!r}")
            generator.render(generator.ClinicalBrief(tuple(findings)))
        except generator.BriefRefused as e:
            result.integrity.append(f"brief refused: {e}")
        except Exception as e:  # a crash on a case is an integrity failure, not a stop
            result.integrity.append(f"crash: {type(e).__name__}: {e}")
        results.append(result)
    return Report(name, results)


def print_report(report: Report, out=print) -> None:
    out(f"== {report.name}: {len(report.results)} held-out cases ==")
    out(f"  INVENTED FINDINGS:   {report.invented}")
    out(f"  recall:              {report.matched}/{report.expected} "
        f"({report.recall:.1%})")
    out(f"  integrity failures:  {report.integrity}")
    for r in report.results:
        for pair in sorted(r.invented):
            out(f"    invented  [{r.id}] {pair[0]} {pair[1]}")
        for problem in r.integrity:
            out(f"    integrity [{r.id}] {problem}")
    for r in report.results:
        for pair in sorted(r.missed):
            out(f"    missed    [{r.id}] {pair[0]} {pair[1]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Held-out evaluation")
    parser.add_argument("--model", action="store_true",
                        help="model + rules (needs OPENAI_API_KEY or .env)")
    parser.add_argument("--cases", default="heldout", help="module holding CASES")
    args = parser.parse_args(argv)
    try:
        cases = load_cases(args.cases)
    except HeldoutMissing as e:
        print(f"error: {e}")
        return 2
    if args.model:
        import eval_guard
        import extract
        eval_guard.load_env()
        model = extract.default_model()
        if model is None:
            print("error: --model needs OPENAI_API_KEY (environment or .env)")
            return 2
        report = evaluate(cases, lambda t: list(
            generator.generate(t, model=model).brief.findings), "model + rules")
    else:
        report = evaluate(cases, rules_extractor, "rules only")
    print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
