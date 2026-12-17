from dataclasses import dataclass

from .schemas import Role, ToolRequest
from .store import Dataset, Record, normalize_id


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Caller:
    caller_id: str
    role: Role
    student_ids: frozenset[str]


def authorize(dataset: Dataset, request: ToolRequest) -> Caller:
    # The logged-in app supplies the canonical authenticated ID exactly as stored.
    caller_id = request.caller_id
    if request.role == "teen":
        if caller_id not in dataset.students:
            raise ToolError("forbidden", "Caller identity does not match the role.")
        return Caller(caller_id, request.role, frozenset({caller_id}))

    identities = dataset.parents if request.role == "parent" else dataset.coaches
    identity = identities.get(caller_id)
    if identity is None:
        raise ToolError("forbidden", "Caller identity does not match the role.")

    allowed = set()
    for student_id in identity["student_ids"]:
        student = dataset.students.get(student_id)
        if student is None:
            continue
        if request.role == "parent" and caller_id in student["parent_ids"]:
            allowed.add(student_id)
        elif request.role == "coach" and caller_id == student["coach_id"]:
            allowed.add(student_id)
    return Caller(caller_id, request.role, frozenset(allowed))


def require_student(dataset: Dataset, caller: Caller, student_id: str) -> Record:
    if not student_id.isascii():
        raise ToolError("forbidden", "Caller cannot access this student.")
    student_id = normalize_id(student_id)
    if student_id not in caller.student_ids:
        raise ToolError("forbidden", "Caller cannot access this student.")
    student = dataset.students.get(student_id)
    if student is None:
        raise ToolError("not_found", "Student record is unavailable.")
    return student
