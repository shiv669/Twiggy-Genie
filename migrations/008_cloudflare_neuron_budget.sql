BEGIN;
ALTER TABLE genie_inference_daily_budget
    ADD COLUMN IF NOT EXISTS estimated_neurons bigint NOT NULL DEFAULT 0
    CHECK (estimated_neurons >= 0);
COMMIT;
