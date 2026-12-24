BEGIN;
ALTER TABLE genie_inference_daily_budget
    ADD COLUMN IF NOT EXISTS estimated_gateway_microdollars bigint NOT NULL DEFAULT 0
    CHECK (estimated_gateway_microdollars >= 0);
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'twiggy_app') THEN
        GRANT SELECT, INSERT, UPDATE ON genie_inference_daily_budget TO twiggy_app;
    END IF;
END
$$;
COMMIT;
