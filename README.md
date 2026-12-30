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
three times. "Start a new record" gives an empty one, so the brief builds
from nothing but what you type; "Back to the sample" returns to a fresh
copy. Each browser has its own record.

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

## Measured

| | |
|---|---|
| Tests | **479**, standard-library `unittest` (`python -m unittest discover -s tests`) |
| Dependencies | **0**. Standard library only; no requirements file. |
| Held-out integrity failures | **0**: no recorded finding whose quote is not in her text |
| Held-out recall | **73%** (11 of 15 expected findings), rules and model together |
| Held-out invented findings | **9** (see below) |
| Cost per narrative | **$0.000267**, gpt-4o-mini, model guard and extractor on |

**Held-out evaluation.** Ten unseen narratives with 15 expected findings,
run once on 2026-12-30 at commit 14a, with nothing tuned before. The exact
output is in `heldout_results.txt`.

| | rules | model | model + rules |
|---|---|---|---|
| invented findings | 9 | 1 | 9 |
| recall | 60.0% | 66.7% | 73.3% |
| integrity failures | 0 | 0 | 0 |

An *invented* finding is an item and presence the hand labels do not
contain. It is still quoted verbatim from her text, so it is never a
fabricated quote. That is the eval's headline metric, and it is not zero.
Three rule fixes (15a–c) were made after the held-out run. A rules-only
re-run today gives 7 invented and 60% recall, but that is no longer a clean
held-out number.

**Cost.** Without a key the cost is $0. With one, the guard makes one call
per sentence and the extractor one per message. So cost grows with length:
a one-sentence message measured $0.000122.

## Known limits

- **Endometriosis only.** It tracks twelve items (NICE NG73 1.3.1 and 1.3.2,
  plus supplementary ones). It is a record of what she said, not an
  assessment.
- **Recall is 60–73%.** A finding that is missed shows as "not mentioned",
  never as denied. The held-out set is ten synthetic cases.
- **Invented findings exist** (9 of 20 recorded on the held-out set with
  the model on): real quotes of hers placed under an item the labels did
  not expect.
- **Answers to the agent's questions** use a closed list: a bare yes or no
  for yes/no questions, or her own words for the three open ones.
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
