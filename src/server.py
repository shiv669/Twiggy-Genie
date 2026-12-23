import os
import threading
import time
from contextlib import asynccontextmanager
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import psycopg
from pydantic import BaseModel, ConfigDict, Field, field_validator

from api import parse_request, search
from commerce import (CommerceError, authenticate, cancel_order, confirm_high_value,
                      create_user, get_profile, login, logout, mutate_cart, place_order,
                      preview_order, track_order, update_profile, view_cart)
from db import rows
from mcp_server import BearerMCP, mcp
from mcp.server.transport_security import TransportSecuritySettings
from genie import router as genie_router
from groups import (create_group, create_invitation, join_group, list_groups,
                    list_members, leave_group, mutate_group_item, remove_member,
                    revoke_invitation, view_group, preview_group_order,
                    acknowledge_group_high_value, place_group_order,
                    group_order_by_operation)


hosts = [entry.strip() for entry in os.getenv('MCP_ALLOWED_HOSTS', '').split(',') if entry.strip()]
origins = [entry.strip() for entry in os.getenv('MCP_ALLOWED_ORIGINS', '').split(',') if entry.strip()]
security = TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins) if hosts else None
mcp_http = mcp.streamable_http_app(streamable_http_path='/mcp', max_request_body_size=16384,
                                   session_idle_timeout=300, max_sessions=2000,
                                   transport_security=security, host='0.0.0.0' if hosts else '127.0.0.1')


@asynccontextmanager
async def lifespan(_):
    async with mcp_http.router.lifespan_context(mcp_http):
        yield


production = os.getenv('TWIGGY_ENV') == 'production'
app = FastAPI(title='Twiggy Commerce API', version='0.3.0', lifespan=lifespan,
              docs_url=None if production else '/docs',
              redoc_url=None if production else '/redoc',
              openapi_url=None if production else '/openapi.json')
genie_origins = [entry.strip() for entry in os.getenv('GENIE_ALLOWED_ORIGINS', '').split(',') if entry.strip()]
if genie_origins:
    app.add_middleware(CORSMiddleware, allow_origins=genie_origins, allow_credentials=False,
                       allow_methods=['GET', 'POST', 'PATCH', 'DELETE', 'OPTIONS'],
                       allow_headers=['Authorization', 'Content-Type', 'Last-Event-ID',
                                       'MCP-Protocol-Version', 'MCP-Session-Id'],
                       expose_headers=['MCP-Protocol-Version', 'MCP-Session-Id'])
attempts = defaultdict(deque)
attempt_lock = threading.Lock()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class ProfileInput(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(min_length=1, max_length=100)
    address: str | None = Field(default=None, max_length=500)
    lat: float | int | None = Field(default=None, ge=-90, le=90)
    lng: float | int | None = Field(default=None, ge=-180, le=180)
    diet: str
    allergens: list[str] = Field(default_factory=list, max_length=20)
    default_budget: int | None = Field(default=None, ge=0, le=100000)


class RegisterInput(ProfileInput):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)


class LoginInput(StrictModel):
    email: str
    password: str


