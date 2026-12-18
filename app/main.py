from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from .access import ToolError, authorize
from .actions import ACTION_LOG_PATH, ActionJournal, escalate_to_coach, log_feedback, reschedule_session
from .faq_search import search_faqs
from .schemas import TOOL_DEFINITIONS, ToolRequest, tool_catalogue
from .store import DATA_DIR, load_dataset
from . import tools


@asynccontextmanager
async def lifespan(app: FastAPI):
    dataset = load_dataset(app.state.data_dir)
    journal = ActionJournal(app.state.action_log_path)
    journal.restore_sessions(dataset)
    app.state.dataset = dataset
    app.state.journal = journal
    app.state.lock = Lock()
    yield


router = APIRouter()


@router.get("/tools")
def list_tools():
    return tool_catalogue()


READ_TOOLS = {
    "list_students": tools.list_students,
    "get_roadmap": tools.get_roadmap,
    "list_sessions": tools.list_sessions,
    "get_progress": tools.get_progress,
    "search_faqs": search_faqs,
}

ACTION_TOOLS = {
    "reschedule_session": reschedule_session,
    "escalate_to_coach": escalate_to_coach,
    "log_feedback": log_feedback,
}


def error_response(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


async def request_validation_error(request: Request, exc: RequestValidationError):
    if any(error["type"] == "json_invalid" for error in exc.errors()):
        return JSONResponse(error_response("invalid_request", "Malformed JSON request body."), status_code=400)
    return JSONResponse(error_response("invalid_request", "Invalid tool request. Check the request schema."))


async def http_error(request: Request, exc: HTTPException):
    if exc.status_code == 404:
        code, message = "not_found", "This endpoint is unavailable."
    else:
        code, message = "invalid_request", "Invalid HTTP request. Check the request format."
    return JSONResponse(error_response(code, message), status_code=exc.status_code, headers=exc.headers)


@router.post("/tools/{tool_name}")
def call_tool(tool_name: str, payload: ToolRequest, request: Request):
    state = request.app.state
    # Serialize access to the working dataset and journal, including reads and reset.
    with state.lock:
        dataset = state.dataset
        try:
            caller = authorize(dataset, payload)
            if tool_name not in TOOL_DEFINITIONS:
                raise ToolError("not_found", "This tool is unavailable.")
            _, schema = TOOL_DEFINITIONS[tool_name]
            args = schema.model_validate(payload.args)
            if tool_name in READ_TOOLS:
                data = READ_TOOLS[tool_name](dataset, caller, args)
            else:
                data = ACTION_TOOLS[tool_name](dataset, caller, args, state.journal)
            return {"ok": True, "data": data}
        except ValidationError:
            return error_response("invalid_request", "Invalid tool arguments. Check the argument schema.")
        except ToolError as error:
            return error_response(error.code, str(error))
        except OSError:
            return JSONResponse(error_response("invalid_request", "The action could not be saved. Please retry."), status_code=503)


@router.post("/reset")
def reset(request: Request):
    state = request.app.state
    with state.lock:
        try:
            fresh = load_dataset(state.data_dir)
            state.journal.clear()
        except (OSError, ValueError):
            return JSONResponse(error_response("invalid_request", "The dataset could not be reset. Please retry."), status_code=503)
        state.dataset = fresh
        return {"ok": True, "data": {}}


def create_app(action_log_path: Path = ACTION_LOG_PATH, data_dir: Path = DATA_DIR) -> FastAPI:
    application = FastAPI(title="Alcovia Student Assistant Tools", lifespan=lifespan)
    application.state.data_dir = data_dir
    application.state.action_log_path = action_log_path
    application.include_router(router)
    application.add_exception_handler(RequestValidationError, request_validation_error)
    application.add_exception_handler(HTTPException, http_error)
    return application


app = create_app()
