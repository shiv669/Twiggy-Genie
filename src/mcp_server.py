"""Authenticated MCP transport adapters for the authoritative commerce domain."""
import json
import logging
from pathlib import Path
import time
import uuid
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.utilities.func_metadata import UntitledJsonSchema
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from api import search
from commerce import (CommerceError, authenticate, cancel_order as cancel_order_domain, confirm_high_value,
                      get_profile, mutate_cart, place_order as commerce_place_order,
                      preview_order as commerce_preview_order, track_order as commerce_track_order,
                      track_order_by_operation as commerce_track_operation,
                      view_cart as commerce_view_cart)
from db import rows
from domain import canonical_allergens


logger = logging.getLogger('twiggy.mcp')
apps = Apps()
cart_html = Path(__file__).with_name('mcp_apps').joinpath('cart.html')
apps.add_html_resource('ui://twiggy/cart.html', cart_html.read_text(encoding='utf-8'),
                       name='Twiggy Genie cart', title='Your cart',
                       description='Review authoritative cart items and make validated quantity edits.',
                       csp=ResourceCsp(connectDomains=[], resourceDomains=[], frameDomains=[], baseUriDomains=[]))
mcp = MCPServer('Twiggy Genie', version='0.3.0', instructions=(
    'Catalogue exploration does not mutate a cart. All orders are simulated. '
    'A preview is not authorization to place an order. Never infer consent from a request to find food.'),
    extensions=[apps])


class Outcome(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ok: bool
    code: str
    data: dict | None = None
    next_action: str | None = None
    request_id: str


def identity(ctx: Context):
    headers = ctx.headers or {}
    authorization = headers.get('authorization') or headers.get('Authorization') or ''
    if not authorization.startswith('Bearer '):
        raise CommerceError('UNAUTHORIZED', 401)
    return authenticate(authorization[7:])


def execute(ctx: Context, tool: str, operation, *, mutation=False):
    started = time.perf_counter()
    request_id = uuid.uuid4().hex
    code = 'INTERNAL_ERROR'
    before = after = None
    try:
        user_id = identity(ctx)
        if mutation:
            before = commerce_view_cart(user_id)['revision']
        payload = operation(user_id)
        if mutation:
            after = payload.get('revision') if isinstance(payload, dict) else None
        code = payload.get('status', 'OK') if isinstance(payload, dict) else 'OK'
        return Outcome(ok=True, code=code, data=payload, request_id=request_id)
    except CommerceError as exc:
        code = exc.code.split(':', 1)[0]
        followup = {
            'CART_CHANGED': 'Read the cart and retry with its new revision.',
            'PROFILE_CHANGED': 'Review the profile and create a new preview.',
            'PRICE_CHANGED': 'Review the new price and create a new preview.',
            'CONFIRMATION_EXPIRED': 'Create and review a new preview.',
            'HIGH_VALUE_CONFIRMATION_REQUIRED': 'Acknowledge the exact reviewed total through place_order.',
            'BUDGET_EXCEEDED': 'Choose a cheaper basket or explicitly revise the spending limit.',
            'MULTIPLE_RESTAURANTS': 'Choose one restaurant or clear the cart explicitly.',
        }.get(code)
        data = {'order_id': exc.code.split(':', 1)[1]} if ':' in exc.code else None
        return Outcome(ok=False, code=code, data=data, next_action=followup, request_id=request_id)
    except (ValueError, TypeError):
        code = 'INVALID_INPUT'
        return Outcome(ok=False, code=code, request_id=request_id)
    except Exception:
        logger.error('MCP operation failed: %s', tool)
        return Outcome(ok=False, code=code, request_id=request_id)
    finally:
        logger.info(json.dumps({'request_id': request_id, 'tool': tool, 'outcome': code,
                                'duration_ms': round((time.perf_counter()-started)*1000, 2),
                                'cart_revision_before': before, 'cart_revision_after': after,
                                'mutation_committed': None if tool == 'track_order' else bool(mutation and code in ('OK', 'ORDER_PLACED', 'CANCELLED')),
                                'database_mutations': None if mutation else 0}))


def criteria_for(user_id, *, quantity=1, budget=None, max_spice=None, min_rating=None,
                 cuisine=None, max_prep_minutes=None, max_eta_minutes=None,
                 exclude_allergens=None):
    profile = get_profile(user_id)
    excluded = set(profile['allergens'])
    if exclude_allergens:
        excluded.update(canonical_allergens(exclude_allergens))
    criteria = {'city': profile['city'], 'diet': profile['diet'], 'allergens': sorted(excluded),
                'quantity': quantity}
    if profile.get('lat') is not None and profile.get('lng') is not None:
        criteria['lat'], criteria['lng'] = profile['lat'], profile['lng']
    profile_budget = profile.get('default_budget')
    if budget is not None or profile_budget is not None:
        criteria['budget'] = budget if budget is not None else profile_budget
    for key, value in {'max_spice': max_spice, 'min_rating': min_rating, 'cuisine': cuisine,
                       'max_prep_minutes': max_prep_minutes, 'max_eta_minutes': max_eta_minutes}.items():
        if value is not None:
            criteria[key] = value
    return criteria


def explore(user_id, restaurant_id=None, **options):
    limit = options.pop('limit')
    offset = options.pop('offset')
    restaurants = {r['id']: r for r in rows('restaurants')}
    if restaurant_id and restaurant_id not in restaurants:
        raise CommerceError('RESTAURANT_NOT_FOUND', 404)
    criteria = criteria_for(user_id, **options)
    candidates = search(criteria, restaurant_id)
    page = candidates[offset:offset+limit]
    reason = None
    if not candidates:
        selected = restaurants.get(restaurant_id)
        if selected and not selected['is_open']:
            reason = 'RESTAURANT_CLOSED'
        elif selected and selected['city'] != criteria['city']:
            reason = 'CITY_MISMATCH'
        else:
            reason = 'NO_MATCHING_DISH'
    return {'items': page, 'total_count': len(candidates), 'offset': offset, 'limit': limit,
            'has_more': offset+limit < len(candidates),
            'rejection_reason': reason,
            'applicable_constraints': criteria}


Read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
Write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
Destructive = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)


