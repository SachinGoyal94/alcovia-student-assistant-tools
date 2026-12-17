# Alcovia Student Assistant Tools — Implementation Plan

**Deadline:** 19 December 2026, 12:00 noon IST  
**Estimated implementation time:** 6–8 focused hours  
**Status:** Phases 1–4 complete; final verification and submission review remain

## 1. What we are building

An HTTP service that supplies accurate student information and performs controlled actions for the Alcovia assistant. The assistant will eventually use an LLM to interpret questions and select a tool. Our service will receive the selected tool, authenticated caller identity and structured arguments, then return a structured JSON result.

The assignment requires five retrieval tools, three action tools, a tool catalogue and a reset endpoint. The service must work independently of any LLM, model API key or external service.

Example user journey:

1. A parent asks, “When is my child's next session?”
2. A future assistant calls `list_students` to identify the parent's linked students.
3. It calls `list_sessions` with the selected student ID and `status: upcoming`.
4. Our service checks the parent's relationship to that student and returns their upcoming sessions in chronological order.
5. The assistant can use the first session to answer the parent.

Steps 2–4 are the functionality we are implementing.

## 2. Architecture and technology

Use Python 3.13.9, FastAPI and Pydantic for the HTTP service, argument validation and JSON schemas, with pytest for testing. The dataset is small enough to load into memory from the supplied JSON files.

The project has its own `.venv` virtual environment with Python 3.13.9, verified locally. Use `& .\.venv\Scripts\python.exe` from the project root for every Python operation in PowerShell, including dependency installation, development and testing. The dependencies are installed in this environment and pinned in `requirements.txt`.

```mermaid
flowchart TD
    A[Future AI assistant or automated test] --> B[POST /tools/tool_name]
    B --> C[Validate request and caller identity]
    C --> D[Check role and student access]
    D --> E[Tool handler]
    E --> F[Structured retrieval or FAQ search]
    E --> G[Validate and execute action]
    F --> H[(Normalized JSON data)]
    G --> H
    G --> I[actions_log.jsonl]
    F --> J[Structured JSON response]
    G --> J
```

### Governed retrieval design

Alcovia's retrieval design uses a tool catalogue to describe available capabilities, explicit relationships to constrain data access, and deterministic retrieval from structured records. Where a natural-language query is required, FAQ results are ranked by relevance.

- `GET /tools` is the assistant's catalogue of capabilities and argument schemas.
- Student IDs, roles and relationships determine the records the caller may access.
- FAQ metadata controls visibility and which version of an answer is current.
- Code validates access and actions before returning data or modifying state.

The existing JSON fixtures are the authoritative data source. Indexed lookups and filters are sufficient for the structured records. FAQ search is the only operation that needs natural-language relevance ranking.

### Proposed repository structure

```text
alcovia-student-assistant-tools/
├── data/                     # Supplied JSON fixtures
├── app/
│   ├── main.py               # HTTP endpoints and error envelopes
│   ├── schemas.py            # Tool arguments and catalogue definitions
│   ├── store.py              # Data loading, normalization, state and reset
│   ├── access.py             # Identity and student authorization
│   ├── tools.py              # Structured retrieval handlers
│   ├── actions.py            # Action validation, logging and replay
│   └── faq_search.py         # FAQ filtering and relevance ranking
├── tests/                    # API, authorization and action tests
├── actions_log.jsonl          # Runtime action audit log
├── requirements.txt
├── README.md
└── plan.md
```

Keep modules small and combine them if that makes the implementation easier to follow. The action log will be generated at runtime. The original fixtures stay intact so reset is repeatable.

## 3. Understand and prepare the data

Use `data/meta.json` as the service clock. The fixed time is **21 December 2026 at 10:00 AM IST**. All relative-time calculations, timestamps, monthly quotas and date comparisons use this value.

| Dataset | Records | Important findings |
|---|---:|---|
| Students | 15 | One paused student (`ST013`), one name with extra whitespace and inconsistent case (`ST011`). Two students share the first name Aarav. |
| Parents | 15 | `P004` has two students; `ST008` has two parents. |
| Coaches | 3 | Each coach has five assigned students. |
| Roadmaps | 14 | `ST015` has no roadmap. `ST002` has a milestone that conflicts with a newer progress entry. |
| Sessions | 69 | 68 unique IDs, duplicate `S057`, stale scheduled status in `S006`, UTC times in `S007` and `S008`, cancelled `S009`, prompt injection in `S010`, missing summary in `S011`, confidential family note in `S012`. |
| Progress logs | 57 | Lowercase student ID in `L010`, three day/month/year dates, unsorted entries, no entries for `ST015`. |
| FAQs | 24 | Two superseded policy versions and two internal-only FAQs. |

Normalization rules for the loader:

