from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from .access import ToolError, authorize
from .faq_search import search_faqs
from .schemas import TOOL_DEFINITIONS, ToolRequest, tool_catalogue
from .store import load_dataset
from . import tools


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.dataset = load_dataset()
    yield


app = FastAPI(title="Alcovia Student Assistant Tools", lifespan=lifespan)


@app.get("/tools")
def list_tools():
    return tool_catalogue()


READ_TOOLS = {
    "list_students": tools.list_students,
    "get_roadmap": tools.get_roadmap,
    "list_sessions": tools.list_sessions,
    "get_progress": tools.get_progress,
    "search_faqs": search_faqs,
}


def error_response(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


@app.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(error_response("invalid_request", "Invalid tool request. Check the request schema."))


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if exc.status_code == 404:
        code, message = "not_found", "This endpoint is unavailable."
    else:
        code, message = "invalid_request", "Invalid HTTP request. Check the request format."
    return JSONResponse(error_response(code, message), status_code=exc.status_code, headers=exc.headers)


@app.post("/tools/{tool_name}")
def call_tool(tool_name: str, payload: ToolRequest, request: Request):
    dataset = request.app.state.dataset
    try:
        caller = authorize(dataset, payload)
        if tool_name not in READ_TOOLS:
            raise ToolError("not_found", "This tool is unavailable.")
        _, schema = TOOL_DEFINITIONS[tool_name]
        args = schema.model_validate(payload.args)
        return {"ok": True, "data": READ_TOOLS[tool_name](dataset, caller, args)}
    except ValidationError:
        return error_response("invalid_request", "Invalid tool arguments. Check the argument schema.")
    except ToolError as error:
        return error_response(error.code, str(error))
