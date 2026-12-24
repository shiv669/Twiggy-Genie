import json

import httpx
import pytest

from twiggy.inference import InferenceClient, InferenceFailure, FallbackInferenceClient


def stubbed(handler, retries=1):
    probe = InferenceClient("test-only", retries=retries)
    probe.client.close()
    probe.client = httpx.Client(base_url="https://example.invalid/v1",
                                transport=httpx.MockTransport(handler))
    return probe


def test_auth_failure_never_retries():
    seen = []

    def reject(request):
        seen.append(request)
        return httpx.Response(401)

    with pytest.raises(InferenceFailure) as error:
        stubbed(reject).models()
    assert error.value.status == 401 and len(seen) == 1


def test_rate_limit_has_one_bounded_retry(monkeypatch):
    seen = []
    monkeypatch.setattr("twiggy.inference.time.sleep", lambda _: None)

    def limited(request):
        seen.append(request)
        return httpx.Response(429)

    with pytest.raises(InferenceFailure) as error:
        stubbed(limited).models()
    assert error.value.category == "retry_exhausted" and len(seen) == 2


def test_malformed_json_repaired_once():
    replies = iter(["not json", '{"diet":"veg","quantity":2}'])
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": next(replies)}}]})

    value, _ = stubbed(respond).json_completion("sample", [{"role": "user", "content": "extract"}])
    assert value == {"diet": "veg", "quantity": 2}
    assert len(requests) == 2 and "valid JSON" in requests[1]["messages"][-1]["content"]


def test_malformed_json_fails_closed():
    def respond(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})

    with pytest.raises(InferenceFailure) as error:
        stubbed(respond).json_completion("sample", [{"role": "user", "content": "extract"}])
    assert error.value.category == "malformed_json"


def test_timeout_is_bounded(monkeypatch):
    hits = []
    monkeypatch.setattr("twiggy.inference.time.sleep", lambda _: None)

    def timeout(request):
        hits.append(request)
        raise httpx.ReadTimeout("test timeout")

    with pytest.raises(InferenceFailure) as error:
        stubbed(timeout).models()
    assert error.value.category == "transport" and len(hits) == 2


def test_retry_after_long_wait_is_not_shortened_or_blocked(monkeypatch):
    hits = []
    waits = []
    monkeypatch.setattr("twiggy.inference.time.sleep", waits.append)

    def rate_limit(request):
        hits.append(request)
        return httpx.Response(429, headers={"Retry-After": "60"})

    with pytest.raises(InferenceFailure) as error:
        stubbed(rate_limit).models()
    assert error.value.status == 429
    assert len(hits) == 1 and waits == []


def test_retry_after_short_wait_is_observed(monkeypatch):
    hits = []
    waits = []
    monkeypatch.setattr("twiggy.inference.time.sleep", waits.append)

    def rate_limit(request):
        hits.append(request)
        if len(hits) == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"data": []})

    assert stubbed(rate_limit).models() == []
    assert waits == [1.0] and len(hits) == 2


def test_openai_compatible_provider_drops_nvidia_only_reasoning_option():
    def respond(request):
        body = json.loads(request.content)
        assert body["model"] == "candidate" and "reasoning_budget" not in body
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    client = stubbed(respond)
    client.provider = "groq"
    assert client.complete("candidate", [{"role": "user", "content": "hi"}],
                           reasoning_budget=64)["choices"][0]["message"]["content"] == "ok"


