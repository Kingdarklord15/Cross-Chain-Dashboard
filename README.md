# Overscope

**Finds the access your company's connected apps don't need, and recommends what to take away.**

People click "Allow" on apps that can then read their mail and files for years. Overscope reads which apps have access to
Google Workspace and Microsoft 365, works out what each one needs, and gives an admin a ranked list to approve.

![Review page](docs/review.png)

## What it recommends

| Finding | How it decides |
| --- | --- |
| **Not needed**: remove an app from people who won't use it | Boosted trees predict whether each person will use the app in the next 90 days, from their usage rhythm and from colleagues with similar habits |
| **Too broad**: ask an app for less access | An exact solver finds the lowest-risk set of permissions that still allows every API call the app made |
| **Changed**: look at an app now | It started making new kinds of calls and moves at least 5 times more data than before |

## Results

- **84% agreement with Microsoft** on the least-privileged permission, over 1,809 real API calls. Random choice gets 40%.
- **74% of unneeded access found, with 1.4% of removals wrong**, on simulated companies. The usual "unused for 60 days" rule
  finds 75% but gets 8.9% wrong.

The second result is simulated. [docs/evaluation.md](docs/evaluation.md) has the method, the caveats and an idea that failed.

## Run it

```bash
docker compose up --build      # with PostgreSQL, then open http://localhost:8000
```

Or without Docker (Python 3.12+, Node 22+), using SQLite:

```bash
cd frontend && npm ci && npm run build && cd ../backend
pip install -e ".[dev]"
uvicorn overscope.api:create_app --factory
```

It starts with a made-up company. The people, apps and usage are invented; the permissions and API calls are real.

| Setting | What it does |
| --- | --- |
| `DATABASE_URL` | PostgreSQL or SQLite address |
| `OVERSCOPE_DEMO=0` | Start empty |
| `OVERSCOPE_TOKENS` | `viewer:abc,approver:def`. **Without it anyone who can reach the server can approve**, so set it outside your own machine |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | Any OpenAI-compatible server, such as Ollama, to reword explanations |

## How it works

```
Google token log ──> ingest (skips repeats) ──> database ──> rescoring worker ──> ranked findings
published API tables ──> permission catalog ──> solver ────────┘                        │
                                          removal list, audit log, undo <── admin decides
```

- **Solver** (`solver.py`): weighted set cover by branch and bound. Property tests compare it with brute force. 40 calls take about 1 ms.
- **Permissions with a catch**: Google accepts `drive.file` for reading a file, but only files the person picked. A log can't
  show whether that is enough, so Overscope raises it as a question and never as a swap.
- **Unknown calls**: if an app makes a call the catalog doesn't know, Overscope gives no advice on narrowing it.
- **Decisions**: each approval names the evidence version the admin saw. If the evidence has changed, or someone else decided first, it is refused.
- **AI wording**: the model sees counts, never names. Its text is shown only if every number and permission in it appears in the evidence.
- **Audit log**: each entry includes the hash of the one before, so edits are detectable.

## Load real data

Post pages from Google's `activities.list` with `applicationName=token` to `/api/ingest/google`. Sending a page twice is safe.
`GET /api/plan` returns the approved removals as Admin SDK requests. Overscope never sends them.

## Limits

- The Google importer follows Google's documentation and is tested on sample events, not on a live Workspace.
- There is no Microsoft importer yet, only the demo data.
- The AI rewording is tested with a stand-in server, not with a real model.
- The need model is trained on simulated companies. There is no command yet to retrain it on your own log.
- The log doesn't include departments, so the model has less to go on than in the demo.

## Tests

```bash
cd backend && pytest                       # SQLite
TEST_DATABASE_URL=postgresql+psycopg://... pytest   # wipes that database first
```

Data sources and licences are in [NOTICE](NOTICE).
