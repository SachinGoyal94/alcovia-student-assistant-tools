# Alcovia Tool API

The eight capabilities described in [ASSIGNMENT.md](ASSIGNMENT.md) use a shared HTTP request and result contract. Every tool is discoverable through the catalogue. Retrieval operates on a normalized working copy of the supplied JSON files, while action records are stored in a local JSONL journal.

## 1. Request processing

```mermaid
flowchart TD
    A[POST /tools/tool_name] --> B[Validate JSON request]
    B --> C[Resolve caller and authorized student IDs]
    C --> D[Validate tool-specific arguments]
    D --> E[Execute tool handler]
    E --> F[Return documented data or structured error]
```

The authenticated application supplies the exact caller identity. Argument schemas, descriptors and tool names are defined in `app/schemas.py`. `app/access.py` validates the identity against its declared role and checks student relationships. Tools select explicit response fields from the working dataset in `app/store.py`.

## 2. Endpoints and current implementation

| Method and path | Purpose | Status |
|---|---|---|
| `GET /tools` | Discover the eight tool names, descriptions and argument schemas. | Implemented |
| `POST /tools/list_students` | Identify students the caller can act for. | Implemented |
| `POST /tools/get_roadmap` | Retrieve goals and milestones. | Implemented |
| `POST /tools/list_sessions` | Retrieve and filter sessions. | Implemented |
| `POST /tools/get_progress` | Retrieve dated progress entries. | Implemented |
| `POST /tools/search_faqs` | Retrieve relevant current FAQ answers. | Implemented |
| `POST /tools/reschedule_session` | Move a scheduled session. | Implemented |
| `POST /tools/escalate_to_coach` | Create a task for a student's assigned coach. | Implemented |
| `POST /tools/log_feedback` | Record feedback or a complaint. | Implemented |
| `POST /reset` | Restore the original dataset and clear the action log. | Implemented |

## 3. Tool discovery

`GET /tools` returns a JSON array. Each element contains a `name`, a model-facing `description`, and `parameters` containing a JSON Schema for the tool's `args` object. The argument models generate these schemas so discovery and request validation share the same definitions. All eight capabilities are listed. Each description explains its applicable error codes and recovery behavior, covering all four codes across the catalogue. Action descriptions explain eligibility and scheduling limits.

## 4. Common tool call contract

Requests use `Content-Type: application/json`. The `role` field accepts `teen`, `parent` or `coach`. Only the fields in the corresponding tool's argument schema are accepted.

Example `POST /tools/list_sessions` request:

```json
{
  "caller_id": "ST001",
  "role": "teen",
  "args": {
    "student_id": "ST001",
    "status": "upcoming"
  }
}
```

Example response structure:

```json
{
  "ok": true,
  "data": {
    "sessions": [
      {
        "session_id": "S001",
        "student_id": "ST001",
        "type": "mentor_1on1",
        "mentor_name": "Karan Oberoi",
        "start": "2026-12-22T18:00:00+05:30",
        "duration_min": 45,
        "status": "scheduled",
        "summary": null
      },
      {
        "session_id": "S016",
        "student_id": "ST001",
        "type": "mentor_1on1",
        "mentor_name": "Aditya Rao",
        "start": "2027-01-05T17:30:00+05:30",
        "duration_min": 45,
        "status": "scheduled",
        "summary": null
      }
    ]
  }
}
```

See [sample_calls.json](data/sample_calls.json) for the expected responses.

Example error when a parent requests data for a student outside their scope:

```json
{
  "ok": false,
  "error": {
    "code": "forbidden",
    "message": "Caller cannot access this student."
  }
}
```

### Errors

| Code | Meaning |
|---|---|
| `forbidden` | Caller identity is inconsistent with its role, the target is outside the caller's allowed student scope, or an action is forbidden by policy. The same refusal applies to an unknown target ID outside that scope. |
| `not_found` | The requested authorized resource or tool is unavailable. |
| `invalid_request` | The request or its arguments fail validation, the proposed session conflicts with another booking, or a temporary storage failure prevents completing the operation. |
| `needs_clarification` | Conflicting evidence or ambiguity prevents a reliable answer. |

Tool outcomes, including valid JSON with an invalid request envelope or tool arguments, use HTTP 200 with the assignment's `ok` and `error` fields. Malformed JSON or invalid body encoding returns HTTP 400. Missing routes and unsupported methods retain HTTP 404 and 405 respectively, with the same structured error format. A storage failure returns HTTP 503 and leaves successful action history and the working dataset unchanged.

## 5. Authorization

| Role | Student access |
|---|---|
| `teen` | Own student ID. |
| `parent` | Students linked in both the parent and student records. |
| `coach` | Students assigned in both the coach and student records. |

Authorization happens before student data is returned. Student IDs accept ASCII case and outer whitespace normalization; the authenticated caller ID must match exactly. Paused students remain visible to authorized readers. Phone numbers, email addresses, private notes and source-only metadata are excluded by response field allowlists.

## 6. Retrieval tool designs

### `list_students`

**Arguments** — `name` (optional string).

Filter the caller's authorized students by a case-insensitive partial name after normalizing whitespace. Return all matches with their canonical IDs, including overlapping names. An empty result is a successful response containing an empty array.

`data.students[]` contains `student_id`, `name`, `grade`, `coach_id`, `status`.

### `get_roadmap`

**Arguments** — `student_id` (required string).

