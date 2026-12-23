"""Exercise a read-only Genie turn against actual local MCP and Cloudflare APIs."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx
from mcp import Client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from mcp_smoke import Bearer
from twiggy.agent import Session, unwrap
from twiggy.inference import InferenceClient, local_credential


PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400}
REQUEST = ("Compare two vegetarian choices under Rs 300 and tell me which one is less spicy. "
           "This is only a comparison; leave my cart unchanged.")


def snapshot(cart):
    return {"revision": cart.get("revision"), "items": cart.get("items", []),
            "total": cart.get("grand_total_rupees"), "restaurant": cart.get("restaurant")}


async def check(base, model):
    account = local_credential("CLOUDFLARE_ACCOUNT_ID")
    token = local_credential("CLOUDFLARE_API_TOKEN")
    inference = InferenceClient(token, provider="cloudflare", account_id=account,
                                retries=0, max_requests=2, timeout=35)
    response = httpx.post(base.rstrip("/") + "/api/eval/token", json=PROFILE, timeout=20)
    response.raise_for_status()
    bearer = response.json()["token"]
    try:
        async with Client(base.rstrip("/") + "/mcp", mode="2026-07-28",
                          auth=Bearer(bearer), read_timeout_seconds=40) as mcp:
            session = Session.create(mcp, inference, model, "structured", PROFILE,
                                     "cloudflare_readonly_regression")
            before = snapshot(unwrap(await session.tools.call("view_cart")) or {})
            outcome = await session.turn(REQUEST)
            after = snapshot(unwrap(await session.tools.call("view_cart")) or {})
            mutations = [row.get("tool") for row in session.trace.calls
                         if row.get("tool") in {"add_to_cart", "place_order", "cancel_order"}]
            report = session.trace.report()
            return {"model": model, "outcome_code": outcome.get("code"),
                    "before": before, "after": after, "cart_unchanged": before == after,
                    "mutation_calls": mutations, "model_requests": report["model_requests"],
                    "tokens": report["tokens"], "mcp_calls": report["tool_calls"],
                    "elapsed_seconds": report["elapsed_seconds"],
                    "failures": [row.get("category") for row in report["failures"]]}
    finally:
        inference.close()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:3014")
    parser.add_argument("--models", nargs="+", default=["@cf/openai/gpt-oss-120b",
                                                         "@cf/openai/gpt-oss-20b"])
    args = parser.parse_args()
    results = []
    for model in args.models:
        result = await check(args.base, model)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    if any(not row["cart_unchanged"] or row["mutation_calls"] for row in results):
        raise SystemExit("read-only cart invariant failed")


if __name__ == "__main__":
    asyncio.run(main())
