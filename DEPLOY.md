# Deploying Amanah Health

One process, standard library only. There is nothing to install.

## Start command

```
python api.py
```

Python 3.11 or later. If the platform asks for a build command, there is
none to run (for example `python --version`); there is no
`requirements.txt` because there are no dependencies.

With `PORT` set, which a host platform does, the server listens on
`0.0.0.0:$PORT`. Without it, it listens on `127.0.0.1:8000`, this machine
only. `--host` and `--port` override both.

## Environment variables

| Variable | Set it? | What it does |
|---|---|---|
| `PORT` | Set by the platform | The port to listen on; also switches the interface to `0.0.0.0`. |
| `OPENAI_API_KEY` | Optional, as a secret | Turns on the model guard and extractor beside the rules. Without it everything runs on rules and nothing breaks. Never commit it; `.env` is not read by `api.py`. |
| `AMANAH_TRUST_PROXY` | `1` behind the platform's proxy | Counts clients by the last `X-Forwarded-For` entry for the rate limit. Without it, every visitor shares the proxy's address and one limit. Leave unset when nothing sits in front of the server. |
| `AMANAH_RATE_LIMIT` | Optional | `POST /narrative`, `/record/new`, `/record/sample` per client, `N/SECONDS`. Default `10/60`. |
| `AMANAH_DB` | **Leave unset for the demo** | Unset: the demo. Every visitor gets their own record (by cookie), starting as a fresh copy of the synthetic sample, rebuilt from code at every start. Set: one real record at that path, shared by every request; no cookies, and the record switches are refused. |
| `AMANAH_CORS_ORIGINS` | **Leave unset** | Comma-separated origins allowed to call the API from another site. The page is served by the same server, so it needs none. `*` is refused at startup. |

## On a free tier that sleeps (Render)

`render.yaml` is a Render Blueprint with all of this already set: free plan,
`python api.py` to start, no install step, `AMANAH_TRUST_PROXY=1`, and
`OPENAI_API_KEY` as a secret Render asks for (leave it empty for rules
only). `AMANAH_DB` and `AMANAH_CORS_ORIGINS` are deliberately not set.

The filesystem is wiped when the service sleeps. With `AMANAH_DB` unset
that is fine: the sample is seeded from code at every start, and visitors'
demo records are lost with the disk. Never point `AMANAH_DB` at a real
record on such a disk.

Behind Render, set `AMANAH_TRUST_PROXY=1`. Requests arrive over HTTPS at the
proxy, which sends `X-Forwarded-Proto: https`, so the record cookie is also
marked `Secure`.

## Checks before going live

```
python -m unittest discover -s tests
```

`tests/test_deploy.py` starts `python api.py` as a host would: `PORT` set, no
key, no record configured. It checks that the server listens on `0.0.0.0`,
serves the sample and runs on rules alone.