def test_gemini_response_and_usage_are_normalized():
    def respond(request):
        body = json.loads(request.content)
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        assert request.url.path.endswith("/models/gemini-test:generateContent")
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": '{"action":"read"}'}, {"functionCall": {"name": "lookup", "args": {"q": "x"}}}]},
            "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 11,
            "candidatesTokenCount": 4, "totalTokenCount": 15}})

    client = stubbed(respond)
    client.provider = "gemini"
    client.client = httpx.Client(base_url="https://example.invalid/v1beta",
                                 headers={"x-goog-api-key": "test-only"},
                                 transport=httpx.MockTransport(respond))
    result = client.complete("models/gemini-test", [{"role": "user", "content": "hi"}],
                             response_format={"type": "json_object"}, max_tokens=50)
    assert result["choices"][0]["message"]["content"] == '{"action":"read"}'
    assert result["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "lookup"
    assert result["usage"]["prompt_tokens"] == 11


def test_explicit_fallback_handles_quota_once():
    class Route:
        def __init__(self, fail): self.fail = fail
        def complete(self, model, messages, **options):
            if self.fail: raise InferenceFailure(429, "retry_exhausted")
            return {"choices": [{"message": {"content": model}}]}
        def close(self): pass

    router = FallbackInferenceClient([("groq", "large", Route(True)),
                                      ("groq", "small", Route(False))], max_requests=1)
    result = router.complete("ignored", [{"role": "user", "content": "x"}])
    assert result["choices"][0]["message"]["content"] == "small"
    assert router.provider == "groq" and router.last_model == "small"
    with pytest.raises(InferenceFailure) as error:
        router.complete("ignored", [])
    assert error.value.category == "model_request_budget"


def test_explicit_fallback_does_not_mask_bad_primary_credential():
    class Route:
        def __init__(self, failure=None): self.failure = failure
        def complete(self, model, messages, **options):
            if self.failure: raise self.failure
            return {"choices": []}
        def close(self): pass

    router = FallbackInferenceClient([("groq", "large", Route(InferenceFailure(401, "permanent"))),
                                      ("gemini", "fallback", Route())])
    with pytest.raises(InferenceFailure) as error:
        router.complete("ignored", [])
    assert error.value.status == 401
    assert router.last_model == "large"


def test_gemini_stream_translates_real_sse_chunks():
    def respond(request):
        assert request.url.path.endswith(":streamGenerateContent")
        return httpx.Response(200, text='data: {"candidates":[{"content":{"parts":[{"text":"meal"}]}}]}\n\n')

    client = stubbed(respond)
    client.provider = "gemini"
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/v1beta",
        headers={"x-goog-api-key": "test-only"}, transport=httpx.MockTransport(respond))
    chunks = list(client.stream("models/gemini-test", [{"role": "user", "content": "go"}]))
    assert json.loads(chunks[0])["choices"][0]["delta"]["content"] == "meal"


def test_groq_stream_uses_groq_completion_parameters():
    def respond(request):
        body = json.loads(request.content)
        assert body["stream"] is True
        assert body["max_completion_tokens"] == 80
        assert body["reasoning_effort"] == "low" and body["include_reasoning"] is False
        assert "reasoning_budget" not in body and "max_tokens" not in body
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n')

    client = stubbed(respond)
    client.provider = "groq"
    chunks = list(client.stream("candidate", [{"role": "user", "content": "hi"}],
                                max_tokens=80, reasoning_budget=64))
    assert json.loads(chunks[0])["choices"][0]["delta"]["content"] == "ok"


def test_vercel_gateway_completion_pins_baseten_and_normalizes_reasoning(monkeypatch):
    monkeypatch.setenv("GENIE_GATEWAY_REASONING_EFFORT", "none")
    def respond(request):
        body = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert body["model"] == "nvidia/nemotron-3.5-super-vl"
        assert body["provider"] == {"only": ["baseten"]}
        assert body["reasoning"] == {"enabled": False}
        assert "reasoning_budget" not in body
        assert body["response_format"]["type"] == "json_schema"
        assert body["tools"][0]["function"]["name"] == "search_restaurants"
        return httpx.Response(200, json={"choices": [{"message": {
            "content": '{"action":"search"}', "tool_calls": [{"id": "call-1",
            "type": "function", "function": {"name": "search_restaurants",
            "arguments": '{"city":"Pune"}'}}]}, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 23, "completion_tokens": 9},
            "provider": "baseten"})

    client = InferenceClient("test-only", provider="vercel_gateway")
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/v1",
                                 transport=httpx.MockTransport(respond))
    answer = client.complete("nvidia/nemotron-3.5-super-vl", [
        {"role": "user", "content": "find vegetarian food"}],
        reasoning_budget=64,
        response_format={"type": "json_schema", "json_schema": {"schema": {"type": "object"}}},
        tools=[{"type": "function", "function": {"name": "search_restaurants"}}])
    assert answer["provider"] == "baseten"
    assert answer["usage"]["prompt_tokens"] == 23
    assert answer["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "search_restaurants"


def test_vercel_gateway_stream_keeps_baseten_filter():
    def respond(request):
        body = json.loads(request.content)
        assert body["stream"] is True
        assert body["provider"] == {"only": ["baseten"]}
        assert body["reasoning"] == {"enabled": False}
        assert "reasoning_budget" not in body
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n')

    client = InferenceClient("test-only", provider="vercel_gateway")
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/v1",
        transport=httpx.MockTransport(respond))
    chunks = list(client.stream("nvidia/nemotron-3.5-super-vl",
        [{"role": "user", "content": "hello"}], max_tokens=32, reasoning_budget=64))
    assert json.loads(chunks[0])["choices"][0]["delta"]["content"] == "ok"


