AMANAH HEALTH — ARCHITECTURE RULES

Re-read this file at the start of every session.

1. Model proposes, deterministic code disposes. A finding is DROPPED
   unless its quote appears verbatim in her source text.
2. safety.py and verifier.py contain NO language model calls. A model
   may only ADD a block, never remove one. A model block is kept only
   if it quotes her own words.
3. The record is append-only. Never UPDATE, never DELETE.
4. Silence is not denial. An explicit denial IS stored as a denial.
5. Never emit anything that diagnoses, stages, scores risk, or advises
   on medication.
6. Everything runs with NO API key. Degrade to rules, never crash.
7. No agent framework around the planner.
8. Every decision traceable to a readable rule or her own words.
9. Scope is endometriosis. No other conditions, ever.

PROJECT CONVENTIONS
- Python 3.11+, standard library only unless a dependency is explicitly approved.
- The database path comes from the AMANAH_DB environment variable.
- .env.example contains OPENAI_API_KEY= and nothing else.
- Commit after every part. Commit message = part number.