@mcp.tool(annotations=Read)
def search_restaurants(ctx: Context,
                       restaurant_id: Annotated[str | None, Field(min_length=1, max_length=64)] = None,
                       quantity: Annotated[int, Field(ge=1, le=20)] = 1,
                       budget: Annotated[int | None, Field(ge=0, le=100000)] = None,
                       max_spice: Annotated[int | None, Field(ge=0, le=5)] = None,
                       min_rating: Annotated[float | None, Field(ge=0, le=5)] = None,
                       cuisine: Annotated[str | None, Field(min_length=1, max_length=100)] = None,
                       max_prep_minutes: Annotated[int | None, Field(ge=0, le=1000)] = None,
                       max_eta_minutes: Annotated[int | None, Field(ge=0, le=1000)] = None,
                       exclude_allergens: Annotated[list[str] | None, Field(max_length=20)] = None,
                       limit: Annotated[int, Field(ge=1, le=100)] = 25,
                       offset: Annotated[int, Field(ge=0, le=3000)] = 0) -> Outcome:
    """Read eligible dishes across restaurants without changing the cart. Filter and page candidates; total_count distinguishes empty results from page exhaustion."""
    return execute(ctx, 'search_restaurants', lambda uid: explore(uid, restaurant_id, quantity=quantity,
        budget=budget, max_spice=max_spice, min_rating=min_rating, cuisine=cuisine,
        max_prep_minutes=max_prep_minutes, max_eta_minutes=max_eta_minutes,
        exclude_allergens=exclude_allergens, limit=limit, offset=offset))


@mcp.tool(annotations=Read)
def get_menu(ctx: Context, restaurant_id: Annotated[str, Field(min_length=1, max_length=64)], quantity: Annotated[int, Field(ge=1, le=20)] = 1,
             budget: Annotated[int | None, Field(ge=0, le=100000)] = None,
             max_spice: Annotated[int | None, Field(ge=0, le=5)] = None,
             exclude_allergens: Annotated[list[str] | None, Field(max_length=20)] = None,
             limit: Annotated[int, Field(ge=1, le=100)] = 25,
             offset: Annotated[int, Field(ge=0, le=3000)] = 0) -> Outcome:
    """Read one restaurant's eligible menu by ID. This does not edit the cart; use search_restaurants to compare other restaurants."""
    return execute(ctx, 'get_menu', lambda uid: explore(uid, restaurant_id, quantity=quantity,
        budget=budget, max_spice=max_spice, exclude_allergens=exclude_allergens, limit=limit, offset=offset))


@mcp.tool(annotations=Write)
def add_to_cart(ctx: Context, dish_id: Annotated[str | None, Field(min_length=1, max_length=64)] = None,
                quantity: Annotated[int | None, Field(ge=1, le=20)] = None,
                action: Literal['add', 'set', 'remove', 'replace', 'clear', 'budget'] = 'add',
                old_dish_id: Annotated[str | None, Field(min_length=1, max_length=64)] = None,
                budget: Annotated[int | None, Field(ge=0, le=100000)] = None,
                expected_revision: Annotated[int | None, Field(ge=0)] = None) -> Outcome:
    """Mutate the authoritative single-restaurant cart. Default adds dish_id/quantity. set changes quantity; remove deletes dish_id; replace atomically swaps old_dish_id for dish_id; clear empties; budget sets an explicit limit. Rejections preserve cart and revision. For stale decisions pass expected_revision."""
    def operation(uid):
        if action in ('add', 'set', 'replace') and (not dish_id or quantity is None):
            raise CommerceError('INVALID_INPUT', 400)
        if action == 'remove' and not dish_id or action == 'replace' and not old_dish_id:
            raise CommerceError('INVALID_INPUT', 400)
        return mutate_cart(uid, action, dish_id, quantity, old_dish_id, budget, expected_revision)
    return execute(ctx, 'add_to_cart', operation, mutation=True)


