"""Opt-in tests that exercise group checkout against a disposable PostgreSQL DB."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import uuid

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import commerce
import groups
from db import connect

pytestmark = pytest.mark.skipif(
    os.getenv('TWIGGY_GROUP_DB_ACCEPTANCE') != '1',
    reason='set TWIGGY_GROUP_DB_ACCEPTANCE=1 only on a disposable seeded database')


def _user(city, diet, allergens):
    return commerce.create_user({
        'name': 'Group checkout test', 'city': city, 'diet': diet,
        'allergens': allergens, 'default_budget': 10000,
        'address': 'Disposable test location'}, evaluation=True)['user_id']


def _failure(code, action):
    with pytest.raises(commerce.CommerceError) as caught:
        action()
    assert caught.value.code.startswith(code)


def test_group_checkout_is_stale_safe_high_value_and_single_use():
    with connect() as conn:
        candidate = conn.execute(
            "SELECT d.id,r.city FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
            "WHERE r.is_open AND d.veg_type='veg' AND d.jain_friendly "
            "AND cardinality(d.allergens)=0 AND d.price BETWEEN 51 AND 2000 "
            "ORDER BY d.id LIMIT 1").fetchone()
    assert candidate, 'seed needs one open Jain-friendly vegetarian dish priced at least Rs 51'
    owner = _user(candidate['city'], 'veg', ['peanut'])
    member = _user(candidate['city'], 'jain', ['peanut'])
    outsider = _user(candidate['city'], 'veg', [])
    created = groups.create_group(owner, 100000)
    invite = groups.create_invitation(owner, created['group_id'])
    joined = groups.join_group(member, invite['token'])
    assert joined['group_id'] == created['group_id']
    _failure('GROUP_ACCESS_DENIED', lambda: groups.view_group(created['group_id'], outsider))

    dish_id = candidate['id']
    groups.mutate_group_item(created['group_id'], owner, 'add', dish_id, 1,
                             expected_revision=joined['revision'])
    state = groups.view_group(created['group_id'], member)
    groups.mutate_group_item(created['group_id'], member, 'add', dish_id, 1,
                             expected_revision=state['revision'])
    stale = groups.preview_group_order(owner, created['group_id'])
    before = groups.view_group(created['group_id'], member)
    changed = groups.mutate_group_item(created['group_id'], member, 'set', dish_id, 2,
                                       expected_revision=before['revision'])
    assert changed['revision'] == before['revision'] + 1
    _failure('CART_CHANGED', lambda: groups.place_group_order(owner, stale['confirmation_id']))

    profile_stale = groups.preview_group_order(owner, created['group_id'])
    commerce.update_profile(member, {'allergens': ['sesame']})
    _failure('PROFILE_CHANGED',
             lambda: groups.place_group_order(owner, profile_stale['confirmation_id']))
    membership_stale = groups.preview_group_order(owner, created['group_id'])
    second_invite = groups.create_invitation(owner, created['group_id'])
    groups.join_group(outsider, second_invite['token'])
    _failure('CART_CHANGED',
             lambda: groups.place_group_order(owner, membership_stale['confirmation_id']))

    after_join = groups.view_group(created['group_id'], owner)
    groups.mutate_group_item(created['group_id'], owner, 'set', dish_id, 20,
                             expected_revision=after_join['revision'])
    current = groups.view_group(created['group_id'], member)
    groups.mutate_group_item(created['group_id'], member, 'set', dish_id, 20,
                             expected_revision=current['revision'])
    review = groups.preview_group_order(owner, created['group_id'])
    assert review['preview']['grand_total_rupees'] > 2000
    _failure('HIGH_VALUE_CONFIRMATION_REQUIRED',
             lambda: groups.place_group_order(owner, review['confirmation_id']))
    _failure('TOTAL_MISMATCH', lambda: groups.acknowledge_group_high_value(
        owner, review['confirmation_id'], review['preview']['grand_total_rupees'] + 1))
    with connect() as conn:
        current = conn.execute(
            "SELECT status FROM order_groups WHERE id=%s", (created['group_id'],)).fetchone()
        unconsumed = conn.execute(
            "SELECT consumed_at FROM group_order_previews WHERE confirmation_hash=%s",
            (commerce.token_hash(review['confirmation_id']),)).fetchone()
    assert current['status'] == 'open'
    assert unconsumed['consumed_at'] is None
    high = groups.acknowledge_group_high_value(
        owner, review['confirmation_id'], review['preview']['grand_total_rupees'])

    def place():
        try:
            return groups.place_group_order(owner, review['confirmation_id'],
                                            high['high_value_confirmation_id'])
        except commerce.CommerceError as exc:
            return {'rejected': exc.code}

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(lambda _index: place(), range(8)))
    placed = [outcome for outcome in outcomes if outcome.get('status') == 'ORDER_PLACED']
    assert len(placed) == 1, outcomes
    assert sum(outcome.get('rejected', '').startswith('CONFIRMATION_CONSUMED')
               for outcome in outcomes) == 7, outcomes
    order = commerce.track_order(owner, placed[0]['order_id'])
    assert order['status'] == 'PLACED'
    assert order['total_rupees'] == review['preview']['grand_total_rupees']
    recovered = groups.group_order_by_operation(owner, review['operation_id'])
    assert recovered['order_id'] == order['order_id']
    assert groups.group_order_by_operation(member, review['operation_id'])['status'] == 'NOT_PLACED'
    with connect() as conn:
        count = conn.execute('SELECT count(*) AS n FROM orders WHERE group_id=%s',
                             (created['group_id'],)).fetchone()['n']
    assert count == 1
    with connect() as conn:
        persisted_quantity = conn.execute(
            "SELECT sum(i.quantity) AS quantity FROM order_items i JOIN orders o ON o.id=i.order_id "
            "WHERE o.group_id=%s", (created['group_id'],)).fetchone()['quantity']
    assert persisted_quantity == 40
    with connect() as conn:
        status = conn.execute("SELECT status FROM order_groups WHERE id=%s",
                              (created['group_id'],)).fetchone()['status']
    assert status == 'ordered'

    ordinary = groups.create_group(owner, 10000)
    groups.mutate_group_item(ordinary['group_id'], owner, 'add', dish_id, 1,
                             expected_revision=ordinary['revision'])
    ordinary_review = groups.preview_group_order(owner, ordinary['group_id'])
    assert ordinary_review['high_value_confirmation_required'] is False
    ordinary_order = groups.place_group_order(owner, ordinary_review['confirmation_id'])
    assert ordinary_order['status'] == 'ORDER_PLACED'
    assert ordinary_order['total_rupees'] <= 2000
