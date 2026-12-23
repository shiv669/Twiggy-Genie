BEGIN;
CREATE TABLE IF NOT EXISTS group_order_previews (
 id uuid PRIMARY KEY,
 group_id uuid NOT NULL REFERENCES order_groups(id),
 owner_id uuid NOT NULL REFERENCES users(id),
 group_revision bigint NOT NULL,
 profile_revisions jsonb NOT NULL,
 details_hash text NOT NULL,
 confirmation_hash text NOT NULL UNIQUE,
 snapshot jsonb NOT NULL,
 expires_at timestamptz NOT NULL,
 consumed_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS group_order_previews_group_idx
 ON group_order_previews(group_id,created_at DESC);
CREATE TABLE IF NOT EXISTS group_high_value_confirmations (
 token_hash text PRIMARY KEY,
 preview_id uuid NOT NULL REFERENCES group_order_previews(id) ON DELETE CASCADE,
 owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 acknowledged_total_rupees integer NOT NULL CHECK (acknowledged_total_rupees > 2000),
 expires_at timestamptz NOT NULL,
 consumed_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE orders ALTER COLUMN cart_id DROP NOT NULL;
ALTER TABLE orders ALTER COLUMN preview_id DROP NOT NULL;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS group_id uuid REFERENCES order_groups(id);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS group_preview_id uuid UNIQUE REFERENCES group_order_previews(id);
ALTER TABLE orders ADD CONSTRAINT orders_personal_or_group_source CHECK (
 (cart_id IS NOT NULL AND preview_id IS NOT NULL AND group_id IS NULL AND group_preview_id IS NULL)
 OR
 (cart_id IS NULL AND preview_id IS NULL AND group_id IS NOT NULL AND group_preview_id IS NOT NULL)
);
COMMIT;
