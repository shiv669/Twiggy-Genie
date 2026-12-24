"""Bounded HTTP inference clients for configured hosted providers."""

import json
import os
import random
import time
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx


PROVIDER_BASES = {
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "vercel_gateway": "https://ai-gateway.vercel.sh/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openrouter": "https://openrouter.ai/api/v1",
    "cloudflare": "https://api.cloudflare.com/client/v4",
}
PROVIDER_KEYS = {name: name.upper() + "_API" for name in PROVIDER_BASES}
PROVIDER_KEYS["cloudflare"] = "CLOUDFLARE_API_TOKEN"
PROVIDER_KEYS["vercel_gateway"] = "AI_GATEWAY_API_KEY"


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
    def __init__(self, token, base=None, timeout=35.0, retries=1, max_requests=None,
                 provider="nvidia", account_id=None, request_gate=None):
        self.provider = provider
        self.account_id = account_id
        self.catalog_base = None
        endpoint = base or PROVIDER_BASES[provider]
        if provider == "cloudflare":
            if not account_id:
                raise RuntimeError("CLOUDFLARE_ACCOUNT_ID is missing")
            root = f"{endpoint.rstrip('/')}/accounts/{account_id}/ai"
            endpoint = f"{root}/v1"
            self.catalog_base = f"{root}/models/search"
        self.client = httpx.Client(base_url=endpoint, timeout=timeout,
                                   headers=self._headers(token))
        self.retries = retries
        self.max_requests = max_requests
        self.request_count = 0
        self.request_gate = request_gate

    def _headers(self, token):
        if self.provider == "gemini":
            return {"x-goog-api-key": token, "Content-Type": "application/json"}
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def close(self):
        self.client.close()

    def _send(self, method, path, **kwargs):
        budget_estimate = kwargs.pop("budget_estimate", 450)
        budget_model = kwargs.pop("budget_model", None)
        budget_neurons = kwargs.pop("budget_neurons", 0)
        budget_cost = kwargs.pop("budget_cost_microdollars", None)
        attempt = 0
        while True:
            try:
                if method.upper() == "POST" and self.request_gate is not None:
                    self.request_gate(self.provider, budget_estimate, model=budget_model,
                                      estimated_neurons=budget_neurons,
                                      estimated_cost_microdollars=budget_cost)
                response = self.client.request(method, path, **kwargs)
            except (httpx.TimeoutException, httpx.TransportError):
                if attempt >= self.retries:
                    raise InferenceFailure(0, "transport") from None
                delay = min(2 ** (attempt + 1), 3) + random.Random(attempt).random() / 10
            else:
                if response.status_code < 400:
                    return response
                if response.status_code not in (429, 500, 502, 503, 504):
                    raise InferenceFailure(response.status_code, "permanent")
                delay = self._retry_delay(response, attempt)
                if attempt >= self.retries or delay is None:
                    raise InferenceFailure(response.status_code, "retry_exhausted")
            time.sleep(delay)
            attempt += 1

    @staticmethod
    def _retry_delay(response, attempt):
        value = response.headers.get("Retry-After")
        if value is not None:
            try:
                delay = max(0.0, float(value))
            except ValueError:
                try:
                    delay = max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
                except (TypeError, ValueError, OverflowError):
                    delay = None
            if delay is not None:
                return delay if delay <= 3 else None
        return min(2 ** (attempt + 1), 3) + random.Random(attempt).random() / 10

    def models(self):
        if self.provider == "cloudflare":
            rows = []
            page = 1
            while page <= 100:
                response = self._send("GET", self.catalog_base, params={
                    "task": "Text Generation", "per_page": 100, "page": page,
                }).json()
                batch = response.get("result", [])
                rows.extend(batch)
                if len(batch) < 100:
                    break
                page += 1
            return [{**row, "id": row.get("name", "")} for row in rows]
        payload = self._send("GET", "/models").json()
        if self.provider == "gemini":
            return [{"id": row["name"], **row} for row in payload.get("models", [])]
        return payload["data"]

    def complete(self, model, messages, **options):
        if self.max_requests is not None and self.request_count >= self.max_requests:
            raise InferenceFailure(0, "model_request_budget")
        self.request_count += 1
        if self.provider == "gemini":
            return self._gemini_complete(model, messages, options)
        body_messages = self._cloudflare_messages(messages) if self.provider == "cloudflare" else messages
        body = {"model": model, "messages": body_messages, **options}
        if self.provider != "nvidia":
            body.pop("reasoning_budget", None)
        if self.provider == "groq":
            if "max_tokens" in body:
                body["max_completion_tokens"] = body.pop("max_tokens")
            body.setdefault("reasoning_effort", os.getenv("GENIE_REASONING_EFFORT", "low"))
            body.setdefault("include_reasoning", False)
        if self.provider == "cloudflare":
            body.pop("reasoning_budget", None)
            body.setdefault("reasoning_effort", os.getenv("GENIE_REASONING_EFFORT", "low"))
        if self.provider == "vercel_gateway":
            body.pop("reasoning_budget", None)
            body["reasoning"] = self._gateway_reasoning()
            body["provider"] = {"only": ["baseten"]}
        neuron_estimate = self._cloudflare_neurons(model, messages, options)
        cost_estimate = self._gateway_cost(model, messages, options)
        return self._send("POST", "/chat/completions", json=body,
                          budget_estimate=self._estimate(messages, options),
                          budget_model=model, budget_neurons=neuron_estimate,
                          budget_cost_microdollars=cost_estimate).json()

    @staticmethod
    def _cloudflare_messages(messages):
        # Workers AI rejects null content on an assistant tool-call continuation.
        return [{**row, "content": ""} if row.get("role") == "assistant"
                and row.get("tool_calls") and row.get("content") is None else row
                for row in messages]

    @staticmethod
    def _estimate(messages, options):
        from inference_budget import estimate_request_tokens
        return estimate_request_tokens(messages, options)

    def _cloudflare_neurons(self, model, messages, options):
        if self.provider != "cloudflare":
            return 0
        from inference_budget import estimate_cloudflare_neurons
        return estimate_cloudflare_neurons(model, messages, options)

    def _gateway_cost(self, model, messages, options):
        if self.provider != "vercel_gateway":
            return None
        from inference_budget import estimate_gateway_cost_microdollars
        return estimate_gateway_cost_microdollars(self.provider, model, messages, options)

    @staticmethod
    def _gateway_reasoning():
        effort = os.getenv("GENIE_GATEWAY_REASONING_EFFORT", "none").strip().lower()
        return {"enabled": False} if effort == "none" else {"effort": effort}

    def _gemini_complete(self, model, messages, options):
        request = self._gemini_body(messages, options)
        result = self._send("POST", f"/{model}:generateContent", json=request,
                            budget_estimate=self._estimate(messages, options), budget_model=model).json()
        candidates = result.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "".join(part.get("text", "") for part in parts)
        calls = [{"id": f"gemini-{index}", "type": "function", "function": {
            "name": part["functionCall"]["name"], "arguments": json.dumps(part["functionCall"].get("args", {}))}}
                 for index, part in enumerate(parts) if "functionCall" in part]
        usage = result.get("usageMetadata")
        normalized_usage = None
        if usage:
            normalized_usage = {"prompt_tokens": usage.get("promptTokenCount", 0),
                                "completion_tokens": usage.get("candidatesTokenCount", 0),
                                "total_tokens": usage.get("totalTokenCount", 0)}
        finish = candidates[0].get("finishReason", "STOP").lower() if candidates else "error"
        message = {"role": "assistant", "content": text}
        if calls:
            message["tool_calls"] = calls
        return {"choices": [{"message": message,
                             "finish_reason": "length" if finish == "max_tokens" else finish}],
                "usage": normalized_usage}

    def _gemini_body(self, messages, options):
        system = "\n".join(row["content"] for row in messages if row.get("role") == "system")
        contents = []
        for row in messages:
            role = row.get("role")
            if role == "system":
                continue
            if role == "tool":
                contents.append({"role": "user", "parts": [{"functionResponse": {
                    "name": row.get("name", "tool"), "response": {"result": row.get("content", "")}}}]})
            else:
                parts = [{"text": str(row.get("content", "") or "") }]
                for call in row.get("tool_calls", []):
                    try:
                        args = json.loads(call.get("function", {}).get("arguments", "{}"))
                    except (TypeError, json.JSONDecodeError):
                        args = {}
                    parts.append({"functionCall": {"name": call.get("function", {}).get("name", ""),
                                                    "args": args}})
                contents.append({"role": "model" if role == "assistant" else "user", "parts": parts})
        generation = {key: options[key] for key in ("temperature", "max_tokens", "top_p") if key in options}
        if "max_tokens" in generation:
            generation["maxOutputTokens"] = generation.pop("max_tokens")
        response_format = options.get("response_format")
        if response_format and response_format.get("type") == "json_object":
            generation["responseMimeType"] = "application/json"
        request = {"contents": contents, "generationConfig": generation}
        declarations = [row.get("function", row) for row in options.get("tools", [])]
        if declarations:
            request["tools"] = [{"functionDeclarations": declarations}]
            choice = options.get("tool_choice")
            if isinstance(choice, dict):
                choice = choice.get("function", {}).get("name")
            mode = "ANY" if choice not in (None, "auto", "none") else "AUTO"
            function_config = {"mode": mode}
            if mode == "ANY" and isinstance(choice, str):
                function_config["allowedFunctionNames"] = [choice]
            request["toolConfig"] = {"functionCallingConfig": function_config}
        if system:
            request["systemInstruction"] = {"parts": [{"text": system}]}
        return request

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
        if self.provider == "gemini":
            body = self._gemini_body(messages, options)
            try:
                if self.request_gate is not None:
                    self.request_gate(self.provider, self._estimate(messages, options),
                                      model=model,
                                      estimated_neurons=self._cloudflare_neurons(model, messages, options),
                                      estimated_cost_microdollars=self._gateway_cost(model, messages, options))
                with self.client.stream("POST", f"/{model}:streamGenerateContent?alt=sse", json=body) as response:
                    if response.status_code >= 400:
                        raise InferenceFailure(response.status_code, "stream")
                    for line in response.iter_lines():
                        if not line.startswith("data: "):
                            continue
                        try:
                            packet = json.loads(line[6:])
                            parts = packet.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                            text = "".join(part.get("text", "") for part in parts)
                            if text:
                                yield json.dumps({"choices": [{"delta": {"content": text}}]})
                        except (ValueError, IndexError, KeyError, TypeError):
                            continue
            except httpx.TransportError:
                raise InferenceFailure(0, "transport") from None
            return
        body_messages = self._cloudflare_messages(messages) if self.provider == "cloudflare" else messages
        body = {"model": model, "messages": body_messages, "stream": True, **options}
        if self.provider != "nvidia":
            body.pop("reasoning_budget", None)
        if self.provider == "groq":
            if "max_tokens" in body:
                body["max_completion_tokens"] = body.pop("max_tokens")
            body.setdefault("reasoning_effort", os.getenv("GENIE_REASONING_EFFORT", "low"))
            body.setdefault("include_reasoning", False)
        if self.provider == "cloudflare":
            body.pop("reasoning_budget", None)
            body.setdefault("reasoning_effort", os.getenv("GENIE_REASONING_EFFORT", "low"))
        if self.provider == "vercel_gateway":
            body.pop("reasoning_budget", None)
            body["reasoning"] = self._gateway_reasoning()
            body["provider"] = {"only": ["baseten"]}
        if self.request_gate is not None:
            self.request_gate(self.provider, self._estimate(messages, options), model=model,
                              estimated_neurons=self._cloudflare_neurons(model, messages, options),
                              estimated_cost_microdollars=self._gateway_cost(model, messages, options))
        with self.client.stream("POST", "/chat/completions", json=body) as response:
            if response.status_code >= 400:
                raise InferenceFailure(response.status_code, "stream")
            for line in response.iter_lines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    yield line[6:]


