import asyncio
from contextlib import asynccontextmanager

import httpx


@asynccontextmanager
async def api_client(app):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client


async def call_tool(client, tool, caller_id, role, args):
    response = await client.post(f"/tools/{tool}", json={"caller_id": caller_id, "role": role, "args": args})
    return response.json()


def call_single(app, tool, caller_id, role, args):
    async def send():
        async with api_client(app) as client:
            return await call_tool(client, tool, caller_id, role, args)
    return asyncio.run(send())
