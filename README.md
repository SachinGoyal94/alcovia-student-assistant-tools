# Alcovia Student Assistant Tools

An HTTP service for retrieving authorized student information and performing controlled actions on behalf of Alcovia's teen, parent and coach users. Python 3.13, FastAPI, Pydantic and pytest. The supplied JSON fixtures remain the source of truth; retrieval and validation run locally without a model API.

## Run locally

Create a Python 3.13 virtual environment in `.venv` if it does not exist. From the project root in PowerShell, install the pinned dependencies and start the service.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On Linux/macOS, use `.venv/bin/python` for the same commands. The API catalogue is at `GET /tools` and tool calls use `POST /tools/<tool_name>`.

Run the tests with `.\.venv\Scripts\python.exe -m pytest -q`.

## Design and data decisions

- Caller identity comes from the authenticated app as specified in the brief. Access to students requires matching parent or coach relationships on both sides, or a teen's own ID. Out-of-scope targets are refused uniformly. Responses expose only their documented fields, including family-facing session summaries for all roles.
- Load a normalized working copy of the JSON fixtures at startup. Use the clock in `data/meta.json` for scheduling and time comparisons. Normalize inconsistent IDs and dates, trim names, deduplicate session rows, preserve timezone offsets, and sort records by actual time or date.
- Missing roadmaps return `not_found`; empty histories return empty lists. A roadmap contradicted by explicit newer progress evidence returns `needs_clarification`. Session `S006` is normalized as completed using its explicit completion note and family summary.
- Return all authorized matching students for ambiguous name searches so the assistant can clarify which ID is intended.
- FAQ search selects the latest dated version of each question (rescheduling `F017`, refund `F018`), filters internal FAQs to authenticated coaches, and ranks permitted answers using normalized terms and weighted question/answer matches. Unsupported questions return `not_found`.
- The five retrieval tools are implemented. Action handling and reset are the next implementation stage.

## API and tests

See [api.md](api.md) for the endpoint contract, tool argument and response shapes, implementation status and handling of errors. Tests cover the five supplied retrieval samples, every caller's student scope, malformed requests, dataset anomalies, FAQ paraphrases, current policies and restricted audiences. The assignment's full requirements are in [ASSIGNMENT.md](ASSIGNMENT.md).