def configured_client(path=Path(".env"), timeout=35.0, retries=1, max_requests=None,
                      request_gate=None):
    provider = os.getenv("GENIE_PROVIDER", "groq").strip().lower()
    if provider not in PROVIDER_KEYS:
        raise RuntimeError("GENIE_PROVIDER is not supported")
    routes = [(provider, os.getenv("GENIE_MODEL", ""))]
    default_fallbacks = "groq:openai/gpt-oss-20b" if provider == "groq" else ""
    for item in filter(None, os.getenv("GENIE_FALLBACKS", default_fallbacks).split(";")):
        name, marker, model = item.partition(":")
        if not marker or name not in PROVIDER_KEYS or not model.strip():
            raise RuntimeError("GENIE_FALLBACKS contains an invalid provider:model entry")
        routes.append((name, model.strip()))
    clients = []
    for name, model in routes:
        try:
            account_id = local_credential("CLOUDFLARE_ACCOUNT_ID", path) if name == "cloudflare" else None
            base = PROVIDER_BASES[name]
            clients.append((name, model, InferenceClient(local_credential(PROVIDER_KEYS[name], path),
                provider=name, base=base, account_id=account_id, timeout=timeout, retries=retries,
                request_gate=request_gate)))
        except RuntimeError:
            if (name, model) == routes[0]:
                raise
    return FallbackInferenceClient(clients, max_requests=max_requests)