@apps.tool(resource_uri='ui://twiggy/cart.html', name='view_cart', title='View cart',
            description='Read the authenticated user’s authoritative cart, exact total, restaurant, delivery estimate, restrictions and revision. This does not change state. In MCP Apps hosts, the same result opens a cart view with validated quantity edits; text-only clients receive the ordinary structured result.',
            annotations=Read)
def view_cart(ctx: Context) -> Outcome:
    """Read the authenticated user's authoritative cart, total, restrictions and revision without changing state."""
    return execute(ctx, 'view_cart', lambda uid: commerce_view_cart(uid))




@mcp.tool(annotations=Write)
def preview_order(ctx: Context) -> Outcome:
    """Create an expiring checkout snapshot from the current cart. Returns a confirmation ID for review. This does not place an order; changed cart, profile, price or availability invalidates it."""
    return execute(ctx, 'preview_order', lambda uid: commerce_preview_order(uid), mutation=True)


@mcp.tool(annotations=Destructive)
def place_order(ctx: Context, confirmation_id: Annotated[str | None, Field(min_length=1, max_length=200)] = None,
                high_value_confirmation_id: Annotated[str | None, Field(min_length=1, max_length=200)] = None,
                action: Literal['place', 'acknowledge_high_value'] = 'place',
                acknowledged_total_rupees: Annotated[int | None, Field(ge=2001, le=100000)] = None) -> Outcome:
    """Authorize a simulated order with a reviewed confirmation ID. Above Rs 2,000, first call action=acknowledge_high_value with the same confirmation ID and exact reviewed total after a separate user decision; then call action=place with both IDs. A preview alone never places an order."""
    def operation(uid):
        if action == 'acknowledge_high_value':
            if not confirmation_id or acknowledged_total_rupees is None:
                raise CommerceError('INVALID_INPUT', 400)
            return confirm_high_value(uid, confirmation_id, acknowledged_total_rupees)
        return commerce_place_order(uid, confirmation_id, high_value_confirmation_id)
    return execute(ctx, 'place_order', operation, mutation=True)


@mcp.tool(annotations=Write)
def track_order(ctx: Context, order_id: Annotated[str | None, Field(min_length=1, max_length=64)] = None,
                operation_id: Annotated[str | None, Field(min_length=36, max_length=36)] = None) -> Outcome:
    """Read an owned simulated order by its order ID, or reconcile an authorized checkout by operation ID after a lost response. Pass exactly one identifier. An unplaced operation returns NOT_PLACED; no order is created."""
    def operation(uid):
        if (order_id is None) == (operation_id is None):
            raise CommerceError('INVALID_INPUT', 400)
        if operation_id is not None:
            return commerce_track_operation(uid, operation_id)
        return commerce_track_order(uid, order_id)
    return execute(ctx, 'track_order', operation, mutation=True)


@mcp.tool(annotations=Destructive)
def cancel_order(ctx: Context, order_id: Annotated[str, Field(min_length=1, max_length=64)]) -> Outcome:
    """Cancel an owned simulated order when its lifecycle permits cancellation. Returns current status or a structured rejection."""
    return execute(ctx, 'cancel_order', lambda uid: cancel_order_domain(uid, order_id), mutation=True)


for registered in mcp._tool_manager._tools.values():
    arguments_model = registered.fn_metadata.arg_model
    arguments_model.model_config['extra'] = 'forbid'
    arguments_model.model_rebuild(force=True)
    registered.parameters = arguments_model.model_json_schema(schema_generator=UntitledJsonSchema)
    registered.parameters.pop('title', None)

for binding in apps.tools():
    mcp.add_tool(binding.fn, **binding.kwargs, meta=binding.meta)
for registered in mcp._tool_manager._tools.values():
    arguments_model = registered.fn_metadata.arg_model
    arguments_model.model_config['extra'] = 'forbid'
    arguments_model.model_rebuild(force=True)
    registered.parameters = arguments_model.model_json_schema(schema_generator=UntitledJsonSchema)
    registered.parameters.pop('title', None)


class BearerMCP:
    """Authenticate every HTTP request, including legacy session followups."""
    def __init__(self, downstream):
        self.downstream = downstream

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            headers = {key.lower(): value for key, value in scope.get('headers', [])}
            authorization = headers.get(b'authorization', b'')
            try:
                if not authorization.startswith(b'Bearer '):
                    raise CommerceError('UNAUTHORIZED', 401)
                authenticate(authorization[7:].decode('ascii'))
            except (CommerceError, UnicodeError):
                response = JSONResponse({'code': 'UNAUTHORIZED'}, status_code=401)
                await response(scope, receive, send)
                return
        await self.downstream(scope, receive, send)
