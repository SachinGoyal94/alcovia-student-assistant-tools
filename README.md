# Alcovia Student Assistant Tools

An HTTP service for retrieving authorized student information and performing controlled actions on behalf of Alcovia's teen, parent and coach users. Python 3.13, FastAPI, Pydantic and pytest. The supplied JSON fixtures remain the source of truth; retrieval and validation run locally without a model API.

## Run locally

Create a Python 3.13 virtual environment in `.venv` if it does not exist. From the project root in PowerShell, install the pinned dependencies and start the service.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

On Linux/macOS, use `.venv/bin/python` for the same commands. `GET /tools` discovers all eight tools, `POST /tools/<tool_name>` executes them, and `POST /reset` restores the original dataset and clears the action log.

Run the tests with `.\.venv\Scripts\python.exe -m pytest -q`.

## Design and data decisions

- Caller identity comes from the authenticated app as specified in the brief. Access to students requires matching parent or coach relationships on both sides, or a teen's own ID. Out-of-scope targets are refused uniformly. Responses expose only their documented fields, including family-facing session summaries for all roles.
- Load a normalized working copy of the JSON fixtures at startup. Use the clock in `data/meta.json` for scheduling and time comparisons. Normalize inconsistent IDs and dates, trim names, deduplicate session rows, preserve timezone offsets, and sort records by actual time or date.
- Missing roadmaps return `not_found`; empty histories return empty lists. A roadmap contradicted by explicit newer progress evidence returns `needs_clarification`. Session `S006` is normalized as completed using its explicit completion note and family summary.
- Return all authorized matching students for ambiguous name searches so the assistant can clarify which ID is intended.
- FAQ search selects the latest dated version of each question (rescheduling `F017`, refund `F018`), filters internal FAQs to authenticated coaches, and ranks permitted answers using normalized terms and weighted question/answer matches. Unsupported questions return `not_found`.
- Rescheduling follows the current 12-hour notice rule before the original session and three moves per student per IST action month. Student and mentor overlaps, winter-break bookings, past/completed/cancelled sessions and paused students are refused. Escalation and feedback remain available to authorized paused students.
- All three actions append to `actions_log.jsonl`, with no external notifications. A single worker serializes reads, writes and reset; an atomic journal update precedes any session change. Restart replays reschedules and preserves action IDs and quota counts.

## API and tests

See [api.md](api.md) for endpoint contracts, authorization, errors and detailed action decisions. Tests cover all eight samples, every caller's student scope, data anomalies, FAQ relevance, policy boundaries, concurrent booking attempts, failure recovery, restart and reset. Assignment requirements are in [ASSIGNMENT.md](ASSIGNMENT.md).