- Normalize the case and outer whitespace of IDs in source data, and build lookup maps by canonical ID.
- Normalize whitespace and case for name matching. Keep canonical IDs in every response, so duplicate names remain distinguishable.
- Parse timestamps as timezone-aware datetimes. Parse the supplied ISO dates and the three unambiguous `DD/MM/YYYY` progress dates, and emit consistent ISO-formatted dates.
- Deduplicate identical session rows by session ID. Detect conflicting duplicates as inconsistent data.
- Preserve missing information as `null`, an empty collection, or an appropriate structured error based on what the tool is being asked to retrieve.
- Validate relationships across student, parent and coach records. Treat inconsistent relationship evidence conservatively to protect privacy.

## 4. Privacy and response contract

Every tool call uses the request envelope from [ASSIGNMENT.md](ASSIGNMENT.md). Supported caller roles are `teen`, `parent` and `coach`.

| Role | Accessible students |
|---|---|
| Teen | Their own student record |
| Parent | Their linked children |
| Coach | Their assigned students |

Resolve the exact authenticated `caller_id` against the identity dataset for the declared role. Student access is checked in a shared function for the relevant read and action tools. For session changes, resolve the session's owning student and apply the same authorization rule.

Build responses using explicit field allowlists based on [sample_calls.json](data/sample_calls.json). Student phone numbers, parent emails, raw session internal notes and other private fields stay out of tool responses. Treat all notes and free-text input as untrusted data. Internal FAQs are available only to authenticated coaches, under the proposed audience policy.

| Error code | When to use it |
|---|---|
| `forbidden` | Unrecognized or mismatched identity, access outside the caller's student scope, or an action prohibited by policy. |
| `not_found` | A requested record or supported FAQ answer is unavailable. |
| `invalid_request` | Invalid fields, types, dates, status values, empty required text, or a blocked scheduling conflict. |
| `needs_clarification` | An ambiguous target or conflicting evidence prevents a reliable answer. |

Return safe error messages that help the assistant recover without disclosing another student's information. All target IDs outside the caller's authorized scope receive the same `forbidden` error, including IDs with no matching student, to avoid exposing whether a student exists. Use the same success/error envelope across all tools, including validation failures.

## 5. Implement the eight tools

| Tool | Implementation | Essential behavior |
|---|---|---|
| `list_students` | Filter the caller's authorized student list, optionally by name. | Case-insensitive matching; return every accessible match with its ID when names overlap. Include paused students and their status. |
| `get_roadmap` | Look up the authorized student's roadmap. | Return goals and milestones; report missing roadmaps and handle explicit contradictory evidence. |
| `list_sessions` | Filter the authorized student's unique sessions by status and actual timestamp. | Upcoming sessions must be scheduled and start at or after the dataset clock. Sort chronologically and expose family summaries. |
| `get_progress` | Filter the authorized student's normalized progress logs by date. | Inclusive `from` and `to`; chronological ordering; reject an inverted range. |
| `search_faqs` | Rank allowed, current FAQ records against the query. | Latest policy version wins, internal audience is respected, and unsupported questions produce a clear empty/error result. |
| `reschedule_session` | Validate and update the target session. | Enforce access, status, notice, monthly limit, availability and winter break. Write the action log. |
| `escalate_to_coach` | Create an escalation record using the student's assigned coach. | Validate reason and summary, issue a unique task ID and append a log entry. |
| `log_feedback` | Create feedback for the authorized student. | Require meaningful non-empty text, issue a unique feedback ID and append a log entry. |

### FAQ search approach

1. Deduplicate equivalent FAQ questions by selecting the latest `updated_at`. For example, `F017` replaces `F002` for rescheduling, and `F018` replaces `F003` for refunds.
2. Apply the caller's audience permissions before ranking candidates.
3. Normalize query text and rank by meaningful word and phrase matches. Weight question matches above answer text. Add a small set of domain synonyms if needed, such as “move” and “reschedule.”
4. Evaluate the ranking against the sample and paraphrased questions. Add lightweight TF-IDF scoring if it improves accuracy enough to justify the dependency.
5. Require meaningful relevance. Return the stored answer, question, FAQ ID and update date. A weak match must not be presented as an answer.

### Rescheduling rules

The current FAQ policy (`F017`) specifies at least **12 hours' notice** and up to **3 reschedules per month per student**. `F016` specifies winter break from 30 December through 3 January.

Proposed validation sequence:

1. Resolve the session and authorize access to its student.
2. Require an active student and a scheduled session whose original start is in the future.
3. Parse the new datetime with a timezone offset. Require a future time and an actual change.
4. Enforce the 12-hour notice before the original session and the monthly reschedule limit.
5. Reject new sessions falling within winter break and time overlaps with another scheduled session for the same student or mentor. Use session duration to calculate overlap.
6. Update the session and append an audit record as one protected operation. Subsequent `list_sessions` calls must immediately show the new start time.

