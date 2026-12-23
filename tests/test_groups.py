from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sys
import uuid

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from commerce import CommerceError
import groups


class Cursor:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class InviteConnection:
    def __init__(self, member):
        self.member = member
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params):
        if 'SELECT m.role,g.*' in sql:
            return Cursor(self.member)
        if 'INSERT INTO order_group_invites' in sql:
            self.params = params
            return Cursor()
        raise AssertionError(sql)


def test_invitation_uses_random_returned_secret_but_stores_only_hash(monkeypatch):
    owner = uuid.uuid4()
    group_id = uuid.uuid4()
    fake = InviteConnection({'id': group_id, 'role': 'owner', 'status': 'open'})
    monkeypatch.setattr(groups, 'connect', lambda: fake)
    moment = datetime(2026, 12, 23, tzinfo=timezone.utc)

    result = groups.create_invitation(owner, group_id, clock=lambda: moment)

    assert len(result['token']) >= 40
    assert result['expires_at'].startswith('2026-12-25')
    assert result['token'] not in fake.params
    assert fake.params[2] == hashlib.sha256(result['token'].encode()).hexdigest()
    assert fake.params[3] == owner


def test_non_owner_cannot_mint_group_invitation(monkeypatch):
    member = uuid.uuid4()
    group_id = uuid.uuid4()
    fake = InviteConnection({'id': group_id, 'role': 'member', 'status': 'open'})
    monkeypatch.setattr(groups, 'connect', lambda: fake)

    with pytest.raises(CommerceError, match='GROUP_OWNER_REQUIRED'):
        groups.create_invitation(member, group_id)
    assert fake.params is None


def test_group_snapshot_rejects_combined_budget_and_multiple_restaurants(monkeypatch):
    first = uuid.uuid4()
    second = uuid.uuid4()
    group_id = uuid.uuid4()
    group = {'id': group_id, 'owner_id': first, 'revision': 9,
             'budget_rupees': 500, 'city': 'Pune'}
    records = [
        {'user_id': first, 'dish_id': 'D-A', 'dish_name': 'Alpha', 'quantity': 1, 'price': 260,
         'prep_minutes': 12, 'restaurant_id': 'R-A', 'restaurant_name': 'A',
         'restaurant_lat': 18.5, 'restaurant_lng': 73.8, 'member_name': 'Alex'},
        {'user_id': second, 'dish_id': 'D-B', 'dish_name': 'Beta', 'quantity': 1, 'price': 260,
         'prep_minutes': 13, 'restaurant_id': 'R-A', 'restaurant_name': 'A',
         'restaurant_lat': 18.5, 'restaurant_lng': 73.8, 'member_name': 'Riya'},
    ]
    monkeypatch.setattr(groups, 'profile_row', lambda _conn, user, _lock: {
        'city': 'Pune', 'diet': 'veg', 'allergens': [], 'revision': 3})
    monkeypatch.setattr(groups, 'address_snapshot', lambda _conn, _profile: {
        'lat': 18.5, 'lng': 73.8, 'text': 'hidden', 'simulated': True})
    monkeypatch.setattr(groups, 'eta_minutes', lambda *_args: 42)
    validated = []
    monkeypatch.setattr(groups, 'validate_items',
                        lambda _conn, profile, quantities, limit, locked:
                        validated.append((profile, quantities, limit, locked)))

    class EmptyConnection:
        pass

    with pytest.raises(CommerceError, match='BUDGET_EXCEEDED'):
        groups._checked_snapshot(EmptyConnection(), group, records)
    assert len(validated) == 2
    group['budget_rupees'] = 600
    output = groups._checked_snapshot(EmptyConnection(), group, records)
    assert output['grand_total_rupees'] == 520
    assert output['estimated_delivery_minutes'] == 42
    assert output['checkout_available'] is False
    assert [item['selected_by_name'] for item in output['items']] == ['Alex', 'Riya']
    assert 'member_restrictions' not in output
    records[1]['restaurant_id'] = 'R-B'
    with pytest.raises(CommerceError, match='MULTIPLE_RESTAURANTS'):
        groups._checked_snapshot(EmptyConnection(), group, records)