class ProfilePatch(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    address: str | None = Field(default=None, max_length=500)
    lat: float | int | None = Field(default=None, ge=-90, le=90)
    lng: float | int | None = Field(default=None, ge=-180, le=180)
    diet: str | None = None
    allergens: list[str] | None = Field(default=None, max_length=20)
    default_budget: int | None = Field(default=None, ge=0, le=100000)


class EvalInput(StrictModel):
    diet: str
    allergens: list[str] = Field(max_length=20)
    city: str = Field(min_length=1, max_length=100)
    budget: int = Field(ge=0, le=100000)


class AddItem(StrictModel):
    dish_id: str = Field(min_length=1, max_length=30)
    quantity: int = Field(ge=1, le=20)
    budget: int | None = Field(default=None, ge=0, le=100000)


class SetItem(StrictModel):
    quantity: int = Field(ge=1, le=20)
    budget: int | None = Field(default=None, ge=0, le=100000)


class ReplaceItem(StrictModel):
    old_dish_id: str = Field(min_length=1, max_length=30)
    new_dish_id: str = Field(min_length=1, max_length=30)
    quantity: int = Field(ge=1, le=20)
    budget: int | None = Field(default=None, ge=0, le=100000)


class BudgetInput(StrictModel):
    budget: int = Field(ge=0, le=100000)


class PlaceInput(StrictModel):
    confirmation_id: str | None = Field(default=None, max_length=200)
    high_value_confirmation_id: str | None = Field(default=None, max_length=200)


class HighValueInput(StrictModel):
    confirmation_id: str = Field(min_length=1, max_length=200)
    acknowledged_total_rupees: int = Field(ge=2001, le=100000)


class GroupCreateInput(StrictModel):
    budget_rupees: int | None = Field(default=None, ge=0, le=100000)


class GroupJoinInput(StrictModel):
    token: str = Field(min_length=32, max_length=128)


class GroupItemInput(StrictModel):
    action: str
    dish_id: str | None = Field(default=None, min_length=1, max_length=30)
    quantity: int | None = Field(default=None, ge=1, le=20)
    old_dish_id: str | None = Field(default=None, min_length=1, max_length=30)
    expected_revision: int | None = Field(default=None, ge=1)

    @field_validator('action')
    @classmethod
    def validate_action(cls, value):
        if value not in {'add', 'set', 'remove', 'replace', 'clear_mine'}:
            raise ValueError('unsupported group item action')
        return value


class GroupHighValueInput(StrictModel):
    confirmation_id: str = Field(min_length=1, max_length=200)
    acknowledged_total_rupees: int = Field(ge=2001, le=100000)


class GroupPlaceInput(StrictModel):
    confirmation_id: str = Field(min_length=1, max_length=200)
    high_value_confirmation_id: str | None = Field(default=None, min_length=1, max_length=200)


def current_auth(authorization: Annotated[str | None, Header()] = None):
    if not authorization or not authorization.startswith('Bearer '):
        raise CommerceError('UNAUTHORIZED',401)
    token = authorization[7:]
    return authenticate(token), token


Auth = Annotated[tuple, Depends(current_auth)]


@app.exception_handler(CommerceError)
async def commerce_error(_, exc):
    code, _, order_id = exc.code.partition(':')
    value = {'code':code}
    if order_id:
        value['order_id'] = order_id
    return JSONResponse(status_code=exc.status, content=value)


@app.exception_handler(RequestValidationError)
async def validation_error(_, exc):
    fields = ['.'.join(str(part) for part in issue['loc']) for issue in exc.errors()]
    return JSONResponse(status_code=422,content={'code':'INVALID_INPUT','fields':fields})


@app.middleware('http')
async def limits(request: Request, call_next):
    if request.method in ('POST','PATCH','PUT'):
        try:
            if int(request.headers.get('content-length','0')) > 16384:
                return JSONResponse(status_code=413,content={'code':'REQUEST_TOO_LARGE'})
        except ValueError:
            return JSONResponse(status_code=400,content={'code':'INVALID_CONTENT_LENGTH'})
        body = await request.body()
        if len(body) > 16384:
            return JSONResponse(status_code=413,content={'code':'REQUEST_TOO_LARGE'})
    if request.url.path in ('/api/eval/token','/api/auth/register','/api/auth/login'):
        ip = request.client.host if request.client else 'unknown'
        key = (ip,request.url.path)
        now = time.monotonic()
        with attempt_lock:
            window = attempts[key]
            while window and window[0] < now-60:
                window.popleft()
            limit = 120 if request.url.path == '/api/eval/token' else 30 if request.url.path == '/api/auth/register' else 20
            if len(window) >= limit:
                return JSONResponse(status_code=429,content={'code':'RATE_LIMITED'})
            window.append(now)
    return await call_next(request)


@app.get('/health')
def health():
    try:
        return {'status':'ok','database':'postgresql','restaurant_count':len(rows('restaurants'))}
    except (psycopg.Error, OSError, RuntimeError):
        return JSONResponse(status_code=503, content={'status':'unavailable'})


@app.get('/ready')
def ready():
    try:
        count = len(rows('restaurants'))
    except (psycopg.Error, OSError, RuntimeError):
        return JSONResponse(status_code=503, content={'status':'unavailable'})
    return {'status':'ready','restaurant_count':count}


@app.get('/api/catalogue/search')
def catalogue_search(request: Request):
    try:
        criteria = parse_request(request.url.query)
        items = search(criteria)
    except ValueError as exc:
        raise CommerceError(str(exc),400)
    return {'count':len(items),'items':items,'rejection_reason':None if items else 'NO_MATCHING_DISH'}


@app.get('/api/restaurants/{restaurant_id}/menu')
def menu(restaurant_id: str, request: Request):
    if restaurant_id not in {r['id'] for r in rows('restaurants')}:
        raise CommerceError('RESTAURANT_NOT_FOUND',404)
    try:
        criteria = parse_request(request.url.query)
        items = search(criteria,restaurant_id)
    except ValueError as exc:
        raise CommerceError(str(exc),400)
    return {'restaurant_id':restaurant_id,'count':len(items),'items':items,
            'rejection_reason':None if items else 'NO_MATCHING_DISH'}


@app.post('/api/auth/register')
def register(data: RegisterInput):
    fields = data.model_dump(exclude={'email','password'})
    return create_user(fields,data.email,data.password)


@app.post('/api/auth/login')
def login_route(data: LoginInput):
    return login(data.email,data.password)


@app.post('/api/auth/logout')
def logout_route(auth: Auth):
    return logout(*auth)


@app.get('/api/profile')
def profile_route(auth: Auth):
    return get_profile(auth[0])


@app.patch('/api/profile')
def profile_update(data: ProfilePatch, auth: Auth):
    return update_profile(auth[0],data.model_dump(exclude_unset=True))


@app.post('/api/eval/token')
def eval_token(data: EvalInput):
    created = create_user({'name':'Evaluation user','city':data.city,'diet':data.diet,
                           'allergens':data.allergens,'default_budget':data.budget},evaluation=True)
    return {'token':created['token']}


@app.get('/api/cart')
def cart_route(auth: Auth):
    return view_cart(auth[0])


@app.post('/api/cart/items')
def add_item(data: AddItem, auth: Auth):
    return mutate_cart(auth[0],'add',data.dish_id,data.quantity,budget=data.budget)


@app.patch('/api/cart/items/{dish_id}')
def set_item(dish_id: str, data: SetItem, auth: Auth):
    return mutate_cart(auth[0],'set',dish_id,data.quantity,budget=data.budget)


@app.delete('/api/cart/items/{dish_id}')
def remove_item(dish_id: str, auth: Auth):
    return mutate_cart(auth[0],'remove',dish_id)


@app.post('/api/cart/replace')
def replace_item(data: ReplaceItem, auth: Auth):
    return mutate_cart(auth[0],'replace',data.new_dish_id,data.quantity,data.old_dish_id,data.budget)


@app.delete('/api/cart')
def clear_cart(auth: Auth):
    return mutate_cart(auth[0],'clear')


@app.put('/api/cart/budget')
def cart_budget(data: BudgetInput, auth: Auth):
    return mutate_cart(auth[0],'budget',budget=data.budget)


@app.post('/api/orders/preview')
def preview_route(auth: Auth):
    return preview_order(auth[0])


@app.post('/api/orders/high-value-confirmation')
def high_value_route(data: HighValueInput, auth: Auth):
    return confirm_high_value(auth[0],data.confirmation_id,data.acknowledged_total_rupees)


@app.post('/api/orders/place')
def place_route(data: PlaceInput, auth: Auth):
    return place_order(auth[0],data.confirmation_id,data.high_value_confirmation_id)


@app.get('/api/orders/{order_id}')
def track_route(order_id: str, auth: Auth):
    return track_order(auth[0],order_id)


@app.post('/api/orders/{order_id}/cancel')
def cancel_route(order_id: str, auth: Auth):
    return cancel_order(auth[0],order_id)


@app.post('/api/groups')
def group_create(data: GroupCreateInput, auth: Auth):
    return create_group(auth[0], data.budget_rupees)


@app.get('/api/groups')
def group_list(auth: Auth):
    return {'items': list_groups(auth[0])}


@app.post('/api/groups/join')
def group_join(data: GroupJoinInput, auth: Auth):
    return join_group(auth[0], data.token)


@app.post('/api/groups/{group_id}/invitations')
def group_invite(group_id: str, auth: Auth):
    return create_invitation(auth[0], group_id)


@app.delete('/api/groups/{group_id}/invitations/{invitation_id}')
def group_invite_revoke(group_id: str, invitation_id: str, auth: Auth):
    return revoke_invitation(auth[0], group_id, invitation_id)


@app.get('/api/groups/{group_id}')
def group_view(group_id: str, auth: Auth):
    return view_group(group_id, auth[0])


@app.get('/api/groups/{group_id}/members')
def group_members(group_id: str, auth: Auth):
    return {'items': list_members(group_id, auth[0])}


@app.post('/api/groups/{group_id}/items')
def group_item(group_id: str, data: GroupItemInput, auth: Auth):
    return mutate_group_item(group_id, auth[0], **data.model_dump())


@app.post('/api/groups/{group_id}/preview')
def group_preview(group_id: str, auth: Auth):
    return preview_group_order(auth[0], group_id)


@app.post('/api/group-orders/high-value-confirmation')
def group_high_value(data: GroupHighValueInput, auth: Auth):
    return acknowledge_group_high_value(
        auth[0], data.confirmation_id, data.acknowledged_total_rupees)


@app.post('/api/group-orders/place')
def group_place(data: GroupPlaceInput, auth: Auth):
    return place_group_order(auth[0], data.confirmation_id, data.high_value_confirmation_id)


@app.get('/api/group-orders/operations/{operation_id}')
def group_operation(operation_id: str, auth: Auth):
    return group_order_by_operation(auth[0], operation_id)


@app.delete('/api/groups/{group_id}/members/me')
def group_leave(group_id: str, auth: Auth):
    return leave_group(group_id, auth[0])


@app.delete('/api/groups/{group_id}/members/{member_id}')
def group_remove_member(group_id: str, member_id: str, auth: Auth):
    return remove_member(auth[0], group_id, member_id)


app.include_router(genie_router)
app.mount('/', BearerMCP(mcp_http))
