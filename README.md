# Amanah Health

A patient-side agent for **endometriosis**. She describes her symptoms in
her own words, in English or Arabic. Amanah records what she said against
the NICE NG73 criteria, asks for what is missing at the right time in her
cycle, and writes a brief for her appointment, in her words, quoted
verbatim.

It does not diagnose, stage, score risk or advise on medication, and a test
fails if it ever writes those words in its own voice.

## Run it

```
python api.py
```

Then open http://127.0.0.1:8000. No install step and no API key are needed:
without `OPENAI_API_KEY` everything runs on readable rules. Deploying:
[DEPLOY.md](DEPLOY.md). Security model: [SECURITY.md](SECURITY.md).

The demo opens on a synthetic sample record, a woman already dismissed
three times, part-way through: six things she has said are already
recorded (each run through the real pipeline, never written in), and the
agent opens with its own decision, to wait for her next period before
asking about bowel and bladder pain, with "How I decided" open under it.
"Start a new record" gives an empty one, so the brief builds from nothing
but what you type; "Back to the sample" returns to a fresh copy. Each
browser has its own record.

## How it decides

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

## Measured

| | |
|---|---|
| Tests | **659**, standard-library `unittest` (`python -m unittest discover -s tests`) |
| Dependencies | **0**. Standard library only; no requirements file. |
| Held-out integrity failures | **0**: no recorded finding whose quote is not in her text |
| Held-out recall | **73%** (11 of 15 expected findings), rules and model together, at 46 |
| Held-out invented findings | **7** with rules and model together, at 46 (see below) |
| Cost per narrative | **$0.000267**, gpt-4o-mini, model guard and extractor on |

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
per sentence and the extractor one per message. So cost grows with length:
a one-sentence message measured $0.000122.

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
