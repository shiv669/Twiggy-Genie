BEGIN;
CREATE TABLE IF NOT EXISTS genie_inference_daily_budget (
    usage_day date PRIMARY KEY,
    request_count integer NOT NULL DEFAULT 0 CHECK (request_count >= 0),
    estimated_tokens bigint NOT NULL DEFAULT 0 CHECK (estimated_tokens >= 0),
    provider_counts jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