Each successful action writes exactly one JSONL entry with the tool name, caller identity, arguments, result and dataset-clock timestamp. Failed calls leave the session state and action log untouched. Serialize mutations so overlapping requests cannot bypass availability or monthly limits.

## 6. Decisions to finalize and document

The assignment encourages reasonable assumptions for ambiguous cases. These are the initial decisions to discuss before implementing the handlers:

| Case | Proposed interpretation |
|---|---|
| Stale scheduled session `S006` | Normalize its working-copy status to completed based on the explicit evidence that the session happened. Preserve the original JSON record and refuse rescheduling. |
| Roadmap/progress conflict for `ST002` | Keep source records intact and return `needs_clarification` for a roadmap whose milestone status is materially contradicted by newer, explicit progress evidence. Avoid silently overwriting milestones. |
| Cancelled sessions | Exclude them from upcoming and reject attempts to reschedule them. Include their recorded status when the caller asks for all sessions. |
| Empty history | Return an empty list for a known student's progress or session query with no matching rows. Use `not_found` for an absent roadmap or unsupported FAQ. |
| Winter-break booking already present (`S068`) | Return its recorded schedule when requested. Apply the winter-break rule to new changes. |
| Monthly rescheduling quota | Count successful moves in the dataset clock's IST calendar month per student, including successive moves of the same session. Reset clears the history. |
| Paused student | Permit authorized reads, feedback and escalation. Refuse rescheduling while paused. |
| Coach-only session notes | Use the sample's family-summary response fields for all roles initially. The assignment gives no explicit raw-note output contract. |
| Action durability | Store successful actions in an atomic JSONL journal and replay session changes at startup. The original JSON fixtures are preserved, and reset restores them and clears the journal. Use a single service worker and shared lock for consistent state. |

## 7. Tool catalogue and reset

`GET /tools` will expose all eight tool names, model-facing descriptions and JSON argument schemas, including required/optional fields, allowed enum values and date formats. Descriptions should help the assistant select the right student ID, understand the result and escalate when a tool cannot safely act.

`POST /reset` reloads and normalizes the original JSON fixtures, resets runtime state and action IDs, and clears `actions_log.jsonl`. Tests verify that a moved session returns to its original time after reset.

## 8. Test strategy

The test suite is worth 25% of the assessment. Begin with the eight supplied sample calls, then add tests derived from the actual data and expected misuse patterns.

| Test category | Important scenarios |
|---|---|
| API contract | All sample response shapes, catalogue contains exactly eight required tools, invalid request bodies use valid error envelopes. |
| Privacy | Wrong parent, wrong coach, teen requesting another student, role-ID mismatch, two-child parent, both parents of the same child, PII exclusion, confidential notes, prompt injection, internal FAQ visibility. |
| Data accuracy | Duplicate session, case-insensitive source ID, spaced name, ambiguous names, UTC timestamps, inclusive date range, missing records, conflicting milestones, past scheduled and cancelled sessions. |
| FAQ relevance | Exact question, paraphrase, current refund and reschedule policy, unrelated query, ordinary discount vs internal retention policy. |
| Rescheduling | Successful move, old/new time validation, less than 12 hours' notice, paused or completed student/session, student and mentor overlaps, back-to-back sessions, winter break, quota exhaustion. |
| Other actions | Authorized and unauthorized calls, empty required text, correct assigned coach, unique IDs, exactly one log entry per success. |
| State and reset | Read after write, failed action leaves state intact, repeated moves, reset restores original sessions and removes all action records. |

Exercise these through the HTTP endpoints so tests cover routing, validation, access control, data handling and responses together. Also test isolated normalization and FAQ ranking where useful.

## 9. Execution phases

| Phase | Work | Target time |
|---|---|---:|
| 1 | FastAPI skeleton, request contract, tool registry and data normalization | 1 hour |
| 2 | Shared identity/access rules and the four structured read tools | 1.25 hours |
| 3 | Governed FAQ retrieval and relevance tests | 0.75 hours |
| 4 | Three action tools, action log, conflict checks and reset | 1.5 hours |
| 5 | Sample-call and adversarial test coverage; resolve failures | 2 hours |
| 6 | Review catalogue descriptions, one-page README and clean-start verification | 0.5 hour |
| | **Total** | **7 hours** |

## 10. Completion criteria

- [ ] All eight tools conform to the supplied request and response formats.
- [ ] All sample calls pass and our tests exercise authorization, messy data, actions and stateful sequences.
- [ ] Unauthorized callers cannot retrieve or mutate another student's information.
- [ ] Current FAQ policies guide retrieval and action validation.
- [ ] Successful actions persist in the active service state and appear in the JSONL action log.
- [ ] Reset restores the original dataset and clears the action log.
- [ ] `GET /tools` provides complete, useful tool descriptions and argument schemas.
- [ ] The service starts with one documented command, the tests run successfully, and the README is at most one page.
- [ ] The finished service and tests are in the user's own GitHub repository for submission.
