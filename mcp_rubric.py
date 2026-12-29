"""MCP server for the rubric: the NG73 criteria, queryable, all read-only.

    python mcp_rubric.py                     NICE NG73 (built from schema.py)
    python mcp_rubric.py --rubric-file F     any rubric in the same JSON shape

The rubric is DATA. Swapping NG73 for another guideline (a UAE national
guideline, say) means pointing --rubric-file at a new JSON file: no code
changes, and nothing in the planner is touched.

Rubric shape:
    {"id", "guideline", "published", "last_updated",
     "criteria": [{"id", "label", "recommendation", "counted"}],
     "counted_recommendation", "note"}

There is deliberately no tool that scores, ranks or judges a record
against the criteria (CLAUDE.md rule 5). The brief's own NG73 count is
already a count of what she said, not an assessment.
"""

from __future__ import annotations

import argparse
import json

import mcp_base
from mcp_base import Server
from schema import NICE, NICE_FAMILY, TrackedItem

RECOMMENDATION = {NICE: "1.3.1", NICE_FAMILY: "1.3.2"}


def ng73() -> dict:
    """NICE NG73, from the same labels the brief prints."""
    return {
        "id": "nice-ng73",
        "guideline": "NICE guideline NG73, Endometriosis: diagnosis and management",
        "published": "2017-09",
        "last_updated": "2024-11",
        "criteria": [{"id": i.value, "label": i.label,
                      "recommendation": RECOMMENDATION[i.source],
                      "counted": i.source == NICE}
                     for i in TrackedItem if i.source in RECOMMENDATION],
        "counted_recommendation": "1.3.1",
        "note": "Criteria for suspecting endometriosis. Recording which of "
                "these she reports is a count of what she said, not an assessment.",
    }


def load(path: str | None) -> dict:
    if path is None:
        return ng73()
    with open(path, encoding="utf-8") as fh:
        rubric = json.load(fh)
    for key in ("id", "guideline", "criteria"):
        if key not in rubric:
            raise ValueError(f"rubric file {path} has no {key!r}")
    return rubric


RUBRIC = ng73()
server = Server("amanah-rubric", "1.0",
                "The clinical criteria the brief is organised by. Read-only. "
                "No tool scores or judges a record.")


@server.tool("rubric_info", "Which guideline this is, and its dates.", read_only=True)
def rubric_info() -> dict:
    return {k: RUBRIC.get(k) for k in ("id", "guideline", "published",
                                       "last_updated", "counted_recommendation", "note")}


@server.tool("list_criteria", "Every criterion, or those of one recommendation.",
             read_only=True,
             properties={"recommendation": {"type": "string",
                                            "description": "e.g. 1.3.1 or 1.3.2"}})
def list_criteria(recommendation: str | None = None) -> dict:
    return {"criteria": [c for c in RUBRIC["criteria"]
                         if recommendation is None or c["recommendation"] == recommendation]}


@server.tool("get_criterion", "One criterion by its id.", read_only=True,
             properties={"id": {"type": "string", "minLength": 1}}, required=["id"])
def get_criterion(id: str) -> dict:
    for c in RUBRIC["criteria"]:
        if c["id"] == id:
            return c
    raise KeyError(f"no criterion {id!r} in {RUBRIC['id']}")


@server.tool("find_criteria", "Criteria whose label contains the text.",
             read_only=True,
             properties={"text": {"type": "string", "minLength": 1}}, required=["text"])
def find_criteria(text: str) -> dict:
    needle = text.casefold()
    return {"criteria": [c for c in RUBRIC["criteria"] if needle in c["label"].casefold()]}


def main(argv: list[str] | None = None) -> None:
    global RUBRIC
    parser = argparse.ArgumentParser(description="MCP server for the rubric")
    parser.add_argument("--rubric-file", help="a rubric JSON file (default: NICE NG73)")
    args = parser.parse_args(argv)
    mcp_base.setup_logging()
    RUBRIC = load(args.rubric_file)
    server.serve()


if __name__ == "__main__":
    main()
