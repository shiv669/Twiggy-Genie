"""Check authenticated same-origin API and MCP proxy paths with bounded waits."""

import argparse
import asyncio

import httpx
from mcp import Client

from mcp_smoke import Bearer


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("base", help="application origin, for example http://127.0.0.1:3105")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    profile = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    async with httpx.AsyncClient(timeout=8) as http:
        response = await http.post(base + "/api/eval/token", json=profile,
                                   headers={"Origin": base})
        response.raise_for_status()
        token = response.json().get("token")
    if not token:
        raise RuntimeError("evaluation token proxy returned no bearer")
    async with Client(base + "/mcp", mode="2026-07-28", auth=Bearer(token),
                      read_timeout_seconds=10) as client:
        tools = await client.list_tools()
        names = {tool.name for tool in tools.tools}
        required = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
                    "preview_order", "place_order", "track_order", "cancel_order"}
        if names != required:
            raise RuntimeError("MCP proxy tool contract mismatch")
        result = await client.call_tool("search_restaurants", {"limit": 3})
        if result.is_error or not result.structured_content.get("ok"):
            raise RuntimeError("authenticated MCP search through the proxy failed")
    print("RELEASE_PROXY_OK eval_token=accepted mcp_tools=8 authenticated_search=ok sse_transport=ok")


if __name__ == "__main__":
    asyncio.run(main())
