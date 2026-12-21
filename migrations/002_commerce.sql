BEGIN;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email text UNIQUE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_evaluation boolean NOT NULL DEFAULT false;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS name text NOT NULL DEFAULT '';
ALTER TABLE carts ADD COLUMN IF NOT EXISTS spending_limit integer CHECK (spending_limit >= 0);
CREATE UNIQUE INDEX IF NOT EXISTS carts_one_active_per_user ON carts(user_id) WHERE status = 'active';
CREATE TABLE IF NOT EXISTS auth_sessions (
 token_hash text PRIMARY KEY,
 user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires_at timestamptz NOT NULL,
 revoked_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS auth_sessions_user_idx ON auth_sessions(user_id);
ALTER TABLE order_previews ADD COLUMN IF NOT EXISTS snapshot jsonb;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS snapshot jsonb;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery_address jsonb;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS estimated_eta_minutes integer CHECK (estimated_eta_minutes >= 0);
ALTER TABLE order_items ADD COLUMN IF NOT EXISTS dish_name text;
CREATE TABLE IF NOT EXISTS high_value_confirmations (
 token_hash text PRIMARY KEY,
 preview_id uuid NOT NULL REFERENCES order_previews(id) ON DELETE CASCADE,
 user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 acknowledged_total_rupees integer NOT NULL CHECK (acknowledged_total_rupees > 2000),
 expires_at timestamptz NOT NULL,
 consumed_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
