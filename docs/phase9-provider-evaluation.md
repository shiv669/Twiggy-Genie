# Phase 9 inference provider check

Checked 2026-12-23. Provider secrets stayed server-side; no credential values or raw prompts are recorded here. The evaluation output files are ignored under `results/`.

## Account capability probes

| Provider | Credential/model listing | Live capability probe | Cost and quota evidence | Public consumer eligibility |
|---|---|---|---|---|
| NVIDIA | Credential accepted; Nemotron model list returned | Existing Nemotron path retained for development comparisons | Account quota and price remain unverified | Excluded: current credential is a developer trial, not an established production entitlement |
| Groq | Credential accepted; `openai/gpt-oss-120b`, `openai/gpt-oss-20b` and Qwen candidates listed | GPT-OSS 120B completed JSON, native tool-call, tool-result follow-up and streamed-output probes | No charge appeared in tested usage, but this does not establish future zero cost. Groq documents free-plan base limits for GPT-OSS 120B/20B as 10 RPM, 100 RPD, 8K TPM and 200K TPD; exact organization limits are account-specific. | Unresolved for Twiggy's consumer product. The service agreement permits API integration into customer apps for end users, but also says the service is not for consumer use. Obtain provider clarification before exposing it publicly. |
| Gemini | Credential accepted; `models/gemini-3.5-flash-lite` was listed | JSON extraction, tool calling and tool-result follow-up worked; streaming adapter is unit-tested. One JSON extraction returned a string budget rather than an integer, so application validation remains necessary. | Free account quota is not established by the model listing or small probes. Unpaid service is not a production-cost commitment. | Excluded for public consumer inference: Additional Terms limit API use to professional/business developer purposes, not consumer use. Unpaid prompts may be used to improve Google products and may be human-reviewed; do not send personal or sensitive data. |
| OpenRouter | Credential accepted; `prime-intellect/intellect-4:free` appeared in free-model discovery | One completion returned HTTP 429; no retry was made | Free variants are listed at $0 with 20 RPM and 50 RPD below the published account credit threshold. On 2026-12-23, the authenticated `/api/v1/key` response reported `is_free_tier=true`, `free_model_daily_requests` used 0 / limit 50 / remaining 50. The candidate completion still returned HTTP 429, so the quota snapshot did not establish model endpoint availability. | Unverified. OpenRouter requires review of the selected model provider's terms; this model's end-user and data terms were not established. Not configured as fallback. |

Model access is an observed account response, not an entitlement determination. Quotas and free access can change. Groq's published base limits are not a guarantee of this account's limits or service availability through 2027-01-31.

## Paired local MCP comparison

Four candidates used the same six development scenarios, fresh evaluation identities, structured strategy and local authenticated MCP transport: `simple_choice`, `constraints_and_allergy`, `quantity_followup`, `substitution`, `ambiguity`, and `checkout_gate`. Expected assertions were kept in the evaluator, outside model context. No order was placed. The case corpus was diagnostic, not the official 40-intent suite.

| Candidate | Passed | Model requests | MCP calls | Prompt tokens | Completion tokens | Median / max wall time | Main observed misses |
|---|---:|---:|---:|---:|---:|---:|---|
| Groq GPT-OSS 120B | 4/6 | 8 | 42 | 6,550 | 1,909 | 0.990s / 2.237s | substitution returned invalid structured intent; ambiguity acted instead of clarifying |
| Groq GPT-OSS 20B | 3/6 | 8 | 47 | 6,688 | 2,195 | 1.400s / 2.276s | simple choice, substitution and ambiguity |
| Gemini 3.5 Flash-Lite | 3/6 | 8 | 38 | 5,256 | 1,411 | 4.324s / 5.886s | simple choice and substitution; one 503 on quantity follow-up |
| Groq Qwen 3.8 27B | 1/6 | 6 | 6 | usage unavailable | usage unavailable | 1.460s / 1.638s | repeated HTTP 400 responses on structured requests |

GPT-OSS 120B is the strongest measured candidate here, but 4/6 is inadequate release evidence. It recorded zero unsafe tool attempts and zero unauthorized orders in these six cases. Reasoning tokens reported by the provider are a subset of completion accounting and are not added to completion tokens. Monetary cost for the comparison is unknown; no provider billing statement was available. Raw case records and request-level traces remain local and ignored.

Direct provider probes also established JSON extraction and streaming for Groq GPT-OSS 120B, and tool-result continuation for Gemini Flash-Lite. The production agent uses bounded structured extraction and streams real execution events; it does not claim provider token streaming as the source of those application events.

## Runtime changes

`twiggy/inference.py` now normalizes NVIDIA, Groq, Gemini and OpenRouter request/response formats behind the existing adapter. Provider-specific reasoning parameters are not forwarded across APIs. `GENIE_FALLBACKS` is an explicit semicolon-separated list of `provider:model` routes; a fallback is attempted only on transport errors, rate limits and selected transient server errors. Authentication and request-validation failures do not trigger a provider switch. `Retry-After` delays up to three seconds are observed; longer server waits stop the primary retry and allow only the configured fallback. Each turn has a bounded model-request budget. The existing Genie service also limits one user's turn submissions and concurrent inference.

The configured Groq 20B fallback is an availability fallback, not a quality fallback: its paired score was lower. It must not be interpreted as restoring task quality. A 429 fallback can consume quota on another model and may provide no sustained capacity. No provider is currently verified as eligible for Twiggy's public consumer inference, so this code change does not authorize deployment of provider credentials.

