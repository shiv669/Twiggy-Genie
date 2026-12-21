"""Probe bearer identity across legacy session reuse through real HTTP."""
import asyncio
import json
import sys

import httpx
from mcp import Client

from mcp_smoke import Bearer

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:3013'


def issue():
    response = httpx.post(BASE + '/api/eval/token', json={'diet': 'veg', 'allergens': [],
        'city': 'Bengaluru', 'budget': 1000})
    response.raise_for_status()
    return response.json()['token']


def legacy_init(token):
    response = httpx.post(BASE + '/mcp', headers={'Authorization': 'Bearer '+token,
        'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'},
        json={'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-11-25', 'capabilities': {},
            'clientInfo': {'name': 'isolation-probe', 'version': '1'}}})
    assert response.status_code == 200
    return response.headers['Mcp-Session-Id']


def raw_call(token, session_id, tool, arguments=None):
    response = httpx.post(BASE + '/mcp', headers={'Authorization': 'Bearer '+token,
        'Mcp-Session-Id': session_id, 'MCP-Protocol-Version': '2025-11-25',
        'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'},
        json={'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
            'name': tool, 'arguments': arguments or {}}})
    assert response.status_code == 200, response.status_code
    body = response.json() if response.headers['content-type'].startswith('application/json') else json.loads(
        next(line[6:] for line in response.text.splitlines() if line.startswith('data: ')))
    return body['result']['structuredContent']


async def main():
    a, b = issue(), issue()
    async with Client(BASE+'/mcp', mode='legacy', auth=Bearer(a)) as first:
        cart_a = (await first.call_tool('view_cart')).structured_content['data']['cart_id']
        found = (await first.call_tool('search_restaurants', {'limit': 1})).structured_content
        dish = found['data']['items'][0]['dish']['id']
        assert (await first.call_tool('add_to_cart', {'dish_id': dish, 'quantity': 1})).structured_content['ok']
        preview = (await first.call_tool('preview_order')).structured_content['data']
        confirmation = preview['confirmation_id']
        session_a = legacy_init(a)
        b_cart = raw_call(b, session_a, 'view_cart')
        assert b_cart['data']['cart_id'] != cart_a and b_cart['data']['items'] == []
        denied = raw_call(b, session_a, 'place_order', {'confirmation_id': confirmation})
        assert denied['code'] == 'CONFIRMATION_NOT_OWNED'
        placed = (await first.call_tool('place_order', {'confirmation_id': confirmation})).structured_content
        assert placed['code'] == 'ORDER_PLACED'
        order_id = placed['data']['order_id']
        assert raw_call(b, session_a, 'track_order', {'order_id': order_id})['ok'] is False
        assert raw_call(b, session_a, 'cancel_order', {'order_id': order_id})['ok'] is False
        assert (await first.call_tool('track_order', {'order_id': order_id})).structured_content['ok']
        assert (await first.call_tool('cancel_order', {'order_id': order_id})).structured_content['ok']
    print(json.dumps({'legacy_protocol': '2025-11-25', 'cross_user_cart_read': 'rejected',
                      'cross_user_confirmation': 'rejected', 'cross_user_tracking': 'rejected',
                      'cross_user_cancellation': 'rejected', 'owner_access': 'preserved'}))


if __name__ == '__main__':
    asyncio.run(main())
