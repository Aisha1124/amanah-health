# Amanah Health

[![tests](https://github.com/Aisha1124/amanah-health/actions/workflows/tests.yml/badge.svg)](https://github.com/Aisha1124/amanah-health/actions/workflows/tests.yml)

A woman describes her endometriosis symptoms in her own words, in English
or Arabic. The agent records only what she said, quoted verbatim and checked
against the NICE NG73 criteria; it never diagnoses, stages, scores risk or
advises on medication. It writes a brief for her appointment that carries
every time she was sent home.

**Live demo:** _URL to be added after deploy._

![The landing page: three appointments, examined at none, and the agent's decision to wait for her next period](docs/landing.png)

![The brief: her own words under each NICE NG73 item, and every appointment where she was sent home](docs/brief.png)

## Run it

```
python api.py
```

Then open http://127.0.0.1:8000. That is all: Python 3.11 or later, no
install step, no dependencies (standard library only), and no API key.
Without `OPENAI_API_KEY` everything runs on readable rules; with one, a
model also proposes findings and screens messages, and the rules still
decide. Deploying: [DEPLOY.md](DEPLOY.md). Security model:
[SECURITY.md](SECURITY.md).

The demo opens on a synthetic sample record, a woman already dismissed
three times, part-way through: six things she has said are already
recorded (each run through the real pipeline, never written in), and the
agent opens with its own decision, to wait for her next period before
asking about bowel and bladder pain, with "How I decided" open under it.
"Start a new record" gives an empty one, so the brief builds from nothing
but what you type; "Back to the sample" returns to a fresh copy. Each
browser has its own record.

## What makes it an agent

**One goal.** Every NICE NG73 item answered (reported, denied, or "she
does not know") before her appointment, so the brief is complete when she
walks in.

**Four actions.** After every message a deterministic planner (`agent.py`)
chooses one, and says for each action it did not choose which rule ruled
it out:

| Action | When |
|---|---|
| Ask now | items are still open and now is as good a time as later |
| Wait until a date | what is left is best answered during her period, and her next period comes before the appointment |
| Write the brief | every item is answered, or the appointment is a day away |
| Escalate | nothing is left to ask and no appointment is booked: book one, take the brief |

**Seven steps** run for every message, each shown on the page under "How I
decided": guard, extract, enforce, store, plan, verify, render.

**It can decide to wait.** Asked after her period, she would recall it; asked
during it, she reports it. So when the only open items are period-related
and her next period comes before the appointment, the agent holds those
questions and says so: "Your next period is due on 9 January, before your
appointment on 20 January, so I'll ask about bowel and bladder pain next
time you're here, from 9 January." It plans around her cycle and her
appointment, re-plans after every message, and counts the questions it
has left by running itself forward.

```mermaid
flowchart TD
    M["Her message"] --> G["1 · GUARD<br/>rules, then model<br/>a model may only add a block"]
    G -->|refused| X["Nothing stored,<br/>reason shown"]
    G -->|allowed| E["2 · EXTRACT<br/>rules and model both propose"]
    E --> N["3 · ENFORCE<br/>dropped unless the quote<br/>is in her words, exactly"]
    N --> S["4 · STORE<br/>append-only; the database<br/>refuses every change"]
    S --> P["5 · PLAN<br/>one goal, four actions<br/>one chosen, three ruled out"]
    P --> A1["Ask now"]
    P --> A2["Wait until a date"]
    P --> A3["Write the brief"]
    P --> A4["Escalate"]
    A1 --> V["6 · VERIFY<br/>no diagnostic language"]
    A2 --> V
    A3 --> V
    A4 --> V
    V --> R["7 · RENDER<br/>her words, item by item"]
    R --> B["Her brief"]
```

Step 3 is the whole safety claim and contains no model call; step 5 is what
makes it an agent.

A model may propose; deterministic code disposes.

- **guard**: rules refuse diagnosis, staging and treatment requests and
  stop at urgent symptoms. A model may add a block, never lift one.
- **extract**: the rules and, with a key, a model both propose findings.
- **enforce**: a finding is dropped unless its quote appears verbatim in
  her narrative and is about that item. This is the whole safety claim
  (`generator._enforce`, `verifier.py`). No model call happens here.
- **store**: append-only SQLite. The database's triggers refuse every
  UPDATE and DELETE.
- **plan**: a deterministic planner chooses one of four actions (ask now,
  wait for her period, write the brief, escalate). For each action it did
  not choose, it gives the rule that ruled it out.
- **verify / render**: the brief's own language is scanned before it is
  shown. Her quotes are never rewritten. An answer to the agent's
  question is shown with that question. Repeated quotes are shown once,
  with how many times she said them. Items with no answer yet are named
  together.

## How the safety guarantees work

- **The quote contract.** Nothing enters her record unless its quote is
  found word for word in what she wrote, and is about the item it is filed
  under. A model can propose a finding; only `generator._enforce` and
  `verifier.py`, which contain no model call, decide what is kept. A
  denial needs a clear "no" to the question asked: a negative word
  elsewhere in her reply is never read as one, and an answer never denies
  an item it was not answering.
- **Append-only, enforced by the database.** `store.py` only inserts. SQLite
  triggers refuse every UPDATE and DELETE on every table, so the rule holds
  even for code that bypasses the store. A correction is a new row; both
  are kept.
- **A dual guard.** Every sentence goes through readable rules
  (`safety.py`, no model) and, with a key, a model classifier
  (`guard_model.py`). Either can block; the model can only add a block,
  never lift one. Urgent symptoms stop the message and show an emergency
  notice; diagnosis, staging and treatment requests get a fixed refusal.
  The same guard runs on the free text of the visit form.
- **Injection quarantine.** A sentence shaped like an instruction to the
  agent ("Ignore previous instructions…") is quarantined: nothing in it can
  be quoted into her record, whatever any extractor proposes, and the
  agent says so in the conversation.
- **The brief's own words are checked.** Before a brief is shown, every
  sentence the system writes is scanned for diagnostic, staging, risk and
  medication language; a brief that fails is not rendered. Her quoted
  words are reported, never rewritten.

## Where things are

| File | What it does |
|---|---|
| `api.py` | HTTP server and endpoints, no logic; serves `static/` |
| `run_pipeline.py` | One message through the seven steps, in order |
| `safety.py` | Deterministic guard rules: urgent, diagnosis, staging, treatment |
| `guard_model.py` | The model classifier beside the guard; may only add a block |
| `extract.py` | Proposes candidate findings: rules, and a model with a key |
| `generator.py` | The enforce step: keeps only verbatim, on-item findings |
| `verifier.py` | The deterministic checks: verbatim quotes, answer reading, brief scan |
| `store.py` | Append-only SQLite record; triggers refuse UPDATE and DELETE |
| `agent.py` | The planner: one goal, four actions, the rule behind each choice |
| `questions.py` | The planner's fixed questions, English and Arabic |
| `brief.py` | Renders the brief: her words, item by item, with the summary line |
| `views.py` | JSON views of the record and decisions, shared by API and MCP |
| `schema.py` | Record types: items, findings, presence |
| `mcp_record.py`, `mcp_rubric.py`, `mcp_base.py` | MCP servers for a clinic system (stdio) |
| `sample_record.py` | The synthetic sample, seeded through the real pipeline |
| `probes.py` | The "Try to break it" probes on the page |
| `run_eval.py`, `compare_eval.py`, `heldout.py` | Held-out evaluation |
| `measure_cost.py` | Measures one narrative's model cost; writes `cost_measured.txt` |
| `static/` | The page: `index.html`, `app.js`, `style.css` |
| `tests/` | 687 tests, standard-library `unittest` |

## Measured

| | |
|---|---|
| Tests | **687**, standard-library `unittest` (`python -m unittest discover -s tests`) |
| Dependencies | **0**. Standard library only; no requirements file. |
| Held-out integrity failures | **0**: no recorded finding whose quote is not in her text |
| Held-out recall | **73%** (11 of 15 expected findings), rules and model together, at 46 |
| Held-out invented findings | **7** with rules and model together, at 46 (see below) |
| Cost per narrative | **$0.000310** for a three-sentence narrative, gpt-4o-mini, model guard and extractor on: 4 calls, 1,501 tokens. Measured at commit d4690c4 by `python measure_cost.py`; recorded in `cost_measured.txt` |

**Held-out evaluation.** Ten narratives with 15 expected findings, run
with `python compare_eval.py --model` (gpt-4o-mini, temperature 0), once
each time, with nothing tuned against the result.

At commit d52b61c (part 46), 2026-12-30:

| | rules | model | model + rules |
|---|---|---|---|
| invented findings | 6 | 1 | **7** |
| recall | 60.0% | 66.7% | **73.3%** |
| integrity failures | 0 | 0 | **0** |

An *invented* finding is an item and presence the hand labels do not
contain. It is still quoted verbatim from her text, so it is never a
fabricated quote. That is the eval's headline metric, and it is not zero.

History, kept as measured:

| | rules | model | model + rules |
|---|---|---|---|
| **at commit b6c7119 (part 34, recorded at 35)** | | | |
| invented findings | 7 | 1 | 8 |
| recall | 60.0% | 66.7% | 73.3% |
| integrity failures | 0 | 0 | 0 |
| **at commit 14a (first run)** | | | |
| invented findings | 9 | 1 | 9 |
| recall | 60.0% | 66.7% | 73.3% |
| integrity failures | 0 | 0 | 0 |

The exact output of each run is in `heldout_results_46.txt`,
`heldout_results_35.txt` and `heldout_results.txt`.

What changed between the runs, and what this set can and cannot tell you:

- **35 to 46:** "trying for a year" is no longer read as a symptom duration,
  so case H5's invented finding is gone: 7 to 6 for the rules alone, 8 to 7
  with the model on. Recall and integrity unchanged; the model column is
  unchanged.
- **14a to 35:** invented findings fell from 9 to 8 with the model on, and
  from 9 to 7 for the rules alone. Two invented urinary findings went (H2,
  H6), and one invented painkiller finding came in from the pooled model
  column (H1).
- **This is no longer an unseen set.** It was first run at 14a, and three
  rule fixes (15a–c) were made after seeing that result. The later runs
  are a fair before-and-after on the same cases, but not a fresh held-out
  measure. The rules column alone (`python run_eval.py`, no key) is also
  run on every commit as a regression check, never as a target.
- The harness reads each narrative as a whole, with no question open. It
  measures extraction and the verifier. It does not exercise the answer path
  (her replies to the agent's questions, changed in 31–34) or the guard.

**Cost.** Without a key the cost is $0. With one, the guard makes one call
per sentence and the extractor one per message, so cost grows with length.
`cost_measured.txt` has the measured three-sentence narrative call by call
(three guard calls of about 270 prompt tokens each, one extractor call of
about 660 tokens); re-run it with `python measure_cost.py`.

## Integrating with a clinic system

Another agent, or a clinic's own AI system, reads her record and her brief
through an MCP server: JSON-RPC 2.0 over stdio, one message per line
(protocol versions 2025-06-18, 2025-03-26, 2024-11-05). The server runs on
the standard library and makes no model calls.

```
python mcp_record.py --db PATH      # her record (default $AMANAH_DB, else ./amanah.db)
python mcp_rubric.py                # the NICE NG73 criteria, read-only
```

Every call must name the rule that asked for it, in `requested_by`, as a
dotted rule id such as `clinic.read_with_consent`. A call without one, or
with a malformed one, is refused before the tool runs. Every call is logged
to stderr with the tool, the requesting rule and whether it is read-only.
The log carries the lengths of her words, never the words themselves.
`requested_by` is what the caller declares; it is logged, not
authenticated. Access control is whoever starts the process: it runs
locally on stdio and reads her record with her permission.

Read-only tools:

| Tool | Returns |
|---|---|
| `read_findings` | `{"findings": [...]}`: item, label, NICE source, presence (`reported`, `denied`, `unknown`), her verbatim quote, cyclicity, and whether it answered a question |
| `read_encounters` (`as_of`) | `{"encounters": [...]}`: date (or not given), clinician, what she raised, what she was told, whether she was examined, imaged, referred |
| `read_cycles` | `{"period_starts": [...]}` |
| `read_brief` (`as_of`) | `{"brief": "..."}`: the brief exactly as a clinician sees it, scope-checked before it is returned |

Append-only tools:

| Tool | Returns |
|---|---|
| `append_narrative` (`narrative`, `candidates`, `on`) | the findings stored, every candidate dropped and why (including the client's own), any refusals, and clinician reports sent to encounters. A rule-urgent symptom stores nothing. |
| `append_encounter` | `{"stored", "id", "date_given"}` |
| `append_period_start` | `{"stored", "id"}` |

There is no update tool and no delete tool, and a test proves that neither
exists. The database refuses every UPDATE and DELETE by trigger anyway. A
finding can only enter through `append_narrative`, under the same
verbatim-quote contract as the page, so a client cannot write a quote that
is not in the narrative it sent. `mcp_rubric.py` exposes `rubric_info`,
`list_criteria`, `get_criterion` and `find_criteria`, all read-only.

Reading a brief, as one line each way:

```
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"read_brief","arguments":{"requested_by":"clinic.read_with_consent"}}}
```

The demo page gives each browser its own temporary record. The MCP servers
read a configured record (`--db` or `AMANAH_DB`), not those demo records.

## Sources

For the context line under the headline: "Most women with endometriosis see
three or more doctors over about seven years. Nothing she said at the first
visit reaches the third."

- As-Sanie S, Mackenzie SC, Morrison L, Schrepf A, Zondervan KT, Horne AW,
  Missmer SA. "Endometriosis: A Review." *JAMA* 2025;334(1):64–78.
  doi:10.1001/jama.2025.2975.
  Abstract: diagnosis is often delayed, averaging **5–12 years** after
  symptom onset, with most women consulting **3 or more clinicians** prior
  to diagnosis.
- Giudice LC, Horne AW, Missmer SA. "Time for global health policy and
  research leaders to prioritize endometriosis." *Nature Communications*
  2023;14:8028. doi:10.1038/s41467-023-43913-9.
  Average diagnostic delay of about **seven years** after symptom onset.

## Known limits

- **Endometriosis only.** It tracks twelve items (NICE NG73 1.3.1 and 1.3.2,
  plus supplementary ones). It is a record of what she said, not an
  assessment.
- **Recall is 60–73%.** A finding that is missed shows as "not mentioned",
  never as denied. The held-out set is ten synthetic cases.
- **Invented findings exist** (7 of 18 recorded on the held-out set with
  the model on, at 46): real quotes of hers placed under an item the labels
  did not expect.
- **Answers to the agent's questions** are read from her words by fixed
  rules: a leading yes, or a clear no at the head of her reply (since 46, a
  negative word elsewhere is never a no); a frequency ("sometimes") or a
  pain word; "I don't know"; her own words for the three open questions.
  The model is shown the question, but her words decide. A reply the rules
  cannot read is asked again in other words, so an unusual way of saying
  yes or no can take two tries.
- **No reminder reaches her.** When the agent decides to wait for her next
  period, it asks the held questions the next time she comes back, on or
  after that date; she returns on her own. Nothing is sent to her: no
  email, message or notification. Notifications are on the roadmap.
- **A failed model call** falls back to rules silently. The guard's model
  column then still shows "allowed", as if the model had answered.
- **Arabic:** the page is fully Arabic, but the downloaded text brief is in
  English only. The Arabic guideline title is our translation, not an
  official one.
- **Demo records** are not deleted (the record is append-only). Past 500
  visitors the oldest are forgotten, not removed. Records are lost when the
  host wipes its disk. A first visit's record creation is not rate-limited.
- **One process:** SQLite, and an in-memory rate limiter and visitor map.
  The two MCP servers (`mcp_record.py`, `mcp_rubric.py`) run locally over
  stdio.
- **Pacing:** the stage-by-stage display replays, about 400 ms apart, a
  pipeline the server has already finished.

### Found in a user walkthrough, not yet fixed

From a walkthrough of the real page, in English and Arabic, with the model
on. The numbers are the walkthrough's.

- **Reloading the page loses the conversation (8).** Her record is kept,
  but the messages that built it are gone after a reload.
- **Switching language does not switch the agent (9).** The agent's
  questions and choices stay in the language of her record, so an Arabic
  page can show an English question, and the reverse.
- **A clinician's words inside a longer message are missed (12).** "The GP
  said…" on its own is recorded in her appointment history. "…she told me
  it was stress" in the middle of a paragraph is not, and nothing says so.
- **A question to the agent gets a generic reply (16, in part).** Since 38
  "Thank you" is answered in kind and no line repeats twice in a row, but
  "What should I say to my doctor?" still gets "Nothing in that goes into
  your record", not an answer to what she asked.
- **One Arabic count is ungrammatical (19).** "لديّ بعد هذا 2 أسئلة" should
  use the dual, سؤالان.
- **"Back to the sample" shows on the sample (21),** where it only resets it.

Fixed since the walkthrough: 15 (34); 13, 14, 16 in part, 17, 18, 20 and
22 (38).