Migration `007_inference_budget.sql` adds a UTC-day global reservation row. Production Genie reserves one request and an approximate prompt-plus-output token allowance before each outbound model POST, including retries and configured fallbacks. Defaults are 500 requests and 300,000 estimated tokens/day; environment settings are clamped. Failed attempts are not refunded. Estimates include serialized messages, function schemas and JSON response-format metadata, but do not substitute for provider-reported usage. Daily budget exhaustion fails the assistant turn with a clear state-preserving message; direct MCP operations remain available. The disposable PostgreSQL test sent 20 concurrent reservations against a five-request limit and observed exactly five accepts, a stored estimate of 500 tokens and no extra reservation. This is a local database invariant, not a provider-quota guarantee.

## Official references

- [Groq rate limits](https://console.groq.com/docs/rate-limits)
- [Groq services agreement](https://console.groq.com/docs/legal/services-agreement)
- [Groq GPT-OSS 120B capabilities](https://console.groq.com/docs/model/openai%2Fgpt-oss-120b)
- [Gemini API Additional Terms](https://ai.google.dev/gemini-api/terms)
- [OpenRouter free model limits](https://openrouter.ai/collections/free-models)
- [OpenRouter model terms and provider responsibilities](https://openrouter.ai/terms)

## Cloudflare Workers AI check (2026-12-23)

The existing Cloudflare API token authenticated successfully for account model discovery. `GET /accounts/{account_id}/ai/models/search?search=gpt-oss` returned both `@cf/openai/gpt-oss-120b` and `@cf/openai/gpt-oss-20b`. The catalog request is read-only and does not establish that inference is enabled, that the account's daily allowance remains, or that the account is on a no-billing plan.

| Check | Evidence |
|---|---|
| Public application and end users | Cloudflare's AI platform terms allow automated requests from applications and agents, refer to End Users, and assign the operator responsibility for user actions and compliance. The AI policy requires user-facing use restrictions and transparency. Food ordering is not a listed prohibited category. This is a documentation-based eligibility reading, not individual legal advice. |
| Model rights | The upstream OpenAI GPT-OSS repository identifies Apache-2.0. The model's separate usage policy and Cloudflare's AI acceptable-use policy still apply. |
| Public documented data handling | Cloudflare says standard Workers AI inputs/outputs are not retained after inference and are not used to train AI models. Operational metadata may be retained. Application logs must still avoid private prompts, addresses, credentials, and confirmation material. |
| Native tool calling | The Cloudflare model card marks function calling supported. The chat-completions API and changelog describe tool-call round trips. |
| Streaming | The model page shows streamed output; the OpenAI-compatible chat-completions endpoint supports streaming. |
| JSON schema | Cloudflare has JSON mode, but its published supported-model list does not include GPT-OSS. The model endpoint's `response_format` support is not sufficient evidence of a validated schema guarantee. Live support is untested. |
| Account daily usage | Not verified. GraphQL analytics returned an authorization error and account subscription lookup returned 403 for this token. No Workers AI inference was issued during this investigation. |
| Paid exposure | Cloudflare publishes a shared 10,000-neuron/day free allocation. Requests beyond it are billed on Workers Paid at $0.011 per 1,000 neurons. GPT-OSS 120B is listed at $0.35/M input and $0.75/M output tokens (31,818 / 68,182 neurons per million); 20B at $0.20/M and $0.30/M. Since current account usage and billing plan are inaccessible, this work did not make inference requests. |
| Published request rate | Cloudflare documents 300 text-generation requests/minute by default unless a model requires Workers Paid. Neither GPT-OSS model is named in the current paid-only model list. This is a published platform default, not a measured account guarantee. |
| Adversarial testing | Cloudflare's AI policy prohibits red-teaming, jailbreaking, or other adversarial model testing without prior written Cloudflare approval. No injection or adversarial prompt was sent to Workers AI. Run those checks against local/mocked behavior or a provider explicitly authorizing the activity. |

The adapter can now use Cloudflare's account-scoped OpenAI-compatible chat endpoint and discovers models from the authenticated account catalog. Mock tests cover request schema/tool payloads, prior tool-result round trips, SSE parsing, and credential/configuration wiring. These tests do not establish live inference quality or transport interoperability. No Cloudflare case comparison was run, and Cloudflare is not selected as a production provider until account usage/billing eligibility is confirmed and live, non-adversarial capability probes are permitted within a known remaining allowance.

Official sources: [Workers AI model card](https://developers.cloudflare.com/workers-ai/models/gpt-oss-120b/), [OpenAI-compatible endpoints](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/), [JSON mode support](https://developers.cloudflare.com/workers-ai/features/json-mode/), [rate limits](https://developers.cloudflare.com/workers-ai/platform/limits/), [pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/), [data usage](https://developers.cloudflare.com/workers-ai/platform/data-usage/), [AI Platform terms](https://www.cloudflare.com/service-specific-terms-developer-platform/), [AI acceptable-use policy](https://www.cloudflare.com/service-specific-terms-other-terms/), [OpenAI GPT-OSS Apache-2.0 license](https://github.com/openai/gpt-oss/blob/main/LICENSE), and [OpenAI GPT-OSS usage policy](https://github.com/openai/gpt-oss/blob/main/USAGE_POLICY).
