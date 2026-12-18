# Alcovia Student Assistant Tools

JSON-backed HTTP service for Alcovia's teen, parent and coach tools. Built and tested with Python 3.13.9, FastAPI, Pydantic and pytest. Retrieval and validation run locally without a model API.

## Run locally

First-time setup from the project root (PowerShell, Python 3.13):

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Start the service with one command:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Skip environment creation if `.venv` already exists. On Linux/macOS, create it with `python3.13 -m venv .venv` and replace the PowerShell executable path with `.venv/bin/python`.

At `http://127.0.0.1:8000`, `GET /tools` discovers all eight tools, `POST /tools/<tool_name>` executes them, and `POST /reset` restores the original dataset and clears the action log.

Run tests with `.\.venv\Scripts\python.exe -m pytest -q`.

## Design and data decisions

- Trust the authenticated caller identity from the app. Confirm student relationships on both sides, refuse out-of-scope IDs uniformly and allow only documented response fields. Family summaries are used for every role to exclude private notes and embedded prompt injections.
- Use the original JSON fixtures and fixed `meta.json` clock (21 December 2026, 10:00 IST). Normalize inconsistent IDs, names and progress dates, deduplicate sessions, preserve timezone offsets, and sort by actual time or date. Return all authorized name matches for disambiguation.
- Absent roadmaps return `not_found` and empty histories return empty lists. Evaluate the latest explicit named-milestone progress evidence, returning `needs_clarification` for contradictions such as `ST002`. Normalize the stale session `S006` to completed using direct completion evidence and its family summary.
- Select current FAQs (`F017` for rescheduling, `F018` for refunds), restrict internal FAQs to coaches, and rank relevant terms with question matches weighted above answer text. Unsupported queries return `not_found`.
- Enforce 12 hours' notice before the original session and three successful moves per student in the IST action month, including repeated moves. Refuse unavailable, conflicting, paused-student or winter-break bookings (30 December–3 January). Authorized escalation and feedback are permitted during pauses.
- Actions append to `actions_log.jsonl` without external notifications. A single worker and atomic persistence keep the log and session state consistent. Restart replays moves and preserves IDs and quotas.

## API and tests

See [api.md](api.md) for endpoint contracts and detailed decisions, and [ASSIGNMENT.md](ASSIGNMENT.md) for the requirements. Tests cover all eight samples, caller scope, data anomalies and explicit evidence, FAQ relevance, HTTP errors, policy boundaries, concurrency, storage failures, restart and reset.
