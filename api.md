# Alcovia Tool API

The eight capabilities described in [ASSIGNMENT.md](ASSIGNMENT.md) use a shared HTTP request and result contract. Every tool is discoverable through the catalogue. The current implementation of the five retrieval tools reads directly from a normalized in-memory copy of the supplied JSON files.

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
| `POST /tools/reschedule_session` | Move a scheduled session. | Planned |
| `POST /tools/escalate_to_coach` | Create a task for a student's assigned coach. | Planned |
| `POST /tools/log_feedback` | Record feedback or a complaint. | Planned |
| `POST /reset` | Restore the original dataset and clear the action log. | Planned |

## 3. Tool discovery

`GET /tools` returns a JSON array. Each element contains a `name`, a model-facing `description`, and `parameters` containing a JSON Schema for the tool's `args` object. The argument models generate these schemas so discovery and request validation share the same definitions. All eight capabilities are listed; until their handlers are implemented, calls to the planned tools return `not_found`.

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
| `forbidden` | Caller identity is inconsistent with its role, or the target is outside the caller's allowed student scope. The same refusal applies to an unknown target ID outside that scope. |
| `not_found` | The requested authorized resource or tool is unavailable. |
| `invalid_request` | The request or its arguments fail validation. |
| `needs_clarification` | Conflicting evidence or ambiguity prevents a reliable answer. |

The application returns the assignment's success/error envelope for tool outcomes. HTTP-layer parsing and routing errors retain their HTTP status with the same structured error format.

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

Look up the authorized student's roadmap. Return `not_found` if it is absent. Before returning goals, check for explicit newer progress entries that contradict completed milestones. Such a contradiction returns `needs_clarification` so the assistant can ask the coach to verify the status.

`data` contains `student_id`, `updated_at`, `goals[]`. Each goal contains `goal_id`, `title`, `milestones[]`. Each milestone contains `milestone_id`, `title`, `status`, `due_date`.

### `list_sessions`

**Arguments** — `student_id` (required string), `status` (optional `upcoming` or `past`).

Select the authorized student's unique sessions. Upcoming includes scheduled sessions starting at or after the dataset clock; past includes sessions starting before it. Omit the filter to include all recorded sessions, including cancellations. Sort by the timezone-aware start instant. Explicit evidence of completion corrects stale session `S006` in the working data. Missing family summaries are returned as `null`.

`data.sessions[]` contains `session_id`, `student_id`, `type`, `mentor_name`, `start`, `duration_min`, `status`, `summary`. The `summary` field uses only `summary_for_family` for every caller role.

### `get_progress`

**Arguments** — `student_id` (required string), `from`, `to` (optional ISO dates in `YYYY-MM-DD` format).

Select the authorized student's entries in chronological order. Both dates are inclusive; a missing bound is unrestricted. Inverted ranges or invalid dates return `invalid_request`. Known students with no matching progress receive an empty list.

`data.entries[]` contains `log_id`, `student_id`, `date`, `text`.

### `search_faqs`

**Arguments** — `query` (required non-empty string).

The deterministic search in `app/faq_search.py` applies the following steps.

1. Group questions by normalized text and keep the latest `updated_at` on or before the dataset clock. This selects the current rescheduling (`F017`) and refund (`F018`) policies.
2. Filter by `audience`. Public FAQs are available to authenticated callers; internal FAQs are available to coaches. The ranking uses only eligible documents.
3. Normalize query and FAQ terms, including domain synonyms and common phrases such as “move a session” and “money back.” Weight terms by inverse document frequency, giving question matches three times the weight of answer-only matches.
4. Require relevant question or topic evidence, penalize weak overlap, and sort by score. Return up to three results close to the highest score. Unsupported or restricted-only queries return the same `not_found` error.

`data.results[]` contains `faq_id`, `question`, `answer`, `updated_at`. The question and answer are returned verbatim from the selected record, and the current policy's original update date is preserved.

## 7. Action tool designs (planned)

| Tool | Required arguments | Intended response data |
|---|---|---|
| `reschedule_session` | `session_id`, `new_datetime` (ISO datetime with offset) | `session` with the same fields as a session-list item. |
| `escalate_to_coach` | `student_id`, `reason`, `summary` | `task` with `task_id`, `student_id`, `coach_id`, `reason`. |
| `log_feedback` | `student_id`, `text` | `feedback` with `feedback_id`, `student_id`. |

All action handlers will authorize the caller against the target student, validate action-specific rules, and append one JSON record to `actions_log.jsonl` per successful action. Rescheduling will update the working dataset for subsequent reads. The reset endpoint will restore the original fixtures and clear the action log.
