"""Render the cart UI in the official MCP Apps example host against local HTTP."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

import httpx
from mcp import Client

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_smoke import Bearer


async def main(base):
    response = httpx.post(base + '/api/eval/token', json={
        'diet': 'veg', 'allergens': [], 'city': 'Bengaluru', 'budget': 1000}, timeout=10)
    response.raise_for_status()
    token = response.json()['token']
    async with Client(base + '/mcp', mode='2026-07-28', auth=Bearer(token)) as client:
        found = (await client.call_tool('search_restaurants', {'budget': 1000, 'limit': 100})).structured_content
        candidates = found['data']['items']
        dish = next(row['dish']['id'] for row in candidates if row['dish']['price_rupees'] <= 1000)
        added = (await client.call_tool('add_to_cart', {'dish_id': dish, 'quantity': 1})).structured_content
        assert added['ok']
    environment = os.environ.copy()
    environment['TWIGGY_TEST_BEARER'] = token
    environment['TWIGGY_MCP_URL'] = base + '/mcp'
    subprocess.run(['node', 'scripts/mcp_apps_host_browser_smoke.mjs'],
                   cwd=Path(__file__).resolve().parents[1], env=environment, check=True)
    authoritative = httpx.get(base + '/api/cart', headers={'Authorization': 'Bearer ' + token}, timeout=10)
    authoritative.raise_for_status()
    cart = authoritative.json()
    assert len(cart['items']) == 1 and cart['items'][0]['quantity'] == 2
    print(json.dumps({'host_rendered': True, 'interactive_quantity_edit': True,
                      'authoritative_quantity': 2, 'checkout_not_called': True}))


if __name__ == '__main__':
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:3019'))
