import json

import httpx
import pytest

from twiggy.inference import InferenceClient, InferenceFailure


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
