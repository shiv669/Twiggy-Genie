"""Transport authorization probes against the running MCP server and real DB."""
import json
import sys
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, 'src')
from commerce import token_hash
from db import connect

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:3013'
HEADERS = {'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'}


def new_token():
    reply = httpx.post(BASE + '/api/eval/token', json={'diet': 'veg', 'allergens': [],
        'city': 'Bengaluru', 'budget': 1000})
    reply.raise_for_status()
    return reply.json()['token']


def post(method, token=None, session=None, version='2026-07-28', request_id=1):
    headers = dict(HEADERS)
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if session:
        headers['Mcp-Session-Id'] = session
    if version:
        headers['MCP-Protocol-Version'] = version
    params = {'protocolVersion': '2025-11-25', 'capabilities': {},
              'clientInfo': {'name': 'security-probe', 'version': '1'}} if method == 'initialize' else {}
    if version == '2026-07-28':
        headers['MCP-Method'] = method
        params['_meta'] = {'io.modelcontextprotocol/protocolVersion': version,
                           'io.modelcontextprotocol/clientCapabilities': {},
                           'io.modelcontextprotocol/clientInfo': {'name': 'security-probe', 'version': '1'}}
    return httpx.post(BASE + '/mcp', headers=headers, json={'jsonrpc': '2.0', 'id': request_id,
        'method': method, 'params': params}, timeout=15)


def structured(reply):
    body = reply.json() if reply.headers['content-type'].startswith('application/json') else json.loads(
        next(line[6:] for line in reply.text.splitlines() if line.startswith('data: ')))
    return body['result']['structuredContent']


first, second = new_token(), new_token()
assert post('tools/list').status_code == 401
assert post('tools/list', 'invalid').status_code == 401
valid = post('tools/list', first)
assert valid.status_code == 200, (valid.status_code, valid.text[:300])

with connect() as conn:
    conn.execute('UPDATE auth_sessions SET expires_at=%s WHERE token_hash=%s',
                 (datetime.now(timezone.utc)-timedelta(seconds=1), token_hash(first)))
assert post('tools/list', first).status_code == 401
with connect() as conn:
    conn.execute('UPDATE auth_sessions SET revoked_at=%s WHERE token_hash=%s',
                 (datetime.now(timezone.utc), token_hash(second)))
assert post('tools/list', second).status_code == 401

a, b = new_token(), new_token()
initialized = post('initialize', a, version=None)
assert initialized.status_code == 200, initialized.text
sid = initialized.headers['Mcp-Session-Id']
left = post('tools/list', a, sid, '2025-11-25', 2)
assert left.status_code == 200
headers = dict(HEADERS, Authorization='Bearer '+b, **{'Mcp-Session-Id': sid,
    'MCP-Protocol-Version': '2025-11-25'})
reply = httpx.post(BASE+'/mcp', headers=headers, json={'jsonrpc': '2.0', 'id': 3,
    'method': 'tools/call', 'params': {'name': 'view_cart', 'arguments': {}}})
assert reply.status_code == 200, reply.text
observed = structured(reply)
with connect() as conn:
    expected = conn.execute('SELECT c.id FROM carts c JOIN auth_sessions s ON s.user_id=c.user_id WHERE s.token_hash=%s AND c.status=%s',
                            (token_hash(b), 'active')).fetchone()
assert observed['ok'] and observed['data']['restrictions']['diet'] == 'veg'
assert observed['data']['cart_id'] == str(expected['id'])
assert post('tools/list', session=sid, version='2025-11-25').status_code == 401
print(json.dumps({'missing': 401, 'invalid': 401, 'expired': 401, 'revoked': 401,
                  'legacy_session_without_bearer': 401, 'legacy_session_with_second_bearer': reply.status_code,
                  'second_user_cart_verified': True}))
