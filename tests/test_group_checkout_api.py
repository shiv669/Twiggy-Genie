import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import server


def test_group_checkout_routes_use_authenticated_owner_and_strict_inputs(monkeypatch):
    owner = 'authenticated-owner'
    seen = []

    def preview(user_id, group_id):
        seen.append(('preview', user_id, group_id))
        return {'confirmation_id': 'opaque-preview', 'checkout_available': True}

    def acknowledge(user_id, confirmation_id, total):
        seen.append(('acknowledge', user_id, confirmation_id, total))
        return {'high_value_confirmation_id': 'opaque-extra',
                'acknowledged_total_rupees': total}

    def place(user_id, confirmation_id, extra):
        seen.append(('place', user_id, confirmation_id, extra))
        return {'status': 'ORDER_PLACED', 'order_id': 'order-1'}

    def lookup(user_id, operation_id):
        seen.append(('lookup', user_id, operation_id))
        return {'status': 'PLACED', 'order_id': 'order-1'}

    monkeypatch.setattr(server, 'preview_group_order', preview)
    monkeypatch.setattr(server, 'acknowledge_group_high_value', acknowledge)
    monkeypatch.setattr(server, 'place_group_order', place)
    monkeypatch.setattr(server, 'group_order_by_operation', lookup)
    try:
        with TestClient(server.app) as client:
            assert client.post('/api/groups/group-1/preview').status_code == 401
            assert client.post('/api/group-orders/high-value-confirmation', json={
                'confirmation_id': 'preview', 'acknowledged_total_rupees': 2401}).status_code == 401
            assert client.post('/api/group-orders/place', json={
                'confirmation_id': 'preview'}).status_code == 401
            assert client.get('/api/group-orders/operations/op-1').status_code == 401
            server.app.dependency_overrides[server.current_auth] = lambda: (owner, 'test-token')
            reviewed = client.post('/api/groups/group-1/preview')
            assert reviewed.status_code == 200
            assert reviewed.json()['confirmation_id'] == 'opaque-preview'
            acknowledged = client.post('/api/group-orders/high-value-confirmation', json={
                'confirmation_id': 'opaque-preview', 'acknowledged_total_rupees': 2401})
            assert acknowledged.status_code == 200
            placed = client.post('/api/group-orders/place', json={
                'confirmation_id': 'opaque-preview',
                'high_value_confirmation_id': 'opaque-extra'})
            assert placed.status_code == 200
            assert placed.json()['status'] == 'ORDER_PLACED'
            recovered = client.get('/api/group-orders/operations/op-1')
            assert recovered.status_code == 200 and recovered.json()['status'] == 'PLACED'
            assert client.post('/api/group-orders/place', json={
                'confirmation_id': 'opaque-preview', 'owner_id': 'victim'}).status_code == 422
    finally:
        server.app.dependency_overrides.pop(server.current_auth, None)

    assert seen == [
        ('preview', owner, 'group-1'),
        ('acknowledge', owner, 'opaque-preview', 2401),
        ('place', owner, 'opaque-preview', 'opaque-extra'),
        ('lookup', owner, 'op-1'),
    ]