def test_configured_vercel_gateway_uses_only_server_key(monkeypatch):
    from twiggy import inference

    monkeypatch.setenv("GENIE_PROVIDER", "vercel_gateway")
    monkeypatch.setenv("GENIE_MODEL", "nvidia/nemotron-3.5-super-vl")
    monkeypatch.delenv("GENIE_FALLBACKS", raising=False)
    keys = []
    monkeypatch.setattr(inference, "local_credential", lambda name, path: keys.append(name) or "test-only")
    router = inference.configured_client(path="unused")
    provider, model, client = router.routes[0]
    assert provider == "vercel_gateway" and model == "nvidia/nemotron-3.5-super-vl"
    assert str(client.client.base_url) == "https://ai-gateway.vercel.sh/v1/"
    assert keys == ["AI_GATEWAY_API_KEY"]
    assert len(router.routes) == 1


def test_vercel_gateway_reserves_estimated_cost_for_each_retry():
    from inference_budget import estimate_gateway_cost_microdollars

    attempts = []
    reservations = []

    def respond(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}],
                                        "usage": {"prompt_tokens": 12, "completion_tokens": 2}})

    client = InferenceClient("test-only", provider="vercel_gateway", retries=1,
        request_gate=lambda provider, estimate, **kwargs:
            reservations.append((provider, estimate, kwargs)))
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/v1",
        transport=httpx.MockTransport(respond))
    messages = [{"role": "user", "content": "read a short menu"}]
    options = {"max_tokens": 40, "temperature": 0}
    answer = client.complete("nvidia/nemotron-3.5-super-vl", messages, **options)
    expected = estimate_gateway_cost_microdollars(
        "vercel_gateway", "nvidia/nemotron-3.5-super-vl", messages, options)
    assert answer["usage"]["prompt_tokens"] + answer["usage"]["completion_tokens"] == 14
    assert len(attempts) == len(reservations) == 2
    assert all(provider == "vercel_gateway" and args["model"] ==
               "nvidia/nemotron-3.5-super-vl" and
               args["estimated_cost_microdollars"] == expected
               for provider, _, args in reservations)


def test_vercel_gateway_stream_reserves_cost_before_http_post():
    from inference_budget import estimate_gateway_cost_microdollars

    sent = []
    reservations = []

    def respond(request):
        sent.append(request)
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n')

    client = InferenceClient("test-only", provider="vercel_gateway", retries=0,
        request_gate=lambda provider, estimate, **kwargs:
            reservations.append((provider, estimate, kwargs)))
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/v1",
        transport=httpx.MockTransport(respond))
    messages = [{"role": "user", "content": "stream one short reply"}]
    options = {"max_tokens": 40, "temperature": 0}
    chunks = list(client.stream("nvidia/nemotron-3.5-super-vl", messages, **options))
    expected = estimate_gateway_cost_microdollars(
        "vercel_gateway", "nvidia/nemotron-3.5-super-vl", messages, options)
    assert len(chunks) == 1 and len(sent) == len(reservations) == 1
    assert reservations[0][0] == "vercel_gateway"
    assert reservations[0][2]["estimated_cost_microdollars"] == expected


def test_cloudflare_model_discovery_uses_account_catalog():
    def respond(request):
        assert request.method == "GET"
        assert request.url.path == "/client/v4/accounts/acct-test/ai/models/search"
        assert request.url.params["task"] == "Text Generation"
        return httpx.Response(200, json={"success": True, "result": [
            {"id": "internal-id", "name": "@cf/openai/gpt-oss-120b",
             "task": {"name": "Text Generation"}},
        ]})

    client = InferenceClient("test-only", provider="cloudflare", account_id="acct-test")
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid",
        headers={"Authorization": "Bearer test-only"}, transport=httpx.MockTransport(respond))
    client.catalog_base = "https://example.invalid/client/v4/accounts/acct-test/ai/models/search"
    assert client.models()[0]["id"] == "@cf/openai/gpt-oss-120b"


