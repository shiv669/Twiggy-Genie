import asyncio
import json
import sys

import httpx
import httpx2
from mcp import Client


class Bearer(httpx2.Auth):
    def __init__(self, token):
        self.token = token

    def auth_flow(self, request):
        request.headers['Authorization'] = 'Bearer ' + self.token
        yield request


async def main():
    base = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:3013'
    with httpx.Client(base_url=base) as http:
        response = http.post('/api/eval/token', json={'diet': 'veg', 'allergens': [],
            'city': 'Bengaluru', 'budget': 1000})
        response.raise_for_status()
        token = response.json()['token']
    for mode in ('2026-07-28', 'legacy'):
        async with Client(base + '/mcp', mode=mode, auth=Bearer(token)) as client:
            listing = await client.list_tools()
            names = [tool.name for tool in listing.tools]
            result = await client.call_tool('search_restaurants', {'limit': 2})
            print(json.dumps({'mode': mode, 'protocol': client.protocol_version,
                              'tools': names, 'search': result.structured_content}, default=str))


if __name__ == '__main__':
    asyncio.run(main())
