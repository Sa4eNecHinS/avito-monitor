import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ..config import MCPConfig


class AvitoMCPClient:
    ALLOWED_TOOLS = frozenset(
        {
            "avito_search",
            "avito_get_item_details",
        }
    )

    def __init__(self, session: ClientSession):
        self._session = session

    async def _call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        if name not in self.ALLOWED_TOOLS:
            raise ValueError(f"Tool not allowed: {name}")

        result = await self._session.call_tool(
            name,
            arguments=arguments,
        )

        if result.is_error:
            raise RuntimeError(result.content)

        data = json.loads(result.structured_content["result"])

        if "error" in data:
            raise RuntimeError(data["error"])

        return data

    async def search(
        self,
        query: str,
        location: str = "all",
        price_min: int | None = None,
        price_max: int | None = None,
        sort: str = "default",
        limit: int = 20,
    ) -> dict[str, Any]:
        return await self._call_tool(
            "avito_search",
            {
                "query": query,
                "location": location,
                "price_min": price_min,
                "price_max": price_max,
                "sort": sort,
                "limit": limit,
            },
        )

    async def get_item_details(
        self,
        url: str,
    ) -> dict[str, Any]:
        return await self._call_tool(
            "avito_get_item_details",
            {"url": url},
        )


@asynccontextmanager
async def connect_mcp(config: MCPConfig) -> AsyncIterator[AvitoMCPClient]:
    server_params = StdioServerParameters(
        command=config.command,
        args=config.args,
        env=config.env,
    )
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield AvitoMCPClient(session)
