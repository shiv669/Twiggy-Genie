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