def test_cloudflare_completion_preserves_tools_and_schema_but_drops_nvidia_budget():
    def respond(request):
        body = json.loads(request.content)
        assert request.url.path.endswith("/accounts/acct-test/ai/v1/chat/completions")
        assert body["model"] == "@cf/openai/gpt-oss-120b"
        assert body["response_format"]["type"] == "json_schema"
        assert body["tools"][0]["function"]["name"] == "search_restaurants"
        assert body["messages"][1]["tool_calls"][0]["id"] == "call-previous"
        assert body["messages"][1]["content"] == ""
        assert body["messages"][2]["tool_call_id"] == "call-previous"
        assert body["reasoning_effort"] == "low"
        assert "reasoning_budget" not in body
        return httpx.Response(200, json={"choices": [{"message": {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": "call-1", "type": "function", "function": {
                "name": "search_restaurants", "arguments": '{"city":"Pune"}'}}]},
            "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 17, "completion_tokens": 8}})

    client = InferenceClient("test-only", provider="cloudflare", account_id="acct-test")
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/client/v4/accounts/acct-test/ai/v1",
        transport=httpx.MockTransport(respond))
    history = [
        {"role": "user", "content": "find food"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call-previous",
            "type": "function", "function": {"name": "search_restaurants", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "call-previous", "name": "search_restaurants", "content": "[]"},
    ]
    answer = client.complete("@cf/openai/gpt-oss-120b", history,
        tools=[{"type": "function", "function": {"name": "search_restaurants"}}],
        response_format={"type": "json_schema", "json_schema": {"type": "object"}},
        reasoning_budget=64)
    assert answer["choices"][0]["message"]["tool_calls"][0]["id"] == "call-1"
    assert answer["usage"]["prompt_tokens"] == 17


def test_cloudflare_completion_forwards_strict_intent_schema():
    schema = {"type": "object", "properties": {"operation": {"type": "string"}},
              "required": ["operation"], "additionalProperties": False}

    def respond(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_schema", "json_schema": {
            "name": "genie_intent", "strict": True, "schema": schema}}
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"operation":"explore"}'}}]})

    client = InferenceClient("test-only", provider="cloudflare", account_id="acct-test")
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/client/v4/accounts/acct-test/ai/v1",
        transport=httpx.MockTransport(respond))
    answer = client.complete("@cf/openai/gpt-oss-120b", [{"role": "user", "content": "compare"}],
        response_format={"type": "json_schema", "json_schema": {
            "name": "genie_intent", "strict": True, "schema": schema}})
    assert json.loads(answer["choices"][0]["message"]["content"])["operation"] == "explore"


def test_configured_cloudflare_client_uses_server_only_credentials(monkeypatch):
    from twiggy import inference

    monkeypatch.setenv("GENIE_PROVIDER", "cloudflare")
    monkeypatch.setenv("GENIE_MODEL", "@cf/openai/gpt-oss-120b")
    monkeypatch.setenv("GENIE_FALLBACKS", "")
    credentials = {"CLOUDFLARE_API_TOKEN": "test-token", "CLOUDFLARE_ACCOUNT_ID": "acct-test"}
    monkeypatch.setattr(inference, "local_credential", lambda key, path: credentials[key])
    router = inference.configured_client(path="unused")
    provider, model, client = router.routes[0]
    assert provider == "cloudflare" and model == "@cf/openai/gpt-oss-120b"
    assert str(client.client.base_url).endswith("/accounts/acct-test/ai/v1/")


def test_cloudflare_stream_parses_openai_sse_chunks():
    def respond(request):
        body = json.loads(request.content)
        assert body["stream"] is True and body["model"] == "@cf/openai/gpt-oss-120b"
        assert "reasoning_budget" not in body
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"namaste"}}]}\n\ndata: [DONE]\n')

    client = InferenceClient("test-only", provider="cloudflare", account_id="acct-test")
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/client/v4/accounts/acct-test/ai/v1",
        transport=httpx.MockTransport(respond))
    chunks = list(client.stream("@cf/openai/gpt-oss-120b", [{"role": "user", "content": "hello"}],
                                max_tokens=32, reasoning_budget=64))
    assert json.loads(chunks[0])["choices"][0]["delta"]["content"] == "namaste"
