from contextlib import asynccontextmanager

from fastapi import FastAPI

from .schemas import tool_catalogue
from .store import load_dataset


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.dataset = load_dataset()
    yield


app = FastAPI(title="Alcovia Student Assistant Tools", lifespan=lifespan)


@app.get("/tools")
def list_tools():
    return tool_catalogue()