class FallbackInferenceClient:
    """Tries only explicitly configured routes after bounded transient failures."""
    def __init__(self, routes, max_requests=None):
        if not routes:
            raise RuntimeError("No inference provider credential is configured")
        self.routes = routes
        self.max_requests = max_requests
        self.request_count = 0
        self.last_provider = routes[0][0]
        self.last_model = routes[0][1]

    @property
    def provider(self):
        return self.last_provider

    def close(self):
        for _, _, client in self.routes:
            client.close()

    def models(self):
        return self.routes[0][2].models()

    def complete(self, model, messages, **options):
        if self.max_requests is not None and self.request_count >= self.max_requests:
            raise InferenceFailure(0, "model_request_budget")
        self.request_count += 1
        last = None
        for index, (provider, configured_model, client) in enumerate(self.routes):
            current_model = configured_model or model
            try:
                answer = client.complete(current_model, messages, **options)
                self.last_provider, self.last_model = provider, current_model
                return answer
            except InferenceFailure as exc:
                last = exc
                retryable = exc.status == 0 or exc.status in (429, 500, 502, 503, 504)
                if not retryable or index + 1 == len(self.routes):
                    raise
        raise last

    def stream(self, model, messages, **options):
        provider, configured_model, client = self.routes[0]
        self.last_provider, self.last_model = provider, configured_model or model
        yield from client.stream(self.last_model, messages, **options)
