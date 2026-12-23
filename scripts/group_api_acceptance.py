"""Exercise shared-cart HTTP authorization against the running disposable API."""
import sys
import httpx


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main(base):
    client = httpx.Client(base_url=base, timeout=10)

    def fresh():
        reply = client.post('/api/eval/token', json={
            'diet': 'veg', 'allergens': [], 'city': 'Bengaluru', 'budget': 1000})
        require(reply.status_code == 200, 'evaluation user creation')
        token = reply.json()['token']
        return httpx.Client(base_url=base, timeout=10,
                            headers={'Authorization': f'Bearer {token}'})

    owner, member, outsider = fresh(), fresh(), fresh()
    created = owner.post('/api/groups', json={'budget_rupees': 1000})
    require(created.status_code == 200, 'owner creates group')
    group_id = created.json()['group_id']
    invite = owner.post(f'/api/groups/{group_id}/invitations', json={})
    require(invite.status_code == 200, 'owner creates invitation')
    token = invite.json()['token']
    joined = member.post('/api/groups/join', json={'token': token})
    require(joined.status_code == 200, 'member joins with own identity')
    require(outsider.get(f'/api/groups/{group_id}').status_code == 403,
            'unrelated user cannot read group')
    dishes = client.get('/api/catalogue/search', params={
        'city': 'Bengaluru', 'diet': 'veg', 'budget': 1000}).json()['items']
    require(bool(dishes), 'eligible catalogue candidate exists')
    selected = dishes[0]['dish']['id']
    mutation = member.post(f'/api/groups/{group_id}/items', json={
        'action': 'add', 'dish_id': selected, 'quantity': 1})
    require(mutation.status_code == 200, 'member adds own eligible item')
    snapshot = owner.get(f'/api/groups/{group_id}').json()
    require(len(snapshot['items']) == 1 and snapshot['items'][0]['selected_by_name'],
            'owner sees authoritative item and owner attribution')
    require(snapshot['checkout_available'] is False,
            'unintegrated group checkout is explicitly unavailable')
    require(member.post(f'/api/groups/{group_id}/invitations', json={}).status_code == 403,
            'member cannot issue invitations')
    revoked = owner.delete(f"/api/groups/{group_id}/invitations/{invite.json()['invitation_id']}")
    require(revoked.status_code == 200, 'owner revokes invitation')
    second = fresh()
    require(second.post('/api/groups/join', json={'token': token}).status_code == 404,
            'revoked invitation cannot be reused')
    require(member.delete(f'/api/groups/{group_id}/members/me').status_code == 200,
            'member can leave')
    require(member.get(f'/api/groups/{group_id}').status_code == 403,
            'left member loses access')
    print('group API acceptance: 12 checks passed; 3 isolated users; checkout remains unavailable')


if __name__ == '__main__':
    main(sys.argv[1])
