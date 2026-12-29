"""An MCP client that starts both servers and reads her record.

    python mcp_demo.py [transcript]        (default: mcp_demo_output.txt)

Each server runs as a real subprocess and is spoken to over stdio, as any
MCP host would. Every JSON-RPC line sent (-->) and received (<--) is
written to the transcript exactly as it crossed the pipe, followed by the
server's own log of the calls. The record is a fresh temporary database;
no API key is used.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
lines: list[str] = []


def say(text: str = "") -> None:
    print(text)
    lines.append(text)


class Client:
    def __init__(self, title: str, *args: str):
        env = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
        env["PYTHONIOENCODING"] = "utf-8"
        self.title = title
        self.proc = subprocess.Popen([sys.executable, *args], cwd=HERE, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, encoding="utf-8")
        self.next_id = 0

    def send(self, method: str, params: dict | None = None, notify: bool = False):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notify:
            self.next_id += 1
            message["id"] = self.next_id
        line = json.dumps(message, ensure_ascii=False)
        say(f"--> {line}")
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        if notify:
            return None
        reply = self.proc.stdout.readline()
        say(f"<-- {reply.rstrip()}")
        return json.loads(reply)

    def call(self, tool: str, **arguments):
        return self.send("tools/call", {"name": tool, "arguments": arguments})

    def start(self) -> dict:
        reply = self.send("initialize", {"protocolVersion": "2025-06-18",
                                         "capabilities": {},
                                         "clientInfo": {"name": "amanah-demo-client",
                                                        "version": "1.0"}})
        self.send("notifications/initialized", notify=True)
        return reply

    def close(self) -> str:
        self.proc.stdin.close()
        self.proc.wait(timeout=10)
        return self.proc.stderr.read()


def section(title: str) -> None:
    say()
    say("#" * 78)
    say(f"# {title}")
    say("#" * 78)


def note(text: str) -> None:
    say(f"   # {text}")


def demo_record(db: str) -> str:
    section("mcp_record.py: her record")
    c = Client("record", "mcp_record.py", "--db", db)
    info = c.start()
    note(f"server started: {info['result']['serverInfo']}")
    tools = c.send("tools/list")["result"]["tools"]
    note("tools: " + ", ".join(f"{t['name']} ({'read-only' if t['annotations']['readOnlyHint'] else 'append'})"
                               for t in tools))

    say()
    note("a clinic system imports her history, with her consent")
    c.call("append_period_start", requested_by="clinic.import_with_consent", date="2026-11-14")
    c.call("append_period_start", requested_by="clinic.import_with_consent", date="2026-12-12")
    c.call("append_encounter", requested_by="clinic.import_with_consent", date="2026-06-01",
           clinician="GP (Dr A)", raised="painful periods",
           outcome="told period pain is normal", examined=False, imaging=False, referred=False)

    say()
    note("her narrative, plus findings the client proposes: one real, one with a")
    note("quote she never wrote, one naming an untracked item")
    narrative = ("My periods stop me going to work every month. Sex hurts deep inside, "
                 "especially before my period. The GP said it might be IBS.")
    r = c.call("append_narrative", requested_by="clinic.import_with_consent",
               narrative=narrative, on="2027-01-05", candidates=[
                   {"item": "family_history", "presence": "reported",
                    "quote": "My periods stop me going to work every month"},
                   {"item": "dysmenorrhoea", "presence": "reported",
                    "quote": "I faint from the pain every single day"},
                   {"item": "stage", "presence": "reported",
                    "quote": "Sex hurts deep inside"}])
    for d in r["result"]["structuredContent"]["dropped"]:
        note(f"DROPPED {d['reason']:<22} {d['item']!s:<16} from_client={d['from_client']}")

    say()
    note("the client reads the record back: all read-only")
    found = c.call("read_findings", requested_by="clinic.read_with_consent")
    for f in found["result"]["structuredContent"]["findings"]:
        note(f"{f['item']:<18} {f['presence']:<9} [{f['cycle_relation']}] “{f['quote']}”")
    c.call("read_encounters", requested_by="clinic.read_with_consent")
    c.call("read_cycles", requested_by="ask.now")
    brief = c.call("read_brief", requested_by="clinic.read_with_consent", as_of="2027-01-05")
    say()
    note("read_brief, as text:")
    for line in brief["result"]["structuredContent"]["brief"].splitlines():
        note("  " + line)

    say()
    note("refused before any tool runs:")
    c.call("read_findings")                                     # no requested_by
    c.call("append_encounter", requested_by="clinic.import_with_consent",
           clinician="GP", date="05/01/2027")                     # wrong date type
    c.call("append_period_start", requested_by="clinic.import_with_consent",
           date="2027-01-01", supersedes=1)                       # unknown field
    c.send("tools/call", {"name": "update_finding",               # no such tool exists
                          "arguments": {"requested_by": "x.y", "id": 1}})
    return c.close()


def demo_rubric() -> str:
    section("mcp_rubric.py: the NG73 criteria")
    c = Client("rubric", "mcp_rubric.py")
    info = c.start()
    note(f"server started: {info['result']['serverInfo']}")
    c.send("tools/list")
    c.call("rubric_info", requested_by="ask.now")
    six = c.call("list_criteria", requested_by="ask.now", recommendation="1.3.1")
    note(f"1.3.1 criteria: {len(six['result']['structuredContent']['criteria'])}")
    c.call("get_criterion", requested_by="ask.now", id="family_history")
    c.call("find_criteria", requested_by="ask.now", text="sex")
    c.call("get_criterion", requested_by="ask.now", id="stage_4")  # not a criterion
    return c.close()


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "mcp_demo_output.txt")
    say("Amanah Health: MCP demo transcript")
    say("Two MCP servers over stdio (JSON-RPC 2.0, protocol 2025-06-18), a client")
    say("reading her record. --> sent by the client, <-- received from the server.")
    say("No OPENAI_API_KEY in the servers' environment.")
    with tempfile.TemporaryDirectory() as tmp:
        record_log = demo_record(os.path.join(tmp, "record.db"))
    rubric_log = demo_rubric()
    for title, log in (("mcp_record.py server log (stderr)", record_log),
                       ("mcp_rubric.py server log (stderr)", rubric_log)):
        section(title)
        for line in log.splitlines():
            say(line)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