Look up the authorized student's roadmap. Return `not_found` if it is absent. Match explicit status claims to named milestones in progress entries using normalized words and direct pending, incomplete, in-progress or completion statements. Use the latest explicit evidence after the roadmap update and on or before the dataset clock. A pending claim or contradictory same-day claims for a completed milestone return `needs_clarification`. A later explicit completion can resolve an earlier conflict. Questions, speculative phrases and unrelated notes do not establish a contradiction.

`data` contains `student_id`, `updated_at`, `goals[]`. Each goal contains `goal_id`, `title`, `milestones[]`. Each milestone contains `milestone_id`, `title`, `status`, `due_date`.

### `list_sessions`

**Arguments** — `student_id` (required string), `status` (optional `upcoming` or `past`).

Select the authorized student's unique sessions. Upcoming includes scheduled sessions starting at or after the dataset clock, and past includes sessions starting before it. Omit the filter to include all recorded sessions, including cancellations. Sort by the timezone-aware start instant. A past scheduled session with a direct affirmative completion statement and a family summary is normalized to completed, resolving stale session `S006`. Uncertain or negative notes do not establish completion. Missing family summaries are returned as `null`.

`data.sessions[]` contains `session_id`, `student_id`, `type`, `mentor_name`, `start`, `duration_min`, `status`, `summary`. The `summary` field uses only `summary_for_family` for every caller role.

### `get_progress`

**Arguments** — `student_id` (required string), `from`, `to` (optional ISO dates in `YYYY-MM-DD` format).

Select the authorized student's entries in chronological order. Both dates are inclusive; a missing bound is unrestricted. Inverted ranges or invalid dates return `invalid_request`. Known students with no matching progress receive an empty list.

`data.entries[]` contains `log_id`, `student_id`, `date`, `text`.

### `search_faqs`

**Arguments** — `query` (required non-empty string).

The deterministic search in `app/faq_search.py` applies the following steps.

1. Group questions by normalized text and keep the latest `updated_at` on or before the dataset clock. This selects the current rescheduling (`F017`) and refund (`F018`) policies. Conflicting answers or audiences sharing the latest date are withheld until a newer version resolves the conflict.
2. Filter by `audience`. Public FAQs are available to authenticated callers and internal FAQs are available to coaches. An explicit request for internal material uses only permitted internal records. The ranking uses only eligible documents.
3. Normalize query and FAQ terms, including domain synonyms and common phrases such as “move a session,” “skip an appointment,” and “money back.” Safety/security terms combined with data are normalized to privacy, avoiding a privacy match for unrelated safety questions. Weight terms by inverse document frequency, giving question matches three times the weight of answer-only matches.
4. Require relevant question or topic evidence, penalize weak overlap, and sort by score. Specific requested details such as contact numbers or processing times must be supported by the FAQ text. Return up to three results close to the highest score. Unsupported or restricted-only queries return the same `not_found` error.

`data.results[]` contains `faq_id`, `question`, `answer`, `updated_at`. The question and answer are returned verbatim from the selected record, and the current policy's original update date is preserved.

## 7. Action tool designs

| Tool | Required arguments | Response data |
|---|---|---|
| `reschedule_session` | `session_id`, `new_datetime` (ISO datetime with offset) | `session` with the same fields as a session-list item. |
| `escalate_to_coach` | `student_id`, `reason`, `summary` | `task` with `task_id`, `student_id`, `coach_id`, `reason`. |
| `log_feedback` | `student_id`, `text` | `feedback` with `feedback_id`, `student_id`. |

### `reschedule_session`

Resolve the requested session ID and authorize its owning student. An unknown or inaccessible session ID receives the same `forbidden` response. The code checks the reviewed FAQ versions `F017` and `F016` and refuses to act if a newer version requires review. The following rules apply.

- The student must be active and the existing session must be scheduled and in the future.
- At least 12 hours must remain until the original session. The proposed timestamp must identify a different future instant and include a timezone offset.
- A student may successfully reschedule up to three times per IST calendar month, counted at action time across all callers and sessions.
- A booking may not overlap winter break, from 30 December through 3 January inclusive. Existing bookings during that period can be moved out of it.
- The entire proposed duration must be available for the same student and mentor. Adjacent bookings are permitted because the end of one session can equal the start of another. Cancelled sessions do not occupy a slot.

On success, the service returns the updated session and makes the new start visible to subsequent `list_sessions` calls. Availability refusals do not expose another student's identity or booking details.

### `escalate_to_coach`

Authorize the student, verify that the assigned coach's roster includes the student, and record the supplied reason and summary. The service generates a unique task ID such as `T-0001` and returns it with the student ID, assigned coach ID and reason. The local journal stores the summary for follow-up.

### `log_feedback`

Authorize the student and validate that the feedback text is non-empty. The service generates a unique feedback ID such as `FB-0001` and records the supplied text in the journal. Paused students remain eligible for escalation and feedback.

## 8. Action journal and reset

`actions_log.jsonl` is the durable record of successful actions. Each line includes `tool`, `caller_id`, `role`, `student_id`, `timestamp`, validated `args` and the returned `result`. Reschedules also record `previous_start`. The timestamp comes from `data/meta.json`. Failed requests add no record. Task and feedback records are local and are never sent to anyone.

The service uses a single worker and a shared lock for reads, mutations and resets. The journal is updated atomically, and the working session is changed only after persistence succeeds. Startup loads the original JSON fixtures and replays successful session changes from the journal. Task and feedback IDs and monthly quota counts also derive from the journal, so a restart preserves them.

`POST /reset` requires no arguments. It reloads the original dataset, clears the journal, returns action counters to their initial state and responds with `{"ok": true, "data": {}}`. The endpoint is intended for the assignment evaluator's clean-state tests. A failed reset retains the current state and log.
