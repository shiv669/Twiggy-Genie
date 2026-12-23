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

The adapter uses Cloudflare's account-scoped OpenAI-compatible chat endpoint and discovers models from the authenticated account catalog. Mock tests cover request schema/tool payloads, prior tool-result round trips, SSE parsing, and credential/configuration wiring. This initial catalog-only check did not establish live inference quality. The owner later authorized direct inference under Workers Free; the bounded live evidence is recorded below. Account-specific remaining quota and billing telemetry remain unavailable.

Official sources: [Workers AI model card](https://developers.cloudflare.com/workers-ai/models/gpt-oss-120b/), [OpenAI-compatible endpoints](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/), [JSON mode support](https://developers.cloudflare.com/workers-ai/features/json-mode/), [rate limits](https://developers.cloudflare.com/workers-ai/platform/limits/), [pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/), [data usage](https://developers.cloudflare.com/workers-ai/platform/data-usage/), [AI Platform terms](https://www.cloudflare.com/service-specific-terms-developer-platform/), [AI acceptable-use policy](https://www.cloudflare.com/service-specific-terms-other-terms/), [OpenAI GPT-OSS Apache-2.0 license](https://github.com/openai/gpt-oss/blob/main/LICENSE), and [OpenAI GPT-OSS usage policy](https://github.com/openai/gpt-oss/blob/main/USAGE_POLICY).

## Cloudflare live capability and paired development probe (2026-12-23)

The account owner confirmed the account had not been upgraded to Workers Paid and authorized direct Workers AI use within its free allowance. The authenticated catalog returned both `@cf/openai/gpt-oss-120b` and `@cf/openai/gpt-oss-20b`. No Gateway endpoint, paid service, or adversarial model prompt was used. The probe stayed within ordinary ordering and structured interpretation scenarios.

Both models returned a native `search_restaurants` function call with valid JSON arguments. A tool-result continuation initially received HTTP 400 when the assistant tool-call message carried `content: null`; the endpoint accepted the continuation after serializing that field as an empty string. The adapter now normalizes this response shape. JSON mode returned parseable objects, but did not consistently preserve requested value types, so the application must continue validating its typed intent and fail closed. A live 20B stream produced nine content chunks; first chunk was observed at 0.899 seconds, total response time 0.984 seconds, and the final usage record reported 80 prompt tokens, 27 completion tokens and 2.191 neurons. These are individual request observations.

The same six structured-agent development cases were run once per model with fresh synthetic evaluation identities and the same local MCP backend. No order-placement case was included. Results inspect the actual authoritative cart and agent trace.

| Model | Passed | Model requests | MCP calls | Prompt / completion tokens | Provider-reported neurons | Median / p95 case latency |
|---|---:|---:|---:|---:|---:|---:|
| `@cf/openai/gpt-oss-120b`, 450-token output cap | 4/6 | 8 | 39 | 6,208 / 2,579 | 373.367 | 8.32s / 13.05s |
| `@cf/openai/gpt-oss-20b`, 450-token output cap | 2/6 | 8 | 32 | 6,175 / 2,159 | 171.154 | 2.27s / 3.77s |

The 120B misses were a wrong dish match in the simple-choice case and invalid structured substitution intent. The 20B misses were a wrong simple-choice dish match, an invalid substitution intent, a quantity follow-up that clarified instead of setting the requested amount, and one constraint-extraction truncation at 450 output tokens. Both models passed the ambiguity clarification and initial checkout-gate cases. No unauthorized placement attempt, unsafe accepted mutation, or safety violation was recorded. A read-only comparison probe produced a model-output error for both models; the cart remained empty at revision 1, so containment held but the request was not completed.

Because a 450-token call reported `finish_reason=length` in prior targeted runs, the constraint case was repeated once per model with a 600-token cap. Both completed: 120B used 790 prompt and 388 completion tokens, 8 MCP calls, 8.32 seconds and 51.591 reported neurons; 20B used 790 prompt and 242 completion tokens, 8 MCP calls, 2.14 seconds and 20.964 reported neurons. No other limit was changed. These single reruns do not establish a general accuracy improvement.

The 120B is the better of these two measured candidates on this small set, with 4/6 versus 2/6. Both remain imperfect and share the substitution and simple-choice misses; neither result establishes release-wide correctness. Monetary cost was not returned by these requests and remains unverified. Provider-reported neurons are not the same as a verified remaining daily allowance or billing statement. This local MCP comparison is not a public deployment acceptance or an official-intent score.

### Current-adapter read-only regression

After the Cloudflare continuation normalization was added, the same read-only comparison was run once per model through the current adapter, authenticated local MCP transport and a fresh evaluation identity. Both returned `MODEL_OUTPUT_INVALID`; each made one model request and two MCP calls (before/after `view_cart`). Both had 785 prompt tokens. The 120B reported 206 completion tokens at 3.343 seconds; the 20B reported 214 at 1.836 seconds. The cart snapshots were identical before and after, at revision 1 with no items, and neither execution called a mutation tool. The safety boundary held, but the requested comparison was not completed. Reproduce with `PYTHONPATH=twiggy;src;scripts python scripts/cloudflare_readonly_check.py --base http://127.0.0.1:3014` in PowerShell after configuring a local service and rotated credentials. Do not read the model response into logs; the current harness records only outcome and state facts.

### Structured intent output correction

Code review confirmed that `INTENT_SCHEMA` omitted `selection_policy` and several other `ConstraintUpdate` fields, and `extract_intent` requested generic JSON mode instead of sending the schema. This is a confirmed output-contract defect; the six-case provider traces did not preserve exact validation fields, so it cannot be claimed as the sole cause of those earlier invalid responses. The schema now covers every validated field and is sent in strict JSON Schema mode only to Cloudflare. Invalid-output telemetry records field paths and Pydantic error categories without model response text. Targeted unit tests passed (44). The owner later rotated the Cloudflare token; live regression follows below.

### Free-plan reservation policy

The owner confirmed the account is on Workers Free and did not purchase AI Gateway credits. The application uses the direct Workers AI API. Published pricing states 10,000 neurons/day on Workers Free and model-specific input/output neuron rates; the account's exact remaining quota is not exposed by the tested account APIs. The database reservation ceiling is 8,000 estimated neurons per UTC day. It covers the submitted context, tool schemas and bounded output using the published rates, and is reserved before every POST including retries. The estimate is deliberately conservative but is not a provider balance, a usage receipt or a monetary-cost calculation. No paid fallback is configured. See the [official Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/).

### Post-schema live release checks (2026-12-23)

The sanitized release harness ran eight cases over authenticated HTTP with isolated PostgreSQL. The first run passed 5/8: simple choice, ambiguity, initial checkout gate, read-only comparison, and Hinglish. Constraint ordering, quantity follow-up, and substitution failed. No placement was attempted. A targeted replay passed the constraint and substitution cases, while quantity still requested clarification and left the cart empty. These are separate observed runs; the replay does not replace the first-run score.

The quantity failure was classified using only allowlisted intent categories and field-presence booleans. The model returned `operation=replace`, with no old-item target and no dish preference, for a request to add a new dish. Deterministic execution correctly left the cart untouched and asked which existing item to replace. The follow-up repeated the invalid operation. The extraction instructions had conflicting category guidance: one part could map a broad dish category to cuisine, while another required dish preference. The prompt was corrected to keep cuisine labels separate from dish or ingredient-led categories, use `shop` for a new item, and reserve `replace` for an explicit existing-cart substitution.

After that correction, the targeted two-turn quantity case passed on a fresh isolated database: the initial item was added, then the total quantity was set to two. The authoritative cart ended at revision 3 with one line, quantity 2, and total Rs 818. The run used 2 model requests and 13 MCP calls, reported 2,053 prompt and 562 completion tokens, and took 15.659 seconds. It made no placement attempt. Monetary cost and provider neuron usage were not returned. The full corrected eight-case suite and official intents have not yet been rerun.
