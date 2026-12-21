"""Minimal OpenAI-compatible hosted inference transport for offline experiments."""

import json
import os
import random
import time
from pathlib import Path

import httpx


API_BASE = "https://integrate.api.nvidia.com/v1"


def local_credential(name="NVIDIA_API", path=Path(".env")):
    value = os.environ.get(name)
    if value:
        return value
    for row in path.read_text(encoding="utf-8").splitlines():
        key, mark, content = row.partition("=")
        if mark and key.strip() == name:
            return content.strip().strip('"').strip("'")
    raise RuntimeError(f"{name} is missing")


class InferenceFailure(Exception):
    def __init__(self, status, category):
        self.status = status
        self.category = category
        super().__init__(f"inference {category} ({status})")


class InferenceClient:
    def __init__(self, token, base=API_BASE, timeout=35.0, retries=1, max_requests=None):
        self.client = httpx.Client(base_url=base, timeout=timeout,
                                   headers={"Authorization": f"Bearer {token}"})
        self.retries = retries
        self.max_requests = max_requests
        self.request_count = 0

    def close(self):
        self.client.close()

    def _send(self, method, path, **kwargs):
        attempt = 0
        while True:
            try:
                response = self.client.request(method, path, **kwargs)
            except (httpx.TimeoutException, httpx.TransportError):
                if attempt >= self.retries:
                    raise InferenceFailure(0, "transport") from None
            else:
                if response.status_code < 400:
                    return response
                if response.status_code not in (429, 500, 502, 503, 504):
                    raise InferenceFailure(response.status_code, "permanent")
                if attempt >= self.retries:
                    raise InferenceFailure(response.status_code, "retry_exhausted")
            attempt += 1
            time.sleep(min(2 ** attempt, 3) + random.Random(attempt).random() / 10)

    def models(self):
        return self._send("GET", "/models").json()["data"]

    def complete(self, model, messages, **options):
        if self.max_requests is not None and self.request_count >= self.max_requests:
            raise InferenceFailure(0, "model_request_budget")
        self.request_count += 1
        body = {"model": model, "messages": messages, **options}
        return self._send("POST", "/chat/completions", json=body).json()

    def json_completion(self, model, messages, **options):
        """Return parsed data or fail closed after one format repair request."""
        options.setdefault("response_format", {"type": "json_object"})
        for repair in range(2):
            answer = self.complete(model, messages, **options)
            content = answer["choices"][0]["message"].get("content") or ""
            candidate = content.strip()
            if candidate.startswith("```json") and candidate.endswith("```"):
                candidate = candidate[7:-3].strip()
            try:
                value = json.loads(candidate)
                if isinstance(value, dict):
                    return value, answer.get("usage")
            except json.JSONDecodeError:
                pass
            if repair == 0:
                messages = [*messages, {"role": "assistant", "content": content},
                            {"role": "user", "content": "Return only a valid JSON object using the requested fields. Do not add dishes or prices."}]
        raise InferenceFailure(200, "malformed_json")

    def stream(self, model, messages, **options):
        body = {"model": model, "messages": messages, "stream": True, **options}
        with self.client.stream("POST", "/chat/completions", json=body) as response:
            if response.status_code >= 400:
                raise InferenceFailure(response.status_code, "stream")
            for line in response.iter_lines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    yield line[6:]
